#!/usr/bin/env bash
# Scan the API with OWASP ZAP, on a throwaway stack (database, redis, web) built from this checkout.
#
#   ZAP_MODE=passive  (default) reads the answers of every route and of a few writes: minutes.
#   ZAP_MODE=active   also attacks them (injections...): much longer, only ever on this throwaway stack.
#
# ZAP is given every route of the API (.github/scripts/zap_urls.py: the OpenAPI schema only describes
# a part of them) and a few writes: a sign-in, a registration, a password reset, a file upload. The
# scan is made as an ordinary signed-in member (a staff account needs a two-factor code), on an
# empty database: the routes that need data answer 404, the ones that list answer an empty list.
# Writes zap-report/report.html and report.json. Run in CI (.github/workflows/zap.yml); it writes a
# .env, so it refuses to run where one exists.
set -euo pipefail
cd "$(dirname "$0")/../.."

MODE="${ZAP_MODE:-passive}"
PROJECT="${ZAP_PROJECT:-zap}"
OUT="${ZAP_OUT:-$PWD/zap-report}"
[ -e .env ] && { echo "A .env exists here: this script writes its own, run it on a clean checkout." >&2; exit 1; }

compose() { docker compose -p "$PROJECT" -f docker-compose.prod.yml "$@"; }
cleanup() {
  status=$?
  [ "$status" -eq 0 ] || compose logs --tail=80 web db >&2 || true  # why the stack did not come up
  compose down -v >/dev/null 2>&1 || true
  rm -f .env "$OUT/plan.yaml"  # the plan holds the token: not in the artifact, even after a failure
}
trap cleanup EXIT

PASSWORD="$(openssl rand -hex 16)"
cat >.env <<EOF
DEBUG=false
SECRET_KEY=$(openssl rand -hex 32)
ALLOWED_HOSTS=web,localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:3000
CSRF_TRUSTED_ORIGINS=http://localhost:3000
FRONT_DOMAIN=localhost:3000
DB_ENGINE=django.db.backends.mysql
DB_ROOT_PASS=$(openssl rand -hex 16)
DB_NAME=mousetube
DB_USER=mousetube
DB_PASSWORD=$(openssl rand -hex 16)
DB_PORT=3306
CELERY_BROKER_URL=redis://redis:6379/0
# an ORCID application that is never called: without one the ORCID pages answer 500
CLIENT_ID=zap-scan
CLIENT_SECRET=zap-scan
# plain http inside the throwaway network
SECURE_SSL_REDIRECT=false
SESSION_COOKIE_SECURE=false
CSRF_COOKIE_SECURE=false
FRONT_SCHEME=http
UID=$(id -u)
GID=$(id -g)
EOF
mkdir -p logs media staticfiles

compose up -d --build db redis web

echo "Waiting for the API..."
for _ in $(seq 1 90); do
  compose exec -T web python -c "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/schema/')" \
    >/dev/null 2>&1 && break
  sleep 5
done
compose exec -T web python -c "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/schema/')" >/dev/null

compose exec -T web python manage.py shell -c \
  "from django.contrib.auth import get_user_model as g; g().objects.create_user('zap', 'zap@igbmc.fr', '$PASSWORD')"
TOKEN="$(compose exec -T web python -c "
import json, urllib.request as r
q = r.Request('http://127.0.0.1:8000/auth/jwt/create/',
              json.dumps({'username': 'zap', 'password': '$PASSWORD'}).encode(),
              {'Content-Type': 'application/json'})
print(json.load(r.urlopen(q))['access'])")"

mkdir -p "$OUT"
chmod a+w "$OUT"  # ZAP writes as its own user
compose exec -T web python manage.py shell <.github/scripts/zap_urls.py | grep '^http://web:8000' >"$OUT/urls.txt"
echo "$(wc -l <"$OUT/urls.txt") routes given to ZAP"

# the plan of ZAP (automation framework): the token is a secret of the throwaway stack only
cat >"$OUT/plan.yaml" <<EOF
env:
  contexts:
    - name: api
      urls: ["http://web:8000"]
      includePaths: ["http://web:8000.*"]
  parameters:
    failOnError: true
    progressToStdout: true
jobs:
  - type: replacer
    rules:
      - description: signed-in member
        matchType: req_header
        matchString: Authorization
        matchRegex: false
        replacementString: "Bearer $TOKEN"
  - type: passiveScan-config
    rules:
      # information, not flaws: ZAP says it recognised a sign-in, a web application, a session cookie
      - {id: 10111, name: Authentication Request Identified, threshold: "off"}
      - {id: 10109, name: Modern Web Application, threshold: "off"}
      - {id: 10112, name: Session Management Response Identified, threshold: "off"}
  - type: requestor
    requests:
$(sed 's|.*|      - url: &\n        method: GET|' "$OUT/urls.txt")
      - url: http://web:8000/auth/jwt/create/
        method: POST
        headers: ["Content-Type: application/json"]
        data: '{"username": "zap", "password": "not-the-password"}'
      - url: http://web:8000/auth/users/
        method: POST
        headers: ["Content-Type: application/json"]
        data: '{"username": "newcomer", "email": "newcomer@igbmc.fr", "password": "Zx9!tr0ng-pass", "first_name": "A", "last_name": "B"}'
      - url: http://web:8000/auth/users/reset_password/
        method: POST
        headers: ["Content-Type: application/json"]
        data: '{"email": "zap@igbmc.fr"}'
      - url: http://web:8000/api/file/upload_async/
        method: POST
        headers: ["Content-Type: multipart/form-data; boundary=zapboundary"]
        data: "--zapboundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.csv\"\r\nContent-Type: text/csv\r\n\r\na,b\n1,2\n\r\n--zapboundary--\r\n"
  - type: passiveScan-wait
    parameters:
      maxDuration: 10
EOF
if [ "$MODE" = active ]; then
  cat >>"$OUT/plan.yaml" <<EOF
  - type: activeScan
    parameters:
      context: api
      maxScanDurationInMins: ${ZAP_ACTIVE_MINUTES:-60}
      maxRuleDurationInMins: 5
  - type: passiveScan-wait
    parameters:
      maxDuration: 10
EOF
fi
cat >>"$OUT/plan.yaml" <<EOF
  - type: report
    parameters:
      template: traditional-html
      reportDir: /zap/wrk
      reportFile: report.html
  - type: report
    parameters:
      template: traditional-json
      reportDir: /zap/wrk
      reportFile: report.json
EOF

# the alerts do not fail the run (yet): the report is read, then a threshold is chosen
docker run --rm --network "${PROJECT}_default" -v "$OUT":/zap/wrk:rw ghcr.io/zaproxy/zaproxy:stable \
  /zap/zap.sh -cmd -autorun /zap/wrk/plan.yaml

# what was found, by risk, for the log and the summary of the run
python3 - "$OUT/report.json" <<'PY' | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
import json, sys
sites = json.load(open(sys.argv[1]))["site"]
alerts = [a for site in sites for a in site["alerts"]]
uris = {i["uri"] for a in alerts for i in a["instances"]}
print("### OWASP ZAP -", len(alerts), "kinds of alert on", len(uris), "addresses")
for a in sorted(alerts, key=lambda a: -int(a["riskcode"])):
    print(f"- {a['riskdesc']}: {a['name']} ({a['count']})")
PY

#!/usr/bin/env bash
# Scan the API with OWASP ZAP, on a throwaway stack (database, redis, web) built from this checkout.
#
#   ZAP_MODE=passive  (default) reads the answers of every endpoint of the OpenAPI schema: minutes.
#   ZAP_MODE=active   also attacks them (injections...): much longer, only ever on this throwaway stack.
#
# The scan is made as an ordinary signed-in member (a staff account needs a two-factor code).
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
  rm -f .env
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
flags=(-I)  # warnings do not fail the run (yet): the report is read, then a threshold is chosen
[ "$MODE" = passive ] && flags+=(-S)
docker run --rm --network "${PROJECT}_default" -v "$OUT":/zap/wrk:rw ghcr.io/zaproxy/zaproxy:stable \
  zap-api-scan.py -t "http://web:8000/schema/?format=json" -f openapi -O web:8000 \
  -r report.html -J report.json "${flags[@]}" \
  -z "-config replacer.full_list(0).description=auth -config replacer.full_list(0).enabled=true -config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstring=Authorization -config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement=Bearer\\ $TOKEN" \
  || echo "ZAP exited with $?"

# what was found, by risk, for the log and the summary of the run
python3 - "$OUT/report.json" <<'PY' | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
import collections, json, sys
alerts = [a for site in json.load(open(sys.argv[1]))["site"] for a in site["alerts"]]
print("### OWASP ZAP -", len(alerts), "kinds of alert")
for a in sorted(alerts, key=lambda a: -int(a["riskcode"])):
    print(f"- {a['riskdesc']}: {a['name']} ({a['count']})")
PY

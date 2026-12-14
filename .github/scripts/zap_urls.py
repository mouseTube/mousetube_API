"""Print the URL of every route of the API, with example values, one per line (read by zap-scan.sh).

Run with `python manage.py shell < .github/scripts/zap_urls.py`. The OpenAPI schema only describes a
part of the routes (many views are left out of it), so ZAP is given the routes themselves."""

import re

from django.contrib.admindocs.views import simplify_regex
from django.urls import URLResolver, get_resolver

BASE = "http://web:8000"
ADMIN_PAGES = {
    "/admin/",
    "/admin/login/",
}  # the other pages of the admin only redirect to its login


def routes(patterns, prefix=""):
    for pattern in patterns:
        here = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from routes(pattern.url_patterns, here)
        else:
            yield here


def example(match):
    name = match.group(1)
    return "1" if name in ("pk", "id") or name.endswith(("_id", "_pk")) else "x"


urls = set()
for route in routes(get_resolver().url_patterns):
    path = simplify_regex(route)
    if "format" in path or (path.startswith("/admin/") and path not in ADMIN_PAGES):
        continue
    urls.add(BASE + re.sub(r"<(?:\w+:)?(\w+)>", example, path))
for url in sorted(urls):
    print(url)

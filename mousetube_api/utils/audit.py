"""The audit trail: who signed in (or failed to), and who wrote or removed which file.

One line per event, `event="login" ip="..." user="alice" ...`, in logs/audit-YYYY-MM.log and on the console.
Every value is JSON-quoted, so a name with a quote or a line break cannot forge a line. Never put a
password, a code or a token in it."""

import json
import logging

from rest_framework.throttling import BaseThrottle

log = logging.getLogger("audit")


def _value(value):
    if not isinstance(value, (bool, int, float)):
        value = str(value)[:300]
    return json.dumps(value, ensure_ascii=False)


def audit(event, request=None, user=None, **fields):
    """`request` gives the address (as the login limit sees it, see DRF_NUM_PROXIES) and the path."""
    line = {"event": event}
    if request is not None:
        line["ip"] = BaseThrottle().get_ident(request)
        line["path"] = request.path
    if user is not None and getattr(user, "is_authenticated", False):
        line["user"] = user.get_username()
        line["user_id"] = user.pk
    line.update(fields)
    log.info(" ".join(f"{key}={_value(value)}" for key, value in line.items()))

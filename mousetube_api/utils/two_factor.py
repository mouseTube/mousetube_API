"""Two-factor authentication of the administrators (staff accounts): a TOTP code, RFC 6238.

The code is made by an authenticator app (Google Authenticator, Aegis, Microsoft Authenticator...)
from a secret shared once, at the set-up. Recovery codes (used once) replace the app when the phone is
lost. A staff account has no valid sign-in without it (see `PendingAwareTokenObtainPairSerializer`, the
login of the Django admin and `RevocableJWTAuthentication`).
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from django.conf import settings
from django.core import signing
from django.core.cache import cache

STEP = 30  # seconds a code lives
DIGITS = 6
WINDOW = 1  # steps accepted around now: the clock of a phone is never exact
RECOVERY_CODES = 8
MAX_FAILURES = 5  # wrong codes of one account before it is locked...
LOCK_SECONDS = (
    15 * 60
)  # ...for this long (the per-IP limit alone does not stop many addresses)
SETUP_TOKEN_SECONDS = 15 * 60
_SETUP_SALT = "two-factor-setup"


def is_on(user):
    """True when this account turned the two-factor on (a first code was given back)."""
    two = getattr(user, "two_factor", None)
    return two is not None and two.confirmed


def required(user):
    """True for an administrator, unless ADMIN_TWO_FACTOR_REQUIRED is turned off."""
    return user.is_staff and settings.ADMIN_TWO_FACTOR_REQUIRED


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def _code(secret, counter):
    digest = hmac.new(
        base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def otpauth_uri(user, secret):
    return (
        f"otpauth://totp/mouseTube:{quote(user.username)}"
        f"?secret={secret}&issuer=mouseTube&digits={DIGITS}&period={STEP}"
    )


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


def new_recovery_codes():
    """(codes to show once, hashes to keep)."""
    codes = [
        f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODES)
    ]
    return codes, [_hash(code) for code in codes]


def check_totp(two_factor, code):
    """True for a code of the last minute or so, once: the same code is refused a second time."""
    now = int(time.time() // STEP)
    for counter in range(now - WINDOW, now + WINDOW + 1):
        if counter > two_factor.last_step and hmac.compare_digest(
            _code(two_factor.secret, counter), code
        ):
            two_factor.last_step = counter
            two_factor.save(update_fields=["last_step"])
            return True
    return False


def check_recovery_code(two_factor, code):
    digest = _hash(code)
    if digest not in two_factor.recovery_codes:
        return False
    two_factor.recovery_codes = [c for c in two_factor.recovery_codes if c != digest]
    two_factor.save(update_fields=["recovery_codes"])
    return True


def _failures_key(user):
    return f"two-factor-failures:{user.pk}"


def is_locked(user):
    return cache.get(_failures_key(user), 0) >= MAX_FAILURES


def note_failure(user):
    key = _failures_key(user)
    cache.add(key, 0, LOCK_SECONDS)
    cache.incr(key)


def verify(user, code):
    """True when `code` (app code or recovery code) is right for this confirmed account. Counts the
    wrong ones: after MAX_FAILURES the account is locked for LOCK_SECONDS, right code or not."""
    two_factor = getattr(user, "two_factor", None)
    if two_factor is None or not two_factor.confirmed or is_locked(user):
        return False
    code = (code or "").strip().replace(" ", "").lower()
    if check_totp(two_factor, code) or check_recovery_code(two_factor, code):
        cache.delete(_failures_key(user))
        return True
    note_failure(user)
    return False


def setup_token(user):
    """Given with the refusal of a staff account that has no two-factor yet: it proves the password
    was right and lets the account set it up, nothing else."""
    return signing.dumps(user.pk, salt=_SETUP_SALT)


def user_of_setup_token(token):
    from django.contrib.auth import get_user_model

    try:
        pk = signing.loads(token, salt=_SETUP_SALT, max_age=SETUP_TOKEN_SECONDS)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=pk, is_active=True, is_staff=True).first()

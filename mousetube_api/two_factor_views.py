"""Set-up of the two-factor authentication (the sign-in itself is in serializers.py).

An administrator must have it: the sign-in of a staff account without it answers a `setup_token`, which
proves the password was right and opens `setup/` and `confirm/`. Any other user may turn it on (and off)
from their account page: `enable/`, `enable/confirm/`, `disable/`, `status/`, signed in.
"""

from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import TwoFactor
from .utils import two_factor
from .utils.sessions import revoke_sessions


def _start(user):
    """A new secret to scan, until a code confirms it."""
    secret = two_factor.new_secret()
    TwoFactor.objects.update_or_create(
        user=user,
        defaults={"secret": secret, "confirmed": False, "recovery_codes": []},
    )
    return Response(
        {"secret": secret, "otpauth_uri": two_factor.otpauth_uri(user, secret)}
    )


def _confirm(user, code):
    """Turns it on when the code is the one of the app; gives the recovery codes, once."""
    pending = TwoFactor.objects.filter(user=user).first()
    if pending is None:
        raise serializers.ValidationError({"detail": "Start the set-up first."})
    code = str(code or "").strip().replace(" ", "")
    if two_factor.is_locked(user) or not two_factor.check_totp(pending, code):
        two_factor.note_failure(user)
        raise serializers.ValidationError({"detail": "Wrong code."})
    codes, hashes = two_factor.new_recovery_codes()
    pending.confirmed = True
    pending.recovery_codes = hashes
    pending.save(update_fields=["confirmed", "recovery_codes"])
    revoke_sessions(
        user
    )  # the sign-ins made without a code end: everyone signs in again, with it
    return Response({"recovery_codes": codes})


def _already_on(user):
    if TwoFactor.objects.filter(user=user, confirmed=True).exists():
        raise serializers.ValidationError(
            {"detail": "Already set up. A superuser can reset it if the phone is lost."}
        )


class _TokenSetupView(APIView):
    """The set-up of an administrator who is not signed in: the `setup_token` is the proof."""

    permission_classes = [AllowAny]
    authentication_classes = []  # a stale JWT must not interfere

    def user(self, request):
        token = request.data.get("setup_token")
        user = two_factor.user_of_setup_token(token) if token else None
        if user is None:
            raise serializers.ValidationError(
                {"detail": "The set-up has expired: sign in again."}
            )
        _already_on(user)
        return user


class TwoFactorSetupView(_TokenSetupView):
    def post(self, request):
        return _start(self.user(request))


class TwoFactorConfirmView(_TokenSetupView):
    def post(self, request):
        return _confirm(self.user(request), request.data.get("code"))


class TwoFactorStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        two = TwoFactor.objects.filter(user=request.user, confirmed=True).first()
        return Response(
            {
                "enabled": two is not None,
                "required": two_factor.required(request.user),
                "recovery_codes_left": len(two.recovery_codes) if two else 0,
            }
        )


class TwoFactorEnableView(APIView):
    """A signed-in user turns it on (the same two steps as the set-up of an administrator)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        _already_on(request.user)
        return _start(request.user)


class TwoFactorEnableConfirmView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        _already_on(request.user)
        return _confirm(request.user, request.data.get("code"))


class TwoFactorDisableView(APIView):
    """Turns it off: the password and a code are asked, so a stolen session cannot do it. Not for an
    administrator, who must keep it."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        if two_factor.required(user):
            raise serializers.ValidationError(
                {"detail": "Two-factor authentication is required for administrators."}
            )
        if not user.check_password(request.data.get("password") or ""):
            two_factor.note_failure(user)
            raise serializers.ValidationError({"detail": "Wrong password."})
        if not two_factor.verify(user, request.data.get("code")):
            raise serializers.ValidationError({"detail": "Wrong code."})
        TwoFactor.objects.filter(user=user).delete()
        return Response(status=204)

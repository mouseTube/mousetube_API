import ipaddress

from django.conf import settings
from django.http import HttpResponseForbidden
from rest_framework.throttling import BaseThrottle


def admin_ip_allowed(request):
    """False when ADMIN_ALLOWED_IPS is set and the client is outside it (client IP as DRF reads it)."""
    if not settings.ADMIN_ALLOWED_IPS:
        return True
    try:
        ip = ipaddress.ip_address(BaseThrottle().get_ident(request))
    except ValueError:
        return False
    return any(ip in network for network in settings.ADMIN_ALLOWED_IPS)


class AdminNetworkMiddleware:
    """The Django admin answers only to ADMIN_ALLOWED_IPS (the API is guarded in utils/sessions.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/admin/") and not admin_ip_allowed(request):
            return HttpResponseForbidden(
                "The administration is not available from this network."
            )
        return self.get_response(request)


class OrcidProcessSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/accounts/orcid/login/"):
            process = request.GET.get("process")
            if process:
                request.session["orcid_process"] = process
        response = self.get_response(request)
        return response

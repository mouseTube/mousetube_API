import secrets

from django.conf import settings
from rest_framework.renderers import BrowsableAPIRenderer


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


class ContentSecurityPolicyMiddleware:
    """A Content-Security-Policy on the HTML pages of the API (admin, sign-in, ORCID, Swagger): only
    scripts and styles of this server run, the page cannot be framed, and a form can only send to
    this server or to ORCID. The answers in JSON have no page to protect.
    The only inline style (the ORCID pages) carries `request.csp_nonce`.
    Left alone: the browsable API of DRF and the report of the visits (/admin/stats/, a page
    generated with its own inline script and style, for the staff): both have an inline script."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        if (
            response.headers.get("Content-Type", "").startswith("text/html")
            and "Content-Security-Policy" not in response.headers
            and request.path != "/admin/stats/"
            and not isinstance(
                getattr(response, "accepted_renderer", None), BrowsableAPIRenderer
            )
        ):
            orcid = settings.SOCIALACCOUNT_PROVIDERS["orcid"]["BASE_DOMAIN"]
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; "
                f"style-src 'self' 'nonce-{request.csp_nonce}'; "
                f"img-src 'self' data: {settings.FRONT_URL}; "
                f"form-action 'self' https://{orcid}; frame-ancestors 'none'; "
                "base-uri 'self'; object-src 'none'"
            )
        return response

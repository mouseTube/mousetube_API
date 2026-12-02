"""The account activation e-mail (djoser)."""

from django.conf import settings
from django.core.cache import cache
from djoser.email import ActivationEmail

PAUSE = 60  # seconds between two mails of a kind to the same address


class PausedMail:
    """Sends at most one mail of its kind per address and per PAUSE: the throttle counts the
    requests of one IP, this one stops several IPs from flooding one mailbox. The answer of
    the API does not change, so it still does not tell which addresses have an account."""

    def send(self, to, *args, **kwargs):
        kept = [
            a
            for a in to
            if cache.add(f"mail:{type(self).__name__}:{a.lower()}", 1, PAUSE)
        ]
        if kept:
            super().send(kept, *args, **kwargs)


class CustomActivationEmail(PausedMail, ActivationEmail):
    """The account activation e-mail, with the address and the name of the website in its links."""

    def get_context_data(self):
        context = super().get_context_data()
        context["domain"] = settings.FRONT_DOMAIN
        context["site_name"] = "mouseTube"
        return context

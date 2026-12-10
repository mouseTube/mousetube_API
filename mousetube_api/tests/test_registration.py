from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

ACCOUNT = {
    "username": "newcomer",
    "email": "newcomer@lab.example.org",
    "password": "Long-enough-passw0rd",
    "first_name": "New",
    "last_name": "Comer",
}
CONSOLE = "django.core.mail.backends.console.EmailBackend"


class RegistrationWithoutMailServerTests(TestCase):
    def register(self):
        client = APIClient()
        is_open = client.get("/api/personal-email-domains/").json()["registration_open"]
        return is_open, client.post("/auth/users/", ACCOUNT, format="json")

    @override_settings(EMAIL_BACKEND=CONSOLE, DEBUG=False)
    def test_closed_without_a_mail_server(self):
        is_open, response = self.register()
        self.assertFalse(is_open)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.exists())

    @override_settings(EMAIL_BACKEND=CONSOLE, DEBUG=True)
    def test_open_in_development(self):
        is_open, response = self.register()
        self.assertTrue(is_open)
        self.assertEqual(response.status_code, 201)

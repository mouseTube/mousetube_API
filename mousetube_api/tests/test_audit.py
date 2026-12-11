"""The audit trail: the sign-ins (good and bad) and the files written, one line each."""

import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from mousetube_api.tests.test_security import LOCMEM, FreshCache


@override_settings(CACHES=LOCMEM)
class AuditTests(FreshCache, TestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("alice", "a@igbmc.fr", "pw")
        self.client = APIClient()

    def login(self, password):
        return self.client.post(
            "/auth/jwt/create/",
            {"username": "alice", "password": password},
            format="json",
            REMOTE_ADDR="203.0.113.7",
        )

    def test_a_wrong_password_and_a_good_one_are_logged_without_the_password(self):
        with self.assertLogs("audit", "INFO") as logs:
            self.login("wrong-secret")
            self.login("pw")
        failed, good = logs.output
        self.assertIn('event="login_failed"', failed)
        self.assertIn('username="alice"', failed)
        self.assertIn('reason="bad_credentials"', failed)
        self.assertIn('ip="203.0.113.7"', failed)
        self.assertIn('event="login"', good)
        self.assertIn('user="alice"', good)
        self.assertNotIn("wrong-secret", "".join(logs.output))

    def test_the_name_of_an_uploaded_file_cannot_forge_a_line(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media)
        self.client.force_authenticate(self.user)
        name = 'a" event="login" user="admin.csv'
        with (
            override_settings(MEDIA_ROOT=media),
            self.assertLogs("audit", "INFO") as logs,
        ):
            self.client.post(
                "/api/file/upload_async/",
                {"file": SimpleUploadedFile(name, b"a,b\n1,2\n")},
                format="multipart",
            )
        (line,) = logs.output
        self.assertIn('event="file_upload"', line)
        self.assertIn('user="alice"', line)
        self.assertIn("size=8", line)
        self.assertIn(r'name="a\" event=\"login\" user=\"admin.csv"', line)

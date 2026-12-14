"""The audit trail: the sign-ins (good and bad) and the files written, one line each."""

import logging
import shutil
import tempfile
import time
from pathlib import Path

from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from mousetube_api.tests.test_security import LOCMEM, FreshCache
from mousetube_api.utils.log_handlers import MonthlyFileHandler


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

    def test_logging_out_everywhere_is_logged(self):
        self.client.force_authenticate(self.user)
        with self.assertLogs("audit", "INFO") as logs:
            self.client.post("/auth/logout_all/")
        (line,) = logs.output
        self.assertIn('event="logout_all"', line)
        self.assertIn('user="alice"', line)

    def test_what_an_administrator_changes_and_deletes_in_the_admin_is_logged(self):
        boss = get_user_model().objects.create_superuser("boss", "b@igbmc.fr", "pw")
        target = get_user_model().objects.create_user("bob", "bob@igbmc.fr", "pw")
        request = RequestFactory().post("/admin/auth/user/", REMOTE_ADDR="203.0.113.9")
        request.user = boss
        modeladmin = admin.site._registry[get_user_model()]
        with self.assertLogs("audit", "INFO") as logs:
            modeladmin.log_change(request, target, "Changed the e-mail.")
            modeladmin.log_deletions(
                request, get_user_model().objects.filter(pk=target.pk)
            )
        change, delete = logs.output
        for line in (change, delete):
            self.assertIn('event="admin_edit"', line)
            self.assertIn('user="boss"', line)
            self.assertIn('ip="203.0.113.9"', line)
            self.assertIn('object="bob"', line)
        self.assertIn('action="change"', change)
        self.assertIn("Changed the e-mail.", change)
        self.assertIn('action="delete"', delete)

    def test_the_approval_of_an_account_is_logged_with_who_did_it(self):
        boss = get_user_model().objects.create_user(
            "boss", "b@igbmc.fr", "pw", is_staff=True
        )
        waiting = get_user_model().objects.create_user(
            "ada", "ada@igbmc.fr", "pw", is_active=False
        )
        EmailAddress.objects.create(user=waiting, email="ada@igbmc.fr", verified=True)
        self.client.force_authenticate(boss)
        with self.assertLogs("audit", "INFO") as logs:
            self.client.post(
                "/api/review/accounts/decision/",
                {"action": "validate", "ids": [waiting.pk]},
                format="json",
            )
        (line,) = logs.output
        self.assertIn('event="account_activated"', line)
        self.assertIn('user="boss"', line)
        self.assertIn('target="ada"', line)


class MonthlyFileTests(SimpleTestCase):
    def test_one_file_per_month_and_the_old_ones_are_removed(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        for name in ("audit-2025-12.log", "audit-2026-01.log", "stats_2025.html"):
            (folder / name).write_text("old")
        handler = MonthlyFileHandler(folder, months=12)
        self.addCleanup(handler.close)
        for day in ("2026-12-31", "2027-01-01"):
            record = logging.makeLogRecord({"msg": day})
            record.created = time.mktime(time.strptime(day, "%Y-%m-%d"))
            handler.emit(record)
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()),
            ["audit-2026-12.log", "audit-2027-01.log", "stats_2025.html"],
        )
        self.assertEqual((folder / "audit-2027-01.log").read_text(), "2027-01-01\n")

"""The news: public reading of the published ones, writing and settings by administrators only."""

import tempfile
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from mousetube_api.models import News


class NewsTests(TestCase):
    def setUp(self):
        News.objects.all().delete()  # the ones of the migration
        User = get_user_model()
        self.user = User.objects.create_user("u", "u@igbmc.fr", "x")
        self.admin = User.objects.create_user("a", "a@igbmc.fr", "x", is_staff=True)
        self.client = APIClient()
        self.news = News.objects.create(date="2026-01-01", text="first")
        self.draft = News.objects.create(
            date="2026-05-01", text="draft", is_published=False
        )

    def add_months(self):
        for month in (2, 3, 4):
            News.objects.create(date=f"2026-0{month}-01", text=f"month {month}")

    def test_public_reads_the_published_news_only(self):
        self.add_months()
        for user in (None, self.admin):
            self.client.force_authenticate(user)
            home = self.client.get("/api/news/home/")
            self.assertEqual(home.status_code, 200)
            self.assertEqual(home.data["display"], "carousel")
            self.assertEqual(
                [n["text"] for n in home.data["news"]],
                ["month 4", "month 3", "month 2"],
            )
            every = self.client.get("/api/news/")
            self.assertEqual(every.data["count"], 4)  # not the draft
            self.assertNotIn("draft", [n["text"] for n in every.data["results"]])
        for url in ("/api/news/", "/api/news/home/"):
            self.assertEqual(self.client.post(url, {}).status_code, 405)

    def test_the_page_of_a_news_does_not_show_a_draft(self):
        for user in (None, self.user, self.admin):
            self.client.force_authenticate(user)
            one = self.client.get(f"/api/news/{self.news.pk}/")
            self.assertEqual(one.data["text"], "first")
            self.assertEqual(
                self.client.get(f"/api/news/{self.draft.pk}/").status_code, 404
            )
        answer = self.client.delete(f"/api/news/{self.news.pk}/")
        self.assertEqual(answer.status_code, 405)

    def test_administrator_chooses_how_the_home_page_shows_them(self):
        self.add_months()
        url = "/api/news-admin/settings/"
        chosen = {"home_count": 2, "home_display": "cards"}
        for user, status in ((None, 401), (self.user, 403)):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(url).status_code, status)
            answer = self.client.put(url, chosen, format="json")
            self.assertEqual(answer.status_code, status)
        self.client.force_authenticate(self.admin)
        self.assertEqual(
            self.client.get(url).data, {"home_count": 3, "home_display": "carousel"}
        )
        for bad in (
            {"home_count": 0, "home_display": "list"},
            {"home_count": 13, "home_display": "list"},
            {"home_count": 3, "home_display": "marquee"},
        ):
            answer = self.client.put(url, bad, format="json")
            self.assertEqual(answer.status_code, 400, bad)
        self.assertEqual(self.client.put(url, chosen, format="json").data, chosen)
        home = self.client.get("/api/news/home/").data
        self.assertEqual(home["display"], "cards")
        self.assertEqual([n["text"] for n in home["news"]], ["month 4", "month 3"])

    def test_only_administrators_manage(self):
        one = f"/api/news-admin/{self.news.pk}/"
        for user, status in ((None, 401), (self.user, 403)):
            self.client.force_authenticate(user)
            for answer in (
                self.client.get("/api/news-admin/"),
                self.client.get(one),
                self.client.post("/api/news-admin/", {"text": "spam"}),
                self.client.patch(one, {"text": "spam"}),
                self.client.put(one, {"text": "spam"}),
                self.client.delete(one),
            ):
                self.assertEqual(answer.status_code, status)
        self.assertEqual(News.objects.count(), 2)
        self.assertEqual(News.objects.get(pk=self.news.pk).text, "first")

    def test_administrator_writes(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(len(self.client.get("/api/news-admin/").data), 2)
        added = self.client.post(
            "/api/news-admin/", {"title": "t", "text": "new"}, format="json"
        )
        self.assertEqual(added.status_code, 201)
        self.assertTrue(added.data["is_published"])
        one = f"/api/news-admin/{added.data['id']}/"
        changed = self.client.patch(one, {"is_published": False}, format="json")
        self.assertFalse(changed.data["is_published"])
        self.assertEqual(self.client.delete(one).status_code, 204)

    def test_only_web_links_and_bounded_text(self):
        self.client.force_authenticate(self.admin)
        for bad in (
            {"title": "t", "text": "x", "link": "javascript:alert(1)"},
            {"title": "t", "text": "x", "link": "ftp://example.org/f"},
            {"title": "t", "text": "x" * 2001},
            {"title": "t", "text": "  "},
            {"text": "no title"},
            {"title": " ", "text": "x"},
            {"title": "t" * 201, "text": "x"},
        ):
            answer = self.client.post("/api/news-admin/", bad, format="json")
            self.assertEqual(answer.status_code, 400, bad)


def picture(kind="JPEG", size=(40, 20), **options):
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, kind, **options)
    return SimpleUploadedFile(f"My photo.{kind.lower()}", out.getvalue())


class NewsImageTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        User = get_user_model()
        self.user = User.objects.create_user("u", "u@igbmc.fr", "x")
        self.admin = User.objects.create_user("a", "a@igbmc.fr", "x", is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.news = News.objects.create(title="t", text="x")
        self.url = f"/api/news-admin/{self.news.pk}/image/"

    def send(self, upload):
        return self.client.post(self.url, {"image": upload}, format="multipart")

    def stored(self):
        self.news.refresh_from_db()
        return self.news.image

    def test_administrators_only(self):
        for user, status in ((None, 401), (self.user, 403)):
            self.client.force_authenticate(user)
            self.assertEqual(self.send(picture()).status_code, status)
            self.assertEqual(self.client.delete(self.url).status_code, status)
        self.assertFalse(self.stored())

    def test_only_the_pixels_are_kept(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # orientation: to be turned a quarter
        exif[0x010F] = "SecretCamera"
        upload = picture(size=(2000, 1000), exif=exif)
        answer = self.send(SimpleUploadedFile("p.jpg", upload.read() + b"<script>"))
        self.assertEqual(answer.status_code, 200)
        image = self.stored()
        self.assertRegex(image.name, r"^news/[0-9a-f]{32}\.webp$")
        self.assertEqual(answer.data["image"], f"/media/{image.name}")
        written = image.read()
        for hidden in (b"SecretCamera", b"<script>", b"EXIF"):
            self.assertNotIn(hidden, written)
        with Image.open(BytesIO(written)) as kept:
            self.assertEqual((kept.format, kept.size), ("WEBP", (800, 1600)))

    def test_what_is_not_a_small_picture_is_refused(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'
        for upload in (
            SimpleUploadedFile("a.svg", svg),
            SimpleUploadedFile("a.jpg", b"<html>"),
            SimpleUploadedFile("a.jpg", picture().read()[:100]),  # cut off
            picture("GIF"),
            SimpleUploadedFile("a.jpg", b"0" * (5 * 1024 * 1024 + 1)),
            "not a file",
        ):
            self.assertEqual(self.send(upload).status_code, 400)
        with mock.patch("mousetube_api.utils.news_image.MAX_PIXELS", 100):
            self.assertEqual(self.send(picture()).status_code, 400)
        self.assertFalse(self.stored())

    def test_no_file_is_left_behind(self):
        self.send(picture())
        first = self.stored().name
        storage = self.news.image.storage
        self.send(picture("PNG"))
        second = self.stored().name
        self.assertFalse(storage.exists(first))
        self.assertTrue(storage.exists(second))
        self.assertEqual(self.client.delete(self.url).status_code, 200)
        self.assertFalse(storage.exists(second))
        self.send(picture())
        last = self.stored().name
        self.client.delete(f"/api/news-admin/{self.news.pk}/")
        self.assertFalse(storage.exists(last))

    def test_the_other_fields_do_not_set_the_image(self):
        changed = {"title": "t2", "text": "x", "image": "/media/x", "image_alt": "alt"}
        answer = self.client.put(
            f"/api/news-admin/{self.news.pk}/", changed, format="json"
        )
        self.assertEqual(answer.status_code, 200)
        self.assertFalse(self.stored())
        self.assertEqual(self.news.image_alt, "alt")

"""The news: public reading of the published ones, writing and settings by administrators only."""

from django.contrib.auth import get_user_model
from django.test import TestCase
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

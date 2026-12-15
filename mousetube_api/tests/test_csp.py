"""The Content-Security-Policy of the HTML pages, the CSRF cookie, Swagger without a CDN."""

import re

from django.test import Client, TestCase


class ContentSecurityPolicyTests(TestCase):
    def policy(self, response):
        return response.headers["Content-Security-Policy"]

    def test_an_html_page_has_a_policy_and_its_inline_style_the_nonce(self):
        response = self.client.get("/accounts/login/cancelled/")
        policy = self.policy(response)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
        self.assertIn(f'<style nonce="{nonce}">', response.content.decode())

    def test_the_nonce_is_new_for_each_page(self):
        nonces = {
            re.search(
                r"nonce-([^']+)", self.policy(self.client.get("/admin/login/"))
            ).group(1)
            for _ in range(3)
        }
        self.assertEqual(len(nonces), 3)

    def test_an_answer_in_json_has_no_policy(self):
        response = self.client.get("/api/species/", HTTP_ACCEPT="application/json")
        self.assertNotIn("Content-Security-Policy", response.headers)

    def test_the_browsable_api_is_left_alone(self):
        response = self.client.get("/api/species/", HTTP_ACCEPT="text/html")
        self.assertIn("text/html", response["Content-Type"])
        self.assertNotIn("Content-Security-Policy", response.headers)

    def test_a_form_can_still_send_to_orcid(self):
        self.assertIn(
            "https://orcid.org", self.policy(self.client.get("/admin/login/"))
        )


class SwaggerAndCookieTests(TestCase):
    def test_swagger_is_served_by_this_server_with_no_inline_script(self):
        response = self.client.get("/swagger/")
        page = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("cdn.jsdelivr.net", page)
        self.assertIn("/static/drf_spectacular_sidecar/", page)
        self.assertNotIn("<script>", page)
        nonce = re.search(
            r"'nonce-([^']+)'", response.headers["Content-Security-Policy"]
        ).group(1)
        self.assertIn(f'<style nonce="{nonce}">', page)

    def test_the_swagger_script_is_still_served(self):
        response = self.client.get("/swagger/?script=")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/javascript")

    def test_the_csrf_cookie_is_not_readable_by_a_script(self):
        response = Client(enforce_csrf_checks=True).get("/admin/login/")
        self.assertTrue(response.cookies["csrftoken"]["httponly"])

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from mousetube_api.models import Protocol

FIELDS = {
    "animals_sex": "male(s)",
    "animals_age": "adult",
    "animals_housing": "grouped",
    "context_number_of_animals": "2",
    "context_duration": "short term (<1h)",
    "context_cage": "home cage",
    "context_bedding": "bedding",
    "context_light_cycle": "day",
}


class ProtocolCreationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(User.objects.create_user("maker"))

    def create(self, **changes):
        return self.client.post("/api/protocol/", {**FIELDS, **changes}, format="json")

    def test_the_same_fields_give_the_same_protocol(self):
        first, second = self.create(), self.create()
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Protocol.objects.count(), 1)

    def test_unspecified_is_accepted(self):
        for field in FIELDS:
            response = self.create(**{field: "unspecified"})
            self.assertEqual(response.status_code, 201, field)

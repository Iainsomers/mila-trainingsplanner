from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import CoachSettings


class RiegelSettingsTests(TestCase):
    def test_coach_can_save_four_zone_settings(self):
        coach = get_user_model().objects.create_user(username="riegel-coach", is_staff=True)
        self.client.force_login(coach)
        url = reverse("settings")
        page = self.client.get(url)
        self.assertEqual(
            page.context["riegel_rows"],
            [{"zone": zone, "factor": "1.00", "cutoff": 1000} for zone in range(2, 6)],
        )
        self.assertContains(page, "400 m result")
        data = {"save_riegel": "1"}
        for zone in range(2, 6):
            data.update({f"riegel_factor_{zone}": "1,06", f"riegel_cutoff_{zone}": "800"})
        self.assertRedirects(self.client.post(url, data), url)
        saved = CoachSettings.objects.get(user=coach)
        self.assertEqual(saved.riegel_zones, {
            str(zone): {"factor": "1.06", "cutoff": 800} for zone in range(2, 6)
        })
        self.assertEqual(self.client.post(url, {**data, "riegel_factor_2": "1.061"}).status_code, 400)
        saved.refresh_from_db()
        self.assertEqual(saved.riegel_zones["2"]["factor"], "1.06")

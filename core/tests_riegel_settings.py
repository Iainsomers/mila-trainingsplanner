from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import CoachAccess, CoachEvaluationSharing, CoachSettings


class RiegelSettingsTests(TestCase):
    def test_autosave_updates_only_the_submitted_field(self):
        users = get_user_model().objects
        coach = users.create_user(username="autosave-coach", is_staff=True)
        colleague = users.create_user(username="autosave-colleague", is_staff=True)
        CoachAccess.objects.create(owner=coach, grantee=colleague)
        self.client.force_login(coach)
        url = reverse("settings")
        self.assertNotContains(self.client.get(url), "Save settings")

        def save(field, value):
            return self.client.post(url, {"action": "autosave", "field": field, "value": value})

        self.assertEqual(save("riegel_factor_2", "1,06").status_code, 204)
        self.assertEqual(save("riegel_reference_2", "4:00").status_code, 204)
        self.assertEqual(save("riegel_cutoff_2", "").status_code, 400)
        self.assertEqual(save("see_session_km", "off").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-week", "on").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-training", "on").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-week", "off").status_code, 204)
        settings = CoachSettings.objects.get(user=coach)
        self.assertEqual(settings.riegel_zones["2"], {"factor": "1.06", "cutoff": 1000, "reference": "4:00"})
        self.assertTrue(settings.evaluations_enabled)
        self.assertFalse(settings.see_session_km)
        share = CoachEvaluationSharing.objects.get(owner=coach, grantee=colleague)
        self.assertTrue(share.training)
        self.assertFalse(share.week)

    def test_coach_can_save_four_zone_settings(self):
        coach = get_user_model().objects.create_user(username="riegel-coach", is_staff=True)
        self.client.force_login(coach)
        url = reverse("settings")
        page = self.client.get(url)
        self.assertEqual(
            page.context["riegel_rows"],
            [{"zone": zone, "factor": "1.00", "cutoff": 1000} for zone in range(2, 6)],
        )
        self.assertContains(page, ">Result</th>", count=2)
        self.assertContains(page, '<td class="text-end pt-0">400 m</td>', html=True)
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
        data.update(riegel_reference_2="4:00", riegel_reference_3="3:10", riegel_distance_m="300",
                    riegel_enabled="on")
        self.assertRedirects(self.client.post(url, data), url)
        page = self.client.get(url)
        self.assertEqual(page.context["riegel_rows"][0]["reference"], "4:00")
        self.assertEqual(page.context["riegel_rows"][1]["reference"], "3:10")
        self.assertEqual(page.context["riegel_distance_m"], 300)
        self.assertTrue(page.context["riegel_enabled"])
        data.update(riegel_reference_2="", riegel_distance_m="")
        del data["riegel_enabled"]
        self.assertRedirects(self.client.post(url, data), url)
        saved.refresh_from_db()
        self.assertNotIn("reference", saved.riegel_zones["2"])
        self.assertIsNone(saved.riegel_distance_m)
        self.assertFalse(saved.riegel_enabled)

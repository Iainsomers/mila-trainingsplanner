from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import CoachAccess, CoachEvaluationSharing, CoachSettings


class CoachSettingsAutosaveTests(TestCase):
    def test_autosave_updates_only_the_submitted_field(self):
        users = get_user_model().objects
        coach = users.create_user(username="autosave-coach", is_staff=True)
        colleague = users.create_user(username="autosave-colleague", is_staff=True)
        CoachAccess.objects.create(owner=coach, grantee=colleague)
        self.client.force_login(coach)
        url = reverse("settings")
        page = self.client.get(url)
        self.assertNotContains(page, "Save settings")
        self.assertNotContains(page, "Riegel formula")

        def save(field, value):
            return self.client.post(url, {"action": "autosave", "field": field, "value": value})

        self.assertEqual(save("see_session_km", "off").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-week", "on").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-training", "on").status_code, 204)
        self.assertEqual(save(f"evaluation-share-{colleague.pk}-week", "off").status_code, 204)
        settings = CoachSettings.objects.get(user=coach)
        self.assertTrue(settings.evaluations_enabled)
        self.assertFalse(settings.see_session_km)
        share = CoachEvaluationSharing.objects.get(owner=coach, grantee=colleague)
        self.assertTrue(share.training)
        self.assertFalse(share.week)

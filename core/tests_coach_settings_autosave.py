from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Athlete, CoachAccess, CoachEvaluationSharing, CoachSettings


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

    def test_first_names_only_in_individual_plans_preserves_duplicate_names(self):
        coach = get_user_model().objects.create_user(username="first-names-coach", is_staff=True)
        for name in ("Sara Janssen", "sara de Vries", "Lynn van den Berg"):
            athlete = Athlete.objects.create(owner=coach, name=name, birth_year=2000, gender="X")
        self.client.force_login(coach)
        settings_url = reverse("settings")
        self.assertContains(self.client.get(settings_url), "First names only")
        self.assertFalse(CoachSettings.objects.get(user=coach).individual_plans_first_names_only)
        url = reverse("flex_planner") + f"?weeks=1&athletes={athlete.pk}"
        self.assertContains(self.client.get(url), "Lynn van den Berg")
        self.assertEqual(self.client.post(settings_url, {
            "action": "autosave", "field": "individual_plans_first_names_only", "value": "on",
        }).status_code, 204)
        page = self.client.get(url)
        self.assertContains(page, "<span>Lynn</span>", html=True)
        self.assertContains(page, "Sara Janssen")
        self.assertContains(page, "sara de Vries")
        self.assertEqual(page.context["selected_athletes"][0].name, "Lynn van den Berg")

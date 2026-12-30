from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import Athlete, CoachAccess, CoachEvaluationSharing, CoachSettings, Team, TrainingPlan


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

    def test_loopland_style_is_opt_in_and_team_scoped(self):
        users = get_user_model().objects
        coach = users.create_user(username="loopland-coach", is_staff=True)
        team = Team.objects.get(name="LLG")
        settings = CoachSettings.objects.create(user=coach, team=team)
        other = users.create_user(username="other-coach", is_staff=True)
        CoachSettings.objects.create(user=other, team=Team.objects.get_or_create(name="Atverni")[0])
        athlete_user = users.create_user(username="loopland-runner")
        Athlete.objects.create(owner=coach, team=team, name="Loopland Runner", birth_year=2000, gender="X")
        url = reverse("settings")
        stylesheet = "core/brand/loopland/planner.css"
        self.client.force_login(coach)
        self.assertFalse(settings.loopland_style_enabled)
        self.assertContains(self.client.get(url), "Loopland Gelderland style")
        self.assertNotContains(self.client.get(url), stylesheet)
        payload = {"action": "autosave", "field": "loopland_style_enabled", "value": "on"}
        self.assertEqual(self.client.post(url, payload).status_code, 204)
        self.assertContains(self.client.get(url), stylesheet)
        palette = dict(payload, field="loopland_papendal")
        marker = 'data-loopland="papendal"'
        self.assertNotContains(self.client.get(url), marker)
        self.assertContains(self.client.get(url), 'Papendal')
        self.assertEqual(self.client.post(url, dict(palette, value="bad")).status_code, 400)
        self.assertEqual(self.client.post(url, palette).status_code, 204)
        self.assertContains(self.client.get(url), marker)
        plan = TrainingPlan.objects.create(owner=coach, name="Coach week", plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        athlete = Athlete.objects.get(owner=coach, name="Loopland Runner")
        coach_routes = [
            ("planning_overview", []), ("trainer_planning", []),
            ("trainer_planning_detail", [plan.pk]), ("coach_athletes", []),
            ("coach_athlete_edit", [athlete.pk]), ("coach_groups", []),
            ("trainer_stats", []), ("trainer_athlete_stats", [athlete.pk]),
            ("year_planner", []), ("evaluations", []),
            ("coach_tools", []), ("daily_overview", []), ("daily_overview_other", []),
            ("race_calendar", []), ("coach_saved_trainings", []), ("settings", []),
            ("standard_strength_list", []), ("track_timer", []), ("garmin_connections", []),
        ]
        for name, args in coach_routes:
            with self.subTest(page=name):
                page = self.client.get(reverse(name, args=args), follow=True)
                self.assertContains(page, 'class="loopland-coach"')
                self.assertContains(page, stylesheet)
        legacy = TrainingPlan.objects.create(owner=coach, name="Coach legacy calendar")
        calendar_page = self.client.get(reverse("calendar") + f"?plan={legacy.pk}")
        self.assertContains(calendar_page, 'class="loopland-coach"')
        self.assertContains(calendar_page, 'class="table-responsive calendar-scroll"')
        general_page = self.client.get(reverse("trainer_planning_detail", args=[plan.pk]) + "?weeks=2")
        self.assertContains(general_page, 'class="trainer-planning-table"', count=2)
        diary_page = self.client.get(reverse("athlete_year_calendar") + f"?athlete={athlete.pk}", follow=True)
        self.assertContains(diary_page, 'class="loopland-coach"')
        self.assertContains(diary_page, 'athlete-year-calendar-page')
        planner_url = reverse("flex_planner") + f"?weeks=2&athletes={athlete.pk}"
        planner_page = self.client.get(planner_url)
        self.assertContains(planner_page, 'class="loopland-coach"')
        self.assertContains(planner_page, 'class="container-fluid flex-planner-page"')
        self.assertContains(planner_page, 'class="flex-table"', count=2)
        self.assertContains(planner_page, marker)
        self.assertContains(general_page, marker)
        self.client.force_login(athlete_user)
        athlete_page = self.client.get(reverse("planning_overview"), follow=True)
        self.assertContains(athlete_page, stylesheet)
        self.assertContains(athlete_page, marker)
        self.assertEqual(self.client.post(url, palette).status_code, 403)
        self.assertNotContains(athlete_page, 'class="loopland-coach"')
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.client.force_login(other)
        self.assertNotContains(self.client.get(url), "Loopland Gelderland style")
        self.assertEqual(self.client.post(url, palette).status_code, 403)
        self.assertNotContains(self.client.get(url), 'class="loopland-coach"')
        self.assertNotContains(self.client.get(url), stylesheet)
        self.assertNotContains(self.client.get(planner_url), 'class="container-fluid flex-planner-page"')
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("login")), stylesheet)
        self.client.force_login(coach)
        self.assertEqual(self.client.post(url, dict(palette, value="off")).status_code, 204)
        self.assertNotContains(self.client.get(url), marker)
        self.assertContains(self.client.get(url), stylesheet)
        payload["value"] = "off"
        self.assertEqual(self.client.post(url, payload).status_code, 204)
        self.assertNotContains(self.client.get(url), stylesheet)

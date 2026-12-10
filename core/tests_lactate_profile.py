from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Athlete, CoachAccess, CoachSettings, EvaluationLactateLog, TrainingPlan, TrainingSlot
from core.views.coach import _add_months


class LactateProfileTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user("lactate-coach", is_staff=True)
        self.athlete = self.create_athlete(self.coach, "Athlete Alpha")
        self.url = reverse("daily_overview_other")
        self.client.force_login(self.coach)

    def create_athlete(self, owner, name, **settings):
        return Athlete.objects.create(owner=owner, name=name, birth_year=2000, gender="X", **settings)

    def log(self, athlete, day, slot, rows):
        return EvaluationLactateLog.objects.create(athlete=athlete, date=day, slot_index=slot, rows=rows)

    def test_counts_each_lactate_field_in_the_inclusive_12_month_window(self):
        today = timezone.localdate()
        since = _add_months(today, -12)
        zero = self.create_athlete(self.coach, "Athlete Zero")
        hidden = self.create_athlete(self.coach, "Athlete Hidden", training_reports_enabled=False)
        outsider = self.create_athlete(get_user_model().objects.create_user("other-coach", is_staff=True), "Outside Team")
        self.log(self.athlete, since, 1, [{"rep": 1, "lactate": "2,5"}, {"rep": 2, "lactate": "2,5"},
                                          {"rep": 3, "rpe": "6"}, {"rep": 4, "lactate": " "}])
        self.log(self.athlete, today, 2, [{"rep": 1, "lactate": "0"}])
        for day in (since - timedelta(days=1), today + timedelta(days=1)):
            self.log(self.athlete, day, 1, [{"rep": 1, "lactate": "4"}])
        for athlete in (hidden, outsider):
            self.log(athlete, today, 1, [{"rep": 1, "lactate": "4"}])

        self.assertContains(self.client.get(self.url), "Lactate Profile")
        response = self.client.get(self.url, {"view": "lactate_profile"})
        self.assertEqual(response.context["lactate_rows"], [(self.athlete, 3), (hidden, None), (zero, 0)])
        self.assertNotContains(response, outsider.name)

    def test_athlete_login_is_denied(self):
        self.client.force_login(get_user_model().objects.create_user("lactate-athlete"))
        self.assertEqual(self.client.get(self.url, {"view": "lactate_profile"}).status_code, 403)
        self.assertEqual(self.client.get(self.url, {"view": "lactate_profile", "athlete": self.athlete.pk}).status_code, 403)

    def test_details_show_one_row_per_measurement_with_newest_first(self):
        today = timezone.localdate()
        older = _add_months(today, -13)
        first = {"rep": 3, "lactate": "4,3", "rpe": "7", "length": "400", "speed": "3:13",
                 "hr": "169", "end_hr": "174", "comment": "Last rep"}
        self.log(self.athlete, today, 2, [{"rep": 1, "lactate": "3,2"}, {"rep": 2, "rpe": "5"}, first])
        self.log(self.athlete, today, 1, [{"rep": 1, "lactate": "2,7"}])
        self.log(self.athlete, older, 2, [{"rep": 1, "lactate": "1,8"}])
        overview = self.client.get(self.url, {"view": "lactate_profile"})
        self.assertContains(overview, f"?view=lactate_profile&amp;athlete={self.athlete.pk}")
        response = self.client.get(self.url, {"view": "lactate_profile", "athlete": self.athlete.pk})
        self.assertEqual([(day, slot, row["lactate"]) for day, slot, row in response.context["lactate_measurements"]],
                         [(today, 2, "4,3"), (today, 2, "3,2"), (today, 1, "2,7"), (older, 2, "1,8")])
        for value in ("Last rep", "3:13", "169", "174", "400"):
            self.assertContains(response, value)

    def test_shared_coach_without_training_report_access_cannot_see_count(self):
        other = get_user_model().objects.create_user("lactate-shared-coach", is_staff=True)
        CoachAccess.objects.create(owner=self.coach, grantee=other, can_edit=False)
        CoachSettings.objects.update_or_create(user=self.coach, defaults={"evaluation_sharing_enabled": True})
        self.log(self.athlete, timezone.localdate(), 1, [{"rep": 1, "lactate": "4"}])
        self.client.force_login(other)
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.pk
        session.save()
        response = self.client.get(self.url, {"view": "lactate_profile"})
        self.assertEqual(response.context["lactate_rows"], [(self.athlete, None)])
        self.assertEqual(self.client.get(self.url, {"view": "lactate_profile", "athlete": self.athlete.pk}).status_code, 404)

    def test_details_fill_missing_fields_from_same_daypart_and_rep(self):
        day = timezone.localdate()
        plan = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        TrainingSlot.objects.create(
            plan=plan, athlete=self.athlete, date=day, slot_index=1, source="watch_f",
            watch_main_reps=[{}, {}, {}, {
                "distance_m": 2000, "pace_seconds_per_km": 209, "average_hr": 152, "hr_tail": 161,
            }],
        )
        stored = [{"rep": 4, "lactate": "3.6", "hr": "153"}, {"rep": 5, "lactate": "2.5"}]
        log = self.log(self.athlete, day, 1, stored)
        self.log(self.athlete, day, 2, [{"rep": 4, "lactate": "4"}])
        response = self.client.get(self.url, {"view": "lactate_profile", "athlete": self.athlete.pk})
        pm, unknown_rep, matched = [row for _, _, row in response.context["lactate_measurements"]]
        self.assertNotIn("end_hr", pm)
        self.assertNotIn("end_hr", unknown_rep)
        self.assertEqual(matched, {**stored[0], "length": "2000", "speed": "3:29", "end_hr": "161", "color": "red"})
        log.refresh_from_db()
        self.assertEqual(log.rows, stored)

    def test_row_colors_and_session_popup_use_the_recorded_training(self):
        day = timezone.localdate()
        plan = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        slot = TrainingSlot.objects.create(
            plan=plan, athlete=self.athlete, date=day, slot_index=2,
            watch_training_snapshot={"segments": [{"type": "CORE", "text": "4*400m Z3", "zone": "3", "order": 0}]},
        )
        slot.segments.create(type="CORE", text="Planned session")
        self.log(self.athlete, day, 2, [
            {"rep": rep, "lactate": value}
            for rep, value in enumerate(("0,9", "1", "2,0", "2,01", "4", "4,01", "8"), 1)
        ])
        params = {"view": "lactate_profile", "athlete": self.athlete.pk}
        response = self.client.get(self.url, params)
        self.assertEqual([row["color"] for _, _, row in response.context["lactate_measurements"]],
                         ["blue", "green", "red", "red", "pink", "pink", "gray"])
        self.assertContains(response, "Z2: 1–2.0")
        self.assertContains(response, "Z3: 2.0–4.0")
        Athlete.objects.filter(pk=self.athlete.pk).update(lactate_lt1="2,4 mmol/L", lactate_lt2="4.6")
        personalized = self.client.get(self.url, params)
        self.assertContains(personalized, "Z3: 2,4–4.6")
        self.assertContains(personalized, "Z4: 4.6–8")
        self.assertContains(response, "data-lactate-session=")
        self.assertContains(response, "lactate-session-dialog")
        params["session"] = day.isoformat()
        self.assertEqual(self.client.get(self.url, {**params, "slot": 2}).json(),
                         {"segments": [{"label": "Main", "text": "4*400m Z3", "zone": "3"}]})
        self.assertEqual(self.client.get(self.url, {**params, "slot": 1}).status_code, 404)

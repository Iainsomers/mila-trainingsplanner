import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Athlete, CoachSettings, TrainingPlan, TrainingSlot
from core.views.calendar import _annotate_slot_segment_display_times, _clone_slot_for_display
from core.zone_adjustments import offsets_for_day


class TemporaryZoneAdjustmentTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user("zone-coach", is_staff=True)
        self.athlete = Athlete.objects.create(
            owner=self.coach, name="Runner", birth_year=2000, gender="X", zone_speed_mps={"2": 4},
        )
        self.client.force_login(self.coach)
        self.planner = reverse("flex_planner")
        self.url = f"{self.planner}?zone_adjustment={self.athlete.pk}"
        self.today = timezone.localdate()
        self.end = self.today + timedelta(weeks=8)
        self.settings = {
            "start": self.today.isoformat(), "end": self.end.isoformat(), "taper": True,
            "offsets": {"1": 0, "2": 20, "3": -7, "4": 0, "5": 0},
        }

    def test_feature_visibility_save_and_reopen(self):
        self.assertNotContains(self.client.get(self.planner), 'id="adjust-zones-open"')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post("/settings/", {
            "action": "autosave", "field": "zone_adjustments_enabled", "value": "on",
        }).status_code, 204)
        self.assertContains(self.client.get(self.planner), 'id="adjust-zones-open"')
        self.assertEqual(self.client.get(self.url).json()["default_end"], self.end.isoformat())
        response = self.client.post(self.url, json.dumps(self.settings), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.client.get(self.url).json()["settings"], self.settings)

    def test_rejects_past_start_invalid_pace_and_other_coach(self):
        CoachSettings.objects.create(user=self.coach, zone_adjustments_enabled=True)
        for payload in (
            {**self.settings, "start": (self.today - timedelta(days=1)).isoformat()},
            {**self.settings, "offsets": {**self.settings["offsets"], "2": -250}},
        ):
            self.assertEqual(self.client.post(self.url, json.dumps(payload), content_type="application/json").status_code, 400)
        other = get_user_model().objects.create_user("another-zone-coach", is_staff=True)
        CoachSettings.objects.create(user=other, zone_adjustments_enabled=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_target_times_follow_linear_taper_without_modifying_base_zones(self):
        self.athlete.temporary_zone_adjustment = self.settings
        plan = TrainingPlan.objects.create(owner=self.coach, name="Zone test")
        slot = TrainingSlot.objects.create(plan=plan, athlete=self.athlete, date=self.today, slot_index=1)
        slot.segments.create(type="CORE", text="2*1000m z2", zone="2", distance_m=1000, reps=2, order=1)
        for day, expected in ((self.today, "4:30"), (self.today + timedelta(weeks=4), "4:20"),
                              (self.end, "4:10"), (self.end + timedelta(days=1), "4:10")):
            with self.subTest(day=day):
                result = _annotate_slot_segment_display_times(_clone_slot_for_display(slot), self.athlete, day=day)
                self.assertIn(expected, result.display_segments[0].display_text)
        self.assertEqual(self.athlete.get_zone_speed_mps()["2"], 4)
        self.assertEqual(offsets_for_day({**self.settings, "taper": False}, self.end)["2"], 20)

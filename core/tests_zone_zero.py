from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.alternative import parse_alternative_text
from core.garmin_d import hr_zone
from core.garmin_f import segment_targets
from core.models import Athlete, CoachSettings, TrainingPlan, TrainingSlot
from core.parser import parse_segment_text
from core.views.calendar import (_annotate_slot_segment_display_times, _clone_slot_for_display,
                                 _ayc_slot_loads_for_totals, _ayc_slot_session_zones)
from core.views.polar_raw import lap_zone_paces
from core.zones import z0_hr_limit


class RunningZoneZeroTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="z0-coach", is_staff=True)
        self.athlete = Athlete.objects.create(owner=self.coach, name="Runner", birth_year=2000, gender="X",
                                              zone_speed_mps={"1": 1000 / 300}, zone_hr_bpm={"1": "145"})

    def test_default_thresholds_and_alternative(self):
        self.assertAlmostEqual(self.athlete.get_zone_speed_mps()["0"], 1000 / 390)
        self.assertEqual(z0_hr_limit(self.athlete.zone_hr_bpm), "135")
        for seconds, label in ((390, "Z0"), (389, "Z1"), (300, "Z1")):
            self.assertEqual(lap_zone_paces(1000, seconds * 1000, self.athlete)[0], label)
        self.assertEqual(hr_zone(self.athlete, 135, running=True), "0")
        self.assertEqual(hr_zone(self.athlete, 136, running=True), "1")
        self.assertEqual(hr_zone(self.athlete, 135), "1")
        self.assertFalse(parse_alternative_text("Cycling 10' Z0").ok)
        self.assertEqual(parse_alternative_text("Cycling 10' Z1").zone, 1)
        self.assertEqual(parse_segment_text("1000m Z0").zone, 0)
        self.assertEqual(segment_targets("wu", "1000m")[0][2], "0")
        self.assertEqual(segment_targets("cd", "1000m Z1")[0][2], "1")

    def test_previous_training_and_separate_display_preferences(self):
        coach_settings, _ = CoachSettings.objects.get_or_create(user=self.coach)
        self.assertFalse(coach_settings.split_z0_z1)
        self.assertFalse(self.athlete.split_z0_z1)
        self.athlete.split_z0_z1 = True
        self.athlete.save(update_fields=["split_z0_z1"])
        coach_settings.refresh_from_db()
        self.assertFalse(coach_settings.split_z0_z1)
        plan = TrainingPlan.objects.create(owner=self.coach, name="Zone zero")
        slot = TrainingSlot.objects.create(plan=plan, athlete=self.athlete, date=date(2026, 12, 21), slot_index=1)
        slot.segments.create(type="WU", text="1000m Z0", zone="0", distance_m=1000)
        slot.segments.create(type="CORE", text="1000m Z1", zone="1", distance_m=1000)
        self.athlete.display_split_z0_z1 = False
        self.assertEqual(_ayc_slot_session_zones(slot, self.athlete), [{"zone": "1", "km": "2.0"}])
        display = _annotate_slot_segment_display_times(_clone_slot_for_display(slot), self.athlete)
        segment = display.segments.all()[0]
        self.assertIn("Z0", segment.display_text)
        self.assertEqual(segment.zone, "0")
        from django.template.loader import render_to_string
        self.assertIn("pill-z0", render_to_string("core/partials/segment_display.html", {"seg": segment}))
        self.athlete.display_split_z0_z1 = True
        self.assertEqual(_ayc_slot_session_zones(slot, self.athlete), [{"zone":"0", "km":"1.0"}, {"zone":"1", "km":"1.0"}])
        old = TrainingSlot.objects.create(plan=plan, athlete=self.athlete, date=date(2026, 12, 20), slot_index=1,
                                          running_zero_zone=False, source="watch_f",
                                          watch_loads=[{"segment":"WU", "meters":1000, "seconds":400, "zone":"1"}])
        self.assertEqual(_ayc_slot_loads_for_totals(old, self.athlete)[0]["zone"], "1")

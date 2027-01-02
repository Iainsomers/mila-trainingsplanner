from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.garmin_f import template_fields, checked_alternative_edit, checked_planned_alternative, checked_mapping, find_laps, matches_target, model_e_suggestion, preview_distance_tolerance, targets
from core.models import Athlete, GarminActivity, GarminActivitySummary, GarminEConversation, GarminFPreview, TrainingSlot
from core.views.garmin import CONSENT_VERSION
from core.views.garmin_f import checked_planned_match
from core.watch_processing import structured_segment_loads, align_watch_loads


def example():
    template = dict(wu="1000m z1", main1="2*1000m z2", main2="500m z3", main3="", cd="1000m z1")
    values = [(1000,300),(1000,240),(100,60),(1000,230),(100,45),(500,100),(1000,310)]
    part = {"watch_loads": [dict(meters=m, seconds=s, zone="1", segment="CORE") for m,s in values]}
    mapping = dict(wu=[[1]],main1=[[2],[4]],main2=[[6]],main3=[],cd=[[7]])
    return template,part,mapping,[3,5]


class GarminFMappingTests(SimpleTestCase):
    def test_alternative_accepts_running_pause_notation_and_measured_recoveries(self):
        durations = [900, 180, 45, 191, 45, 180, 46, 181, 45] + [180, 45] * 5 + [180, 435]
        part = dict(alternative_label="Elliptical", training_fields={"alt": "Elliptical"},
                    alternative_laps=[{"seconds": seconds} for seconds in durations])
        for notation in ("10*3' z2 p45", "1*(10*3') z2 p45", "10×3' Z2 p45sec"):
            with self.subTest(notation=notation):
                edits = [
                    {"text": "Elliptical 15' Z1", "laps": [1], "role": "Warm-up"},
                    {"text": notation, "laps": [], "role": "Work"},
                    {"text": "Elliptical 7'15 Z1", "laps": [21], "role": "Cooldown"},
                ]
                fields, loads = checked_alternative_edit(part, edits, None)
                self.assertEqual(len(loads), 3)
                self.assertIn("10*3' Z2 p45s", fields["alt"])
                self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"] if lap["role"] == "Work"],
                                 list(range(2, 21, 2)))
                self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"] if lap["role"] == "Recovery"],
                                 list(range(3, 21, 2)))
                self.assertEqual(loads[1]["alt_laps"][2]["seconds"], 191)
                self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))
                planned = checked_planned_alternative(part, ["15' Z1", notation, "7'15 Z1"])
                self.assertEqual(planned, (fields, loads))

    def test_alternative_multiple_compact_main_blocks_find_all_recoveries(self):
        # The two-minute set pause belongs to the preceding block; a final
        # 30-second recovery before the cooldown remains in Main 2.
        durations = [900] + [180, 45] * 9 + [191, 120] + [60, 30] * 5 + [435]
        part = dict(alternative_label="Elliptical", training_fields={"alt": "Elliptical"},
                    alternative_laps=[{"seconds": seconds, "end_hr": 155} for seconds in durations])
        sections = ["15' Z1", "10*3' Z2 p45", "5*1' Z3 p30", "7'15 Z1"]
        edits = [dict(text=text, laps=[], role=role) for text, role in
                 zip(sections, ("Warm-up", "Work", "Work", "Cooldown"))]
        fields, loads = checked_alternative_edit(part, edits, None)
        self.assertEqual(len(loads), 4)
        self.assertIn("10*3' Z2 p45", fields["alt"])
        self.assertIn("5*1' Z3 p30", fields["alt"])
        self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"] if lap["role"] == "Work"],
                         list(range(2, 21, 2)))
        self.assertEqual([lap["lap"] for lap in loads[2]["alt_laps"] if lap["role"] == "Work"],
                         list(range(22, 31, 2)))
        recovery = [lap for load in loads for lap in load["alt_laps"] if lap["role"] == "Recovery"]
        self.assertEqual([lap["lap"] for lap in recovery], list(range(3, 32, 2)))
        self.assertTrue(all(lap["zone"] == "1" for lap in recovery))
        self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))
        self.assertEqual(checked_planned_alternative(part, sections), (fields, loads))
        # Reopening full source ranges also works after the automatic result.
        for edit, load in zip(edits, loads):
            edit["laps"] = [lap["lap"] for lap in load["alt_laps"]]
        self.assertEqual(checked_alternative_edit(part, edits, None), (fields, loads))

    def test_alternative_multiple_blocks_distinguish_set_pause_from_one_minute_work(self):
        durations = [900] + [180, 45] * 9 + [180, 60] + [60, 30] * 4 + [60, 435]
        part = dict(alternative_label="Cycling", training_fields={"alt": "Cycling"},
                    alternative_laps=[{"seconds": seconds} for seconds in durations])
        _, loads = checked_planned_alternative(part, ["10*3' Z2 p45", "5*1' Z3 p30"])
        self.assertEqual([lap["lap"] for lap in loads[2]["alt_laps"] if lap["role"] == "Work"],
                         [22, 24, 26, 28, 30])
        self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"] if lap["role"] == "Recovery"][-1], 21)
        part["alternative_laps"][-1]["seconds"] = 30
        _, loads = checked_planned_alternative(part, ["10*3' Z2 p45", "5*1' Z3 p30"])
        self.assertEqual(loads[-1]["alt_laps"][-1]["role"], "Recovery")
        self.assertEqual(loads[-1]["alt_laps"][-1]["seconds"], 30)


    def test_alternative_work_reps_ignore_variation_in_recovery_lengths(self):
        durations = [600, 180, 75, 181, 167, 180, 75, 180, 172, 180, 149]
        part = dict(alternative_label="Elliptical", training_fields={"alt": "Elliptical"}, alternative_laps=[
            {"seconds": seconds} for seconds in durations
        ])
        edits = [
            dict(text="10' Z1", laps=[1], role="Warm-up"),
            dict(text="5*3' Z2", laps=[2, 4], role="Work"),
        ]
        fields, loads = checked_alternative_edit(part, edits, None)
        self.assertIn("5*3' Z2 p75s", fields["alt"])
        self.assertEqual(checked_planned_alternative(part, ["5*3' Z2"]), (fields, loads))
        main = loads[1]["alt_laps"]
        self.assertEqual([lap["seconds"] for lap in main if lap["role"] == "Recovery"], [75, 167, 75, 172])
        self.assertTrue(all(lap["zone"] == "1" for lap in main if lap["role"] == "Recovery"))
        self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))
        edits[1]["text"] = "5*3' Z2 p75s"
        self.assertEqual(checked_alternative_edit(part, edits, None), (fields, loads))
        _, zoneless = checked_planned_alternative(part, ["5*3'"])
        self.assertTrue(all(lap["zone"] == "1" for lap in zoneless[1]["alt_laps"]))

    def test_clear_intervals_allow_an_outlier_and_high_recovery_hr(self):
        part = {"watch_loads": [
            dict(meters=300, seconds=55, pace_zone="Z4"),
            dict(meters=87.12, seconds=31, pace_zone="Z1", hr_zone="Z3"),
            dict(meters=326.64, seconds=55, pace_zone="Z4"),
            dict(meters=141, seconds=260, pace_zone="Z1"),
            dict(meters=304, seconds=55, pace_zone="Z4"),
        ]}
        template = dict(wu="", main1="3x300m Z3", main2="", main3="", cd="")
        mapping = {"main1": [[1], [3], [5]]}
        _, loads = checked_mapping(part, template, mapping, [])
        self.assertEqual(loads[2]["meters"], 326.64)
        self.assertEqual(loads[2]["ai_nominal_m"], 300)
        self.assertEqual(loads[1]["f_field"], "recovery")
        _, planned, recovery, _, _ = checked_planned_match(part, json.dumps(template), preview=True)
        self.assertEqual(planned["main1"], mapping["main1"])
        self.assertEqual(recovery, [2, 4])
        part["watch_loads"][1]["pace_zone"] = "Z3"
        with self.assertRaisesRegex(ValueError, "Lap 2 cannot count as recovery"):
            checked_mapping(part, template, mapping, [])
        part["watch_loads"][0]["meters"] = 328
        with self.assertRaisesRegex(ValueError, "expected 300 m"):
            checked_mapping(part, template, mapping, [])

    def test_plan_matches_eight_kilometre_run_with_short_tail(self):
        part = {"watch_loads": [
            {"meters": meters, "seconds": seconds, "zone": "1", "pace_zone": "Z1"}
            for meters, seconds in [(1000, 280)] * 8 + [(53.22, 14.82)]
        ]}
        for wu, main, sprint in (("", "8km", ""), ("", "8km Z1", "8x100m"), ("8km", "", "8x100m")):
            plan = json.dumps(dict(wu=wu, main1=main, main2="", main3="", cd="", sprint=sprint))
            _, mapping, recovery, fields, loads = checked_planned_match(part, plan, preview=True)
            self.assertEqual(mapping["main1"], [list(range(1, 10))])
            self.assertEqual(fields["main"], "8km Z1")
            self.assertNotIn("sprint", fields)
            self.assertEqual(recovery, [])
            self.assertAlmostEqual(sum(load["meters"] for load in loads), 8053.22)
            if sprint:
                with self.assertRaises(ValueError):
                    checked_planned_match(part, plan)

    def test_timed_easy_run_without_separate_sprints(self):
        lap = dict(meters=14102.41, seconds=3759, zone="1", pace_zone="Z1")
        for key in ("wu", "main1"):
            plan = dict(wu="", main1="", main2="", main3="", cd="", sprint="10x100m")
            plan[key] = "60min z1"
            raw = json.dumps(plan)
            part = {"watch_loads": [lap.copy()]}
            _, mapping, recovery, fields, loads = checked_planned_match(part, raw, preview=True)
            self.assertEqual(mapping["main1"], [[1]])
            self.assertEqual(fields["main"], "14102m Z1")
            self.assertNotIn("sprint", fields)
            self.assertEqual(recovery, [])
            self.assertEqual((loads[0]["meters"], loads[0]["seconds"]), (14102.41, 3759))
            for invalid in (dict(lap, seconds=3900), dict(lap, pace_zone="Z6", zone="6")):
                with self.assertRaises(ValueError):
                    checked_planned_match({"watch_loads": [invalid]}, raw, preview=True)
            with self.assertRaises(ValueError):
                checked_planned_match(part, raw)

    def test_planned_forest_intervals_match_with_measured_warmup_and_cooldown(self):
        meters = [10027.58, 1685.03, 108.61, 1198.76, 184.37, 614.59, 303.66,
                  1657.51, 205.97, 1156.6, 112.48, 612.49, 185]
        times = [2550.75, 360.38, 63.73, 240.76, 60.45, 120.16, 120.65,
                 360.23, 60.72, 240.25, 62.16, 120.99, 53.2]
        part = {"watch_loads": [
            {"meters": distance, "seconds": seconds} for distance, seconds in zip(meters, times)
        ]}
        template = dict(wu="2000m", main1="2*(1700m - 1200m - 600m) Z2",
                        main2="", main3="", cd="1500m")
        with self.assertRaises(ValueError):
            checked_planned_match(part, json.dumps(template))
        _, mapping, recovery, fields, _ = checked_planned_match(part, json.dumps(template), preview=True)
        self.assertEqual(mapping["main1"], [[2], [4], [6], [8], [10], [12]])
        self.assertEqual(recovery, [3, 5, 7, 9, 11])
        self.assertEqual((fields["wu"], fields["cd"]), ("10028m", "185m"))
        ai_loads = deepcopy(part["watch_loads"])
        ai_loads[0]["segment"] = "WU"
        for rep, lap in enumerate([2, 4, 6, 8, 10, 12, 13], 1):
            ai_loads[lap-1].update(segment="CORE", work_rep=True, ai_rep=rep)
        proposal = {"e_usable": True, "watch_loads": ai_loads, "training_fields": {
            "main": " // ".join(["1700 m Z2", "1200 m Z2", "600 m Z2"] * 2 + ["185 m Z1"]),
        }}
        suggested, assigned = model_e_suggestion(part, proposal)
        self.assertEqual(suggested["wu"], "10028m")
        self.assertEqual(assigned["main1"], [[2], [4], [6], [8], [10], [12]])
        self.assertEqual(assigned["main2"], [[13]])
        checked_mapping(part, suggested, assigned, [], distance_margin=preview_distance_tolerance)

    def test_combined_timed_intervals_complete_from_first_assigned_rep(self):
        template = dict(wu="2558m", main1='40*45" Z2 p15', main2="", main3="", cd="")
        laps = [(1000, 321), (1000, 314), (558, 167), (150, 45), (45, 15)]
        laps += [(208, 46), (49, 15)] * 39 + [(210, 45), (30, 50)]
        part = {"watch_loads": [dict(meters=m, seconds=s) for m, s in laps]}
        facts = [dict(lap=i, distance_m=m, duration_s=s) for i, (m, s) in enumerate(laps, 1)]
        from core.garmin_f import segment_targets
        expected = {key: segment_targets(key, text) for key, text in template.items()}
        mapping = find_laps(facts, expected, {"wu": [[1, 2, 3]], "main1": [[6]]}, {85}, template)
        self.assertEqual(mapping["main1"], [[lap] for lap in range(6, 85, 2)])
        fields, _ = checked_mapping(part, template, mapping, [], excluded=[85])
        self.assertEqual(fields["main"], template["main1"])

    def test_red_zones_follow_selected_measurement(self):
        from core.views.garmin_f import mark_overwritten_zones

        loads = [
            dict(segment="CORE", work_rep=True, zone=pace, pace_zone=f"Z{pace}", hr_zone=f"Z{hr}")
            for pace, hr in [("3", "3"), ("3", "2"), ("4", "3"), ("4", "3"),
                             ("5", "3"), ("5", "3"), ("5", "4")]
        ]
        speed_loads = deepcopy(loads)
        mark_overwritten_zones(speed_loads, "speed")
        self.assertFalse(any(lap.get("f_zone_overwritten") for lap in speed_loads))
        mark_overwritten_zones(loads, "hr")
        self.assertEqual([lap.get("f_comparison_zone") for lap in loads],
                         [None, "2", "3", "3", "3", "3", "4"])

    def test_removed_high_zone_lap_is_excluded_before_recovery_validation(self):
        template, part, mapping, recovery = example()
        template["main2"] = ""
        mapping["main2"] = []
        part["watch_loads"][5]["pace_zone"] = "Z4"
        _, loads = checked_mapping(part, template, mapping, recovery, excluded=[6])
        self.assertEqual(loads[5]["f_field"], "excluded")
        self.assertEqual(loads[4]["f_field"], "recovery")
        with self.assertRaisesRegex(ValueError, "Excluded"):
            checked_mapping(part, template, mapping, recovery, excluded=[2])

    def test_alternative_accepts_short_final_recovery_and_preserves_measured_time(self):
        text = """40*(1' Z2 - 30" Z1)"""
        durations = [60, 30] * 40
        durations[0], durations[1], durations[-1] = 59, 31, 2
        part = {"training_fields": {"alt": "Indoor Cycling"}, "alternative_label": "Indoor Cycling",
                "alternative_laps": [{"seconds": seconds} for seconds in durations]}
        for check in (
            lambda: checked_alternative_edit(part, [{"text": text, "laps": [], "role": "Work"}], None),
            lambda: checked_planned_alternative(part, [text]),
        ):
            _, loads = check()
            self.assertEqual(len(loads), 1)
            self.assertEqual(loads[0]["seconds"], 3572)
            self.assertEqual(len(loads[0]["alt_laps"]), 80)
            self.assertEqual((loads[0]["alt_laps"][-1]["seconds"], loads[0]["alt_laps"][-1]["zone"]), (2, "1"))
            self.assertEqual(sum(lap["seconds"] for lap in loads[0]["alt_laps"] if lap["zone"] == "2"), 2399)
        part["alternative_laps"][1]["seconds"] = 2
        with self.assertRaises(ValueError):
            checked_alternative_edit(part, [{"text": text, "laps": [], "role": "Work"}], None)

    def test_alternative_complete_intervals_ignore_stop_fragment_and_allow_exclusions(self):
        durations = [600, 46, 14] + [45, 15] * 49 + [1]
        part = {"training_fields": {"alt": "Elliptical"}, "alternative_label": "Elliptical",
                "alternative_laps": [{"seconds": seconds, "end_hr": 123} for seconds in durations]}
        text = '50*(45"z2-15"z1)'
        edits = [{"text": "10'", "laps": [1], "role": "Warm-up"},
                 {"text": text, "laps": [], "role": "Work"}]
        for result in (checked_alternative_edit(part, edits, None),
                       checked_planned_alternative(part, [text])):
            fields, loads = result
            self.assertIn(text, fields["alt"])
            self.assertEqual([load["seconds"] for load in loads], [600, 3000])
            self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"]], list(range(2, 102)))

        part["alternative_laps"][1]["seconds"] = 80
        part["alternative_laps"].insert(4, {"seconds": 20})
        _, loads = checked_alternative_edit(part, edits, None, excluded=[5, 103])
        self.assertEqual(loads[1]["seconds"], 3034)
        self.assertEqual(loads[1]["alt_laps"][0]["end_hr"], 123)
        self.assertEqual(loads[1]["alt_laps"][3]["lap"], 6)
        with self.assertRaisesRegex(ValueError, "also excluded"):
            checked_alternative_edit(part, edits, None, excluded=[1])

    def test_combined_alternative_completes_main_from_first_lap(self):
        durations = [600, 59, 31] + [60, 30] * 38 + [60, 2]
        part = {"training_fields": {"alt": "Indoor Cycling"}, "alternative_label": "Indoor Cycling",
                "alternative_laps": [{"seconds": seconds} for seconds in durations]}
        edits = [{"text": "10'", "laps": [1], "role": "Warm-up"},
                 {"text": """40*(1'z2-30"z1)""", "laps": [2], "role": "Work"}]
        _, loads = checked_alternative_edit(part, edits, None)
        self.assertEqual([load["seconds"] for load in loads], [600, 3572])
        self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"]], list(range(2, 82)))
        self.assertEqual(loads[1]["alt_laps"][-1]["seconds"], 2)
        edits[1]["laps"] = [3]
        with self.assertRaises(ValueError):
            checked_alternative_edit(part, edits, None)

    def test_alternative_shared_cooldown_with_longer_mid_set_recoveries(self):
        durations = [600] + [180, 75] * 15
        durations[6], durations[16], durations[30] = 167, 172, 149
        part = {"training_fields": {"alt": "Elliptical"}, "alternative_label": "Elliptical",
                "alternative_laps": [{"seconds": seconds} for seconds in durations]}
        edits = [{"text": "10'", "laps": [1], "role": "Warm-up"},
                 {"text": """15*(3'z2-75"z1)""", "laps": [2], "role": "Work"},
                 {"text": "1.5'", "laps": [31], "role": "Cooldown"}]
        _, loads = checked_alternative_edit(part, edits, None)
        self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))
        self.assertEqual(loads[1]["alt_laps"][5]["seconds"], 167)
        self.assertEqual(loads[1]["alt_laps"][15]["seconds"], 172)
        self.assertEqual(loads[1]["alt_laps"][-1]["seconds"], 75)
        self.assertEqual(loads[2]["seconds"], 74)
        self.assertEqual(loads[2]["alt_laps"][0]["lap"], 31)
        edits[-1]["laps"] = [30]
        with self.assertRaises(ValueError):
            checked_alternative_edit(part, edits, None)

    def test_alternative_set_pauses_and_unprompted_sequence(self):
        from core.garmin_f import inferred_alternative_sequence

        athlete = SimpleNamespace(alternative_hr_correction=0, zone_hr_bpm={"1": "145", "2": "165"})
        for set_pause in (45, 180):
            durations = [900] + [180, 45] * 4 + [180, set_pause] + [180, 45] * 4 + [180, 435]
            durations[3] = 191
            part = {"training_fields": {"alt": "Elliptical"}, "alternative_label": "Elliptical",
                    "alternative_laps": [{"seconds": seconds, "end_hr": 155} for seconds in durations]}
            text = "2*(5*3' Z2 p45) sp3" if set_pause == 180 else "10*3' Z2 p45"
            fields, loads = checked_planned_alternative(part, [text])
            self.assertEqual([lap["lap"] for lap in loads[1]["alt_laps"] if lap["role"] == "Recovery"], list(range(3, 21, 2)))
            edits = [{"text": load["alt_text"], "laps": [lap["lap"] for lap in load["alt_laps"]],
                      "role": load["alt_laps"][0]["role"]} for load in loads]
            self.assertEqual(checked_alternative_edit(part, edits, athlete)[1], loads)
            fields, loads = inferred_alternative_sequence(part, athlete)
            self.assertIn("2*(5*3' Z2 p45s) sp180s" if set_pause == 180 else "10*3' Z2 p45s", fields["alt"])
            self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))

    def test_alternative_compacts_actual_21_lap_recording(self):
        from core.garmin_f import compact_checked_alternative, inferred_alternative_sequence
        from copy import deepcopy

        durations = [900, 180, 45, 191, 45, 180, 46, 181, 45, 180, 45, 180, 46,
                     180, 45, 181, 46, 180, 45, 181, 480]
        heart_rates = [112, 155, 140, 158, 136, 162, 137, 161, 137, 163, 146, 164,
                       144, 167, 152, 167, 152, 168, 156, 168, 114]
        part = {"training_fields": {"alt": "Elliptical"}, "alternative_label": "Elliptical",
                "alternative_laps": [{"seconds": seconds, "end_hr": hr} for seconds, hr in zip(durations, heart_rates)]}
        athlete = SimpleNamespace(alternative_hr_correction=0, zone_hr_bpm={"1": "145", "2": "163", "3": "180"})
        fields, loads = inferred_alternative_sequence(part, athlete)
        self.assertIn("10*3'", fields["alt"])
        self.assertEqual(len([lap for lap in loads[1]["alt_laps"] if lap["role"] == "Work"]), 10)
        self.assertEqual(loads[1]["alt_laps"][2]["seconds"], 191)
        # AI can split the final cooldown into a recovery and a cooldown.
        loads[1]["alt_laps"].append({**loads[2]["alt_laps"][0], "seconds": 45, "role": "Recovery", "zone": "1"})
        loads[1]["seconds"] += 45
        loads[2]["alt_laps"][0]["seconds"] -= 45
        loads[2]["seconds"] -= 45
        loads[1]["alt_text"] = "Elliptical 1*(3' Z2 - 45s Z1...)"
        original = deepcopy(loads)
        fields = compact_checked_alternative(part, loads)
        self.assertIn("10*3'", fields["alt"])
        self.assertEqual([load["alt_laps"] for load in loads], [load["alt_laps"] for load in original])
        self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))

    def test_planned_elliptical_uses_measured_edges_and_planned_zones(self):
        durations = [600] + [45, 15] * 39 + [45, 629]
        part = {"training_fields": {"alt": "Elliptical"}, "alternative_label": "Elliptical",
                "alternative_laps": [{"seconds": seconds} for seconds in durations]}
        fields, loads = checked_planned_alternative(
            part, ["XT 5' Z1", 'XT 40*(45"z3-15" z1)', "XT 5' Z1"]
        )
        self.assertIn('40*(45"z3-15" z1)', fields["alt"])
        self.assertEqual([load["seconds"] for load in loads], [600, 2400, 614])
        self.assertEqual([lap["zone"] for lap in loads[1]["alt_laps"]], ["3", "1"] * 40)
        self.assertEqual(loads[1]["alt_laps"][-1]["lap"], 81)
        self.assertEqual(loads[2]["alt_laps"][0]["lap"], 81)

    def test_pending_clock_uses_the_session_summary_row(self):
        cell = {"pending_watch": True, "day": datetime(2026, 11, 14).date(),
                "slot_index": 1, "session_km": "8.0", "slot": SimpleNamespace(source="planned")}
        html = render_to_string("core/partials/ayc_slot_segments.html",
                                {"cell": cell, "show_session_km": True})
        self.assertRegex(html, r'(?s)class="session-summary-label"[^>]*>\s*<button.*?data-pending-watch.*?</button>\s*<div class="session-km-label">T 8\.0')
        html = render_to_string("core/partials/ayc_pending_watch.html",
                                {"cell": cell, "standalone": True})
        self.assertRegex(html, r'(?s)class="session-summary-label"[^>]*>\s*<button.*?data-pending-watch')

    def test_alternative_five_fields_compile_into_one_alternative_with_measured_laps(self):
        edits = [
            {"text": "10'", "laps": [1], "role": "Warm-up"},
            {"text": "39×(45s Z3 - 15s Z3) - 45s Z3", "laps": list(range(2, 81)), "role": "Work"},
            {"text": "10'29", "laps": [81], "role": "Cooldown"},
        ]
        durations = [600] + [45, 15] * 39 + [45, 629]
        part = {
            "training_fields": {"alt": "Elliptical"},
            "alternative_label": "Elliptical",
            "alternative_laps": [{"seconds": seconds} for seconds in durations],
        }
        fields, loads = checked_alternative_edit(part, edits, SimpleNamespace(alternative_hr_correction=0))
        self.assertEqual(list(fields), ["alt"])
        self.assertEqual(len(fields["alt"].split(" // ")), 3)
        self.assertEqual([lap["seconds"] for load in loads for lap in load["alt_laps"]], durations)
        edits[1].update(text='40*(45"z3-15" z1)', laps=[])
        fields, loads = checked_alternative_edit(part, edits, SimpleNamespace(alternative_hr_correction=0))
        self.assertIn('40*(45"z3-15" z1)', fields["alt"])
        self.assertEqual([lap["zone"] for lap in loads[1]["alt_laps"]], ["3", "1"] * 40)
        self.assertEqual(sum(lap["seconds"] for lap in loads[2]["alt_laps"]), 614)
        self.assertEqual(sum(load["seconds"] for load in loads), sum(durations))
        self.assertTrue(all(lap["zone_source"] == "user" for load in loads for lap in load["alt_laps"]))
        edits[1]["laps"] = list(range(2, 82))
        self.assertEqual(checked_alternative_edit(part, edits, None), (fields, loads))

    def test_matches_sprints_and_mixed_reps_before_fast_200s(self):
        distances = [24, 78, 31, 81, 31, 845, 314, 560, 913, 310, 560, 916, 306,
                     561, 916, 306, 565, 900, 299, 562, 108, 205, 114, 202, 249,
                     198, 247, 199, 243, 202, 238, 205, 245, 203, 240, 201, 238, 199, 22]
        fast_laps = set(range(24, 39, 2))
        template = dict(wu="", main1="3*30m z6", main2="5*(300m z5-560m z2)",
                        main3="8*200m z4", cd="")
        expected = {key: targets(value) if value else [] for key, value in template.items()}
        facts = [dict(lap=i, distance_m=distance, duration_s=40, requires_segment=i in fast_laps)
                 for i, distance in enumerate(distances, 1)]
        mapping = find_laps(facts, expected, {}, set())
        self.assertEqual(mapping, dict(main1=[[1], [3], [5]],
                                       main2=[[i] for i in (7, 8, 10, 11, 13, 14, 16, 17, 19, 20)],
                                       main3=[[i] for i in sorted(fast_laps)]))
        part = {"watch_loads": [
            dict(meters=m, seconds=40, pace_zone="Z4" if i in fast_laps else "Z1")
            for i, m in enumerate(distances, 1)
        ]}
        checked_mapping(part, template, mapping, [])

    def test_group_matching_leaves_ambiguous_or_interrupted_groups_open(self):
        expected = dict(wu=[], main1=targets("2000m z2"), main2=[], main3=[], cd=[])
        facts = [dict(lap=i, distance_m=1000, duration_s=240) for i in range(1, 4)]
        self.assertEqual(find_laps(facts, expected, {}, set()), {})
        self.assertEqual(find_laps(facts, expected, {}, {2}), {})
        self.assertEqual(find_laps(facts, expected, {}, {3}), {"main1": [[1, 2]]})

    def test_selects_speed_or_hr_for_measured_zones(self):
        template, part, mapping, recovery = example()
        template["main1"] = "2*1000m z2>z3"
        part["watch_loads"][1].update(pace_zone="Z2", hr_zone="Z3")
        part["watch_loads"][3].update(pace_zone="Z2", hr_zone=None)
        part["watch_loads"][2].update(pace_zone="Z1", hr_zone="Z2")
        part["watch_loads"][5].update(pace_zone="Z2", hr_zone="Z4")
        _, speed = checked_mapping(part, template, mapping, recovery)
        _, hr = checked_mapping(part, template, mapping, recovery, zone_basis="hr")
        self.assertEqual([lap["zone"] for lap in speed], ["1", "2", "0", "2", "0", "3", "1"])
        self.assertEqual([lap["zone"] for lap in hr], ["1", "3", "0", "2", "0", "3", "1"])

    def test_finds_ten_measured_main_laps_among_recoveries(self):
        distances = [2319.32] + [value for rep in range(10) for value in (581 + rep, 100)] + [1517.54]
        facts = [dict(lap=i, distance_m=distance, duration_s=120) for i, distance in enumerate(distances, 1)]
        expected = dict(wu=targets("2300m z1"), main1=targets("10*600m z3"), main2=[],
                        main3=[], cd=targets("1500m z1"))
        mapping = find_laps(facts, expected, {}, {3, 5})
        self.assertEqual(mapping["wu"], [[1]])
        self.assertEqual(mapping["main1"], [[lap] for lap in range(2, 22, 2)])
        self.assertEqual(mapping["cd"], [[22]])

    def test_distance_tolerance_includes_both_boundaries(self):
        for target, margin in ((600, 20), (2300, 46)):
            for direction in (-1, 1):
                with self.subTest(target=target, direction=direction):
                    self.assertTrue(matches_target(target + direction * margin, 0, target, 0))
                    self.assertFalse(matches_target(target + direction * (margin + .01), 0, target, 0))

    def test_exact_template_and_measurements_preserved(self):
        template,part,mapping,recovery = example()
        original = deepcopy(part)
        fields,loads = checked_mapping(part,template,mapping,recovery)
        self.assertEqual(fields,dict(wu=template["wu"],main="2*1000m z2 // 500m z3",cd=template["cd"]))
        self.assertEqual([(l["meters"],l["seconds"]) for l in loads],[(l["meters"],l["seconds"]) for l in original["watch_loads"]])
        self.assertEqual([l["zone"] for l in loads],["1","2","0","2","0","3","1"])
        self.assertEqual(part,original)
        self.assertEqual(align_watch_loads(loads,"99999m z1",""),loads)
        self.assertEqual([l["f_field"] for l in loads],["wu","main1","recovery","main1","recovery","main2","cd"])
        seg = SimpleNamespace(type="CORE",text=template["main1"])
        self.assertEqual([l["seconds"] for l in structured_segment_loads(seg,loads)],[240,230])

    def test_rejects_overlap_missing_invented_and_wrong_target(self):
        template,part,mapping,recovery = example()
        for key,value in (("wu",[[99]]),("wu",[[2]]),("main1",[[2]]),("main2",[[3]]),("main1",[[4],[2]])):
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                checked_mapping(part,template,dict(mapping,**{key:value}),recovery)
        _, loads = checked_mapping(part,template,mapping,[])
        self.assertEqual([i for i, lap in enumerate(loads, 1) if lap.get("f_field") == "recovery"], [3, 5])
        for key in ("pace_zone", "hr_zone"):
            with self.subTest(key=key):
                rejected = deepcopy(part)
                rejected["watch_loads"][2][key] = "Z3"
                with self.assertRaisesRegex(ValueError, "Lap 3 cannot count as recovery"):
                    checked_mapping(rejected,template,mapping,recovery)

    def test_mixed_repeated_autolaps_do_not_need_set_pause(self):
        template = dict.fromkeys(("wu","main1","main2","main3","cd"),"")
        template["main1"]="2*(3000m z2-2000m z2-1000m z3)"
        part = {"watch_loads":[dict(meters=1000,seconds=210,zone="1") for _ in range(12)]}
        fields,loads = checked_mapping(part,template,{"main1":[[1,2,3],[4,5],[6],[7,8,9],[10,11],[12]]},[])
        self.assertEqual(fields["main"],template["main1"])
        self.assertEqual([l["zone"] for l in loads],["2"]*5+["3"]+["2"]*5+["3"])
        self.assertEqual(targets("6*6' z3 p1")[0],(0,360,"3"))

    def test_zone_range_retains_measured_zones_and_bad_measurements_rejected(self):
        template=dict.fromkeys(("wu","main1","main2","main3","cd"), "")
        template["main1"]="2000m z1>z2"
        part={"watch_loads":[dict(meters=1000,seconds=300,zone="1"),dict(meters=1000,seconds=260,zone="2")]}
        fields,loads=checked_mapping(part,template,{"main1":[[1,2]]},[])
        self.assertEqual([l["zone"] for l in loads],["1","2"])
        self.assertEqual(fields["main"],template["main1"])
        part["watch_loads"][0]["meters"]=float("nan")
        with self.assertRaises(ValueError):
            checked_mapping(part,template,{"main1":[[1,2]]},[])

    def test_invalid_template(self):
        for value in (dict.fromkeys(("wu","main1","main2","main3","cd"),""), {"main1":"1000m z2"}, dict(example()[0],main1="1000m z2 // 500m z3")):
            with self.assertRaises(ValueError):
                template_fields(value)

    def test_combined_mixed_set_accepts_zone_range_after_parentheses(self):
        self.assertEqual(targets("(1500m-1300m-800m) z2"), [(1500, 0, "2"), (1300, 0, "2"), (800, 0, "2")])
        self.assertEqual(targets("(1200m-1100m-800m) z2"), [(1200, 0, "2"), (1100, 0, "2"), (800, 0, "2")])
        reps = targets("2×(3000 m - 2000 m - 1000 m) Z2>Z3")
        self.assertEqual(reps, [(3000, 0, None), (2000, 0, None), (1000, 0, None)] * 2)


class GarminFEndpointTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="f-coach",is_staff=True)
        self.athlete = Athlete.objects.create(owner=self.coach,name="F Runner",birth_year=2000,gender="X",
            garmin_connection_enabled=True,
            garmin_ai_consent_at=datetime.now(timezone.utc),garmin_ai_consent_version=CONSENT_VERSION)
        self.template,self.part,self.mapping,self.recovery=example()
        GarminActivitySummary.objects.create(athlete=self.athlete,activity_id="f-example",
            activity_start=datetime(2026,11,14,10,tzinfo=timezone.utc),activity_date="2026-11-14",
            distance_m=4700,duration_s=1285,analysis_data={"laps":[dict(distance=l["meters"],elapsed_time=l["seconds"]) for l in self.part["watch_loads"]]})
        self.client.force_login(self.coach)
        self.url = reverse("garmin_type_f_ayc")+"?"+urlencode(dict(athlete=self.athlete.pk,date="2026-11-14"))

    def assign(self,action="manual"):
        session=self.client.get(self.url).json()["results"][0]
        return self.client.post(self.url,dict(action=action,start=session["start"],part="0",
            template=json.dumps(self.template),mapping=json.dumps(self.mapping),recovery=json.dumps(self.recovery)))

    def test_mobile_plan_preview_timed_run_with_unrecorded_sprints(self):
        self.athlete.garmin_ai_consent_at = None
        self.athlete.zone_speed_mps = {"0": 3, "1": 3.85, "2": 4.4, "3": 5, "4": 5.4, "5": 6, "6": 7}
        self.athlete.save()
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (iPhone) Mobile"
        GarminActivitySummary.objects.filter(athlete=self.athlete).update(
            distance_m=14102.41, duration_s=3759,
            analysis_data={"laps": [dict(distance=14102.41, elapsed_time=3759)]})
        self.template = dict(wu="60min z1", sprint="10x100m", main1="", main2="", main3="", cd="")
        self.assertFalse(self.client.get(self.url).json()["results"][0]["f_ai_allowed"])
        with patch("core.views.garmin_f.ask_model") as model:
            result = self.assign("match_plan").json()
            model.assert_not_called()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["fields"]["main"], "14102m Z1")
        self.assertIn("sprints were not found", result["message"])

    def test_anchored_mixed_short_intervals_complete_both_main_blocks(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(3179.86, 949), (.19, 9), (45.99, 9), (104.9, 133), (31.98, 8),
                (94.37, 147), (31.24, 8), (96.92, 170), (35.11, 8), (98.87, 257),
                (186.61, 36), (224.32, 127), (148.9, 25), (172.34, 120),
                (186.11, 34), (224.19, 118), (102.09, 19), (144.21, 311),
                (179.33, 32), (221.22, 117), (130.2, 25), (161.11, 121),
                (190.79, 34), (210.25, 123), (83.97, 16), (123.32, 333),
                (130.68, 24), (170.03, 134), (88.87, 16), (131.81, 117),
                (136.22, 26), (168.81, 144), (78.41, 16), (167.28, 208), (1840.32, 660)]
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = sum(s for _, s in laps)
        activity.save()
        self.template = dict(wu="3180m", sprint="4*40m zz6", main1="2*(200m-150m-200m-100m) z4>z5",
                             main2="1*(150m-100m-150m-100m) z4>z5", main3="", cd="2000m")
        self.mapping = dict(wu=[[1]], sprint=[[3], [5], [7], [9]], main1=[[11]], cd=[[34, 35]])
        self.recovery = []
        with patch("core.views.garmin_f.ask_model") as model:
            for action in ("manual", "match"):
                data = self.assign(action).json()
                self.assertTrue(data["ok"], data)
                self.assertEqual(data["mapping"]["main1"], [[i] for i in range(11, 26, 2)])
                self.assertEqual(data["mapping"]["main2"], [[i] for i in range(27, 34, 2)])
                self.assertEqual(data["recovery"], list(range(2, 34, 2)))
                self.assertEqual(data["watch_loads"][32]["meters"], 78.41)
            # The first populated Main can be Main 2; preserve the explicit WU/CD groups.
            self.template.update(main3=self.template["main2"], main2=self.template["main1"], main1="", sprint="4*40m z6")
            self.mapping = dict(wu=[[1, 2]], sprint=[[3], [5], [7], [9]], main2=[[11]], cd=[[34, 35]])
            for action in ("manual", "match"):
                data = self.assign(action).json()
                self.assertTrue(data["ok"], data)
                self.assertEqual(data["mapping"]["main1"], [])
                self.assertEqual(data["mapping"]["main2"], [[i] for i in range(11, 26, 2)])
                self.assertEqual(data["mapping"]["main3"], [[i] for i in range(27, 34, 2)])
                self.assertEqual(data["recovery"], list(range(4, 34, 2)))
            with patch("core.views.garmin_f.alternating_distance_mapping", return_value=None):
                data = self.assign("manual").json()
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["mapping"]["main2"], [[i] for i in range(11, 26, 2)])
            self.assertEqual(data["mapping"]["main3"], [[i] for i in range(27, 34, 2)])
            model.assert_not_called()

    def test_mixed_sprint_and_descending_intervals_match_locally_including_recovery(self):
        laps = [(587.48, 343), (3556.50, 1070), (227.31, 304), (84.74, 20),
                (146.87, 134), (83.83, 18), (142.70, 131), (84.58, 19), (139.24, 118),
                (73.61, 19), (38.58, 381), (1511, 352), (305.72, 149), (1305.70, 337),
                (330.75, 160), (767.98, 189), (25.32, 186), (1294.37, 315),
                (69.77, 128), (1078.41, 262), (322.50, 217), (775.28, 177),
                (81.95, 243), (1741.29, 576)]
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = sum(s for _, s in laps)
        activity.save(update_fields=["analysis_data", "distance_m", "duration_s"])
        template = dict(wu="4100m", sprint="4*80m", main1="(1500m-1300m-800m) z2",
                        main2="(1300m-1100m-800m) z2", main3="", cd="1700m")
        session = self.client.get(self.url).json()["results"][0]
        for action in ("match", "match_plan"):
            with self.subTest(action=action), patch("core.views.garmin_f.ask_model") as model:
                result = self.client.post(self.url, dict(action=action, start=session["start"], part="0",
                    template=json.dumps(template), mapping="{}", recovery="[]")).json()
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["mapping"]["wu"], [[1, 2]])
                self.assertEqual(result["mapping"]["sprint"], [[4], [6], [8], [10]])
                self.assertEqual(result["mapping"]["main1"], [[12], [14], [16]])
                self.assertEqual(result["mapping"]["main2"], [[18], [20], [22]])
                self.assertEqual(result["mapping"]["cd"], [[24]])
                self.assertEqual(result["recovery"], list(range(3, 24, 2)))
                model.assert_not_called()

    def test_explicit_recovery_overrides_work_assignment_and_finds_other_recovery(self):
        session = self.client.get(self.url).json()["results"][0]
        mapping = {**self.mapping, "main1": [[2], [3]]}
        for action in ("manual", "match"):
            with self.subTest(action=action), patch(
                "core.views.garmin_f.lap_zone_paces",
                side_effect=lambda meters, *_: ("Z3" if meters == 100 else "Z1", ""),
            ), patch("core.views.garmin_f.hr_zone", return_value=3), patch("core.views.garmin_f.ask_model") as model:
                result = self.client.post(self.url, dict(action=action, start=session["start"], part="0",
                    template=json.dumps(self.template), mapping=json.dumps(mapping), recovery="[3]")).json()
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["mapping"]["main1"], [[2], [4]])
                self.assertEqual(result["recovery"], [3, 5])
                self.assertEqual(result["watch_loads"][2]["work_rep"], False)
                self.assertEqual(result["watch_loads"][2]["seconds"], 60)
                model.assert_not_called()

    def test_ignore_distance_deviation_accepts_assigned_rep_and_recovers_remaining_laps(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(1004.97, 193.14), (1134.04, 253.98), (45.27, 97.10), (1000, 192)]
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = sum(s for _, s in laps)
        activity.save(update_fields=["analysis_data", "distance_m", "duration_s"])
        session = self.client.get(self.url).json()["results"][0]
        payload = dict(action="manual", start=session["start"], part="0",
                       template=json.dumps({"wu": "", "main1": "3*1000m Z3 p60", "main2": "", "main3": "", "cd": ""}),
                       mapping=json.dumps({"main1": [[1], [2], [4]]}), recovery="[]")
        self.assertFalse(self.client.post(self.url, payload).json()["ok"])
        result = self.client.post(self.url, {**payload, "ignore_distance_deviation": "1"}).json()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["recovery"], [3])
        self.assertEqual(result["watch_loads"][1]["ai_nominal_m"], 1000)
        self.assertAlmostEqual(result["watch_loads"][1]["meters"], 1134.04)
        self.assertAlmostEqual(result["watch_loads"][1]["seconds"], 253.98)
        self.assertTrue(result["validation"])

    def test_match_uses_preview_margin_and_finds_recovery_for_edited_nominal_distances(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(1506.02, 377.47), (75.3, 13.69), (108.79, 32.57), (74.58, 13.02),
                (270.25, 248.98), (1257.01, 239.13), (291.49, 120.12), (1256.79, 238.73),
                (308.84, 296.30), (1041.38, 190.09), (113.89, 89.52), (1042.54, 191.04),
                (177.26, 121.51), (833.21, 138.54), (327.16, 293.45), (3405.33, 1082.31)]
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = round(sum(s for _, s in laps))
        activity.save(update_fields=["analysis_data", "distance_m", "duration_s"])
        self.template = dict(wu="1506m", main1="2×75 m Z4>Z5 p33", main2="2×1200 m Z2 p120",
                             main3="2×1000 m Z2 p90", main4="800 m Z3", cd="3405m")
        self.mapping = dict(wu=[[1]], main1=[[2], [4]], cd=[[16]])
        self.recovery = []
        pace_zones = dict(zip((round(m, 2) for m, _ in laps), (1, 4, 1, 5, 1, 3, 1, 3, 1, 4, 1, 4, 1, 5, 1, 1)))
        with patch("core.views.garmin_f.ask_model") as model, patch(
            "core.views.garmin_f.lap_zone_paces",
            side_effect=lambda meters, *_: (f"Z{pace_zones[round(meters, 2)]}", ""),
        ):
            data = self.assign("match").json()
        model.assert_not_called()
        self.assertTrue(data["ok"], data)
        self.assertIn("validation", data)
        self.assertEqual(data["mapping"]["main2"], [[6], [8]])
        self.assertEqual(data["mapping"]["main3"], [[10], [12]])
        self.assertEqual(data["mapping"]["main4"], [[14]])
        self.assertEqual(data["recovery"], [3, 5, 7, 9, 11, 13, 15])
        self.assertIn("2×1200 m Z2 p120", data["fields"]["main"])
        self.assertAlmostEqual(data["watch_loads"][5]["meters"], 1257.01)

    def test_reviewed_1500m_intervals_with_two_deviations_can_be_used(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(2981.57, 813), (1495.49, 338), (41.15, 59), (1497.3, 328), (39.62, 60),
                (1583.68, 332), (55.04, 60), (1580.55, 327), (30.24, 49), (1023.39, 282)]
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = sum(s for _, s in laps)
        activity.save(update_fields=["analysis_data", "distance_m", "duration_s"])
        self.template = dict(wu="2982m", main1="4×1500 m Z1>Z2 p60", main2="", main3="", cd="1023m")
        self.mapping = dict(wu=[[1]], main1=[[2], [4], [6], [8]], cd=[[10]])
        self.recovery = []
        data = self.assign().json()
        self.assertTrue(data["ok"], data)
        self.assertIn("validation", data)
        self.assertEqual(data["fields"]["main"], self.template["main1"])
        self.assertAlmostEqual(data["watch_loads"][5]["meters"], 1583.68)
        self.assertEqual(data["watch_loads"][5]["ai_nominal_m"], 1500)
        activity.analysis_data["laps"][1]["distance"] = 1590
        activity.save(update_fields=["analysis_data"])
        self.assertFalse(self.assign().json()["ok"])

    def test_work_only_intervals_complete_partial_assignments_without_inventing_recovery(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(303, 74)] * 8 + [(6.39, 17)] + [(306, 75)] * 12
        laps += [(171.51, 28), (171.05, 27), (3.34, 1)]
        activity.analysis_data["laps"] = [
            {"distance": meters, "elapsed_time": seconds} for meters, seconds in laps
        ]
        activity.save(update_fields=["analysis_data"])
        session = self.client.get(self.url).json()["results"][0]
        template = dict(wu="", main1="20*300m Z2", main2="2*150m T8", main3="", cd="")
        for action in ("manual", "match", "match_plan"):
            with self.subTest(action=action), patch("core.views.garmin_f.ask_model") as ask:
                data = self.client.post(self.url, dict(
                    action=action, start=session["start"], part="0", template=json.dumps(template),
                    mapping=json.dumps({"main1": [[1], [2]]}), excluded="[9]",
                )).json()
                self.assertTrue(data["ok"], data)
                self.assertEqual(data["mapping"]["main1"], [[i] for i in range(1, 22) if i != 9])
                self.assertEqual(data["mapping"]["main2"], [[22], [23]])
                self.assertEqual(data["excluded"], [9, 24])
                self.assertEqual(data["recovery"], [])
                self.assertEqual(data["watch_loads"][-2]["meters"], 171.51)
                ask.assert_not_called()

    def test_polar_recorded_laps_support_local_model_f_without_ai(self):
        from core.models import PolarConnection

        GarminActivitySummary.objects.filter(athlete=self.athlete).delete()
        self.athlete.polar_enabled = True
        self.athlete.save(update_fields=["polar_enabled"])
        user = get_user_model().objects.create_user(username="f-polar-runner", first_name="F", last_name="Runner")
        PolarConnection.objects.create(user=user, member_id="f-polar", v4_access_token="test-token")
        start = "2026-11-14T10:00:00+01:00"
        polar = [{"startTime": start, "sport": {"id": 1}, "exercises": [{
            "laps": {"autoLaps": [{"distanceMeters": 1000, "durationMillis": 240000}]},
        }]}]
        self.client.force_login(user)
        with patch("core.views.coach._polar_v4_sessions_for_day", return_value=(polar, "")), patch(
            "core.views.garmin_f.ask_model",
        ) as model:
            session = self.client.get(self.url).json()["results"][0]
            self.assertTrue(session["f_is_polar"])
            self.assertFalse(session["f_ai_allowed"])
            self.assertEqual(session["parts"][0]["watch_loads"][0]["meters"], 1000)
            template = json.dumps(dict(wu="", main1="1000m Z2", main2="", main3="", cd=""))
            payload = {"start": start, "template": template}
            response = self.client.post(self.url, {**payload, "action": "match_plan"}).json()
            self.assertTrue(response["ok"], response)
            self.assertEqual(response["mapping"]["main1"], [[1]])
            self.assertEqual(self.client.post(self.url, {**payload, "action": "match"}).status_code, 403)
            model.assert_not_called()
            polar[0].update(distanceMeters=14289.5, durationMillis=4020283, startTime="2026-11-14T08:03:54")
            polar[0]["exercises"] = [{}]
            session = self.client.get(self.url).json()["results"][0]
            part = session["parts"][0]
            self.assertTrue(part["f_polar_totals_only"])
            self.assertEqual(len(part["watch_loads"]), 1)
            self.assertEqual(part["watch_loads"][0]["meters"], 14289.5)
            self.assertAlmostEqual(part["watch_loads"][0]["seconds"], 4020.283)
            with patch("core.views.garmin_f.lap_zone_paces", return_value=("Z1", "")):
                proposal = self.client.post(self.url, {"start": session["start"], "action": "polar_totals"}).json()
            self.assertTrue(proposal["ok"], proposal)
            self.assertEqual(proposal["template"]["main1"], "14290m Z1")
            self.assertEqual(proposal["mapping"], {"main1": [[1]]})
            self.assertIn("validation", proposal)
            response = self.client.post(self.url, {
                "start": session["start"], "action": "manual", "mapping": '{"main1": [[1]]}',
                "template": json.dumps(dict(wu="", main1="14300m Z1", main2="", main3="", cd="")),
            }).json()
            self.assertTrue(response["ok"], response)

    def test_polar_indoor_alternative_uses_durations_without_distance(self):
        from core.models import PolarConnection

        GarminActivitySummary.objects.filter(athlete=self.athlete).delete()
        self.athlete.polar_enabled = True
        self.athlete.save(update_fields=["polar_enabled"])
        user = get_user_model().objects.create_user(username="f-polar-alt", first_name="F", last_name="Runner")
        PolarConnection.objects.create(user=user, member_id="f-polar-alt", v4_access_token="test-token")
        start = "2026-11-14T16:00:00"
        polar = [{"startTime": start, "sport": {"name": "Indoor Cycling"}, "exercises": [{
            "laps": {"manualLaps": [{"durationMillis": 60000}, {"durationMillis": 15000}]},
        }]}]
        self.client.force_login(user)
        with patch("core.views.coach._polar_v4_sessions_for_day", return_value=(polar, "")):
            session = self.client.get(self.url).json()["results"][0]
            self.assertFalse(session["f_ai_allowed"])
            part = session["parts"][0]
            self.assertTrue(part["f_is_alternative"])
            self.assertEqual([lap["seconds"] for lap in part["alternative_laps"]], [60, 15])
            data = self.client.post(self.url, {
                "start": start, "action": "check_alternative",
                "blocks": json.dumps([{"text": "1' Z2 - 15s Z1", "laps": [], "role": "Work"}]),
            }).json()
            self.assertTrue(data["ok"], data)
            self.assertEqual(data["watch_loads"][0]["seconds"], 75)
            for millis, minutes in [(3387000, 56), (2700030, 45), (3330000, 56)]:
                with self.subTest(millis=millis):
                    polar[0]["exercises"] = [{"durationMillis": millis}]
                    session = self.client.get(self.url).json()["results"][0]
                    self.assertTrue(session["parts"][0]["f_polar_totals_only"])
                    data = self.client.post(self.url, {"start": start, "action": "polar_totals"}).json()
                    self.assertTrue(data["ok"], data)
                    self.assertEqual(data["fields"]["alt"], f"Indoor Cycling {minutes}' Z1")
                    self.assertEqual(data["watch_loads"][0]["seconds"], millis / 1000)

    def test_manual_save_with_sprint_and_four_mains(self):
        distances = [4151, 78, 131, 74, 134, 68, 141, 72, 166, 69, 475,
                     1570, 132, 1570, 274, 1044, 187, 1040, 304, 824, 226, 828, 112, 828, 3259]
        times = [1698, 12, 61, 12, 61, 12, 63, 11, 74, 11, 309,
                 298, 121, 298, 185, 186, 120, 188, 181, 143, 120, 142, 120, 133, 1141]
        summary = GarminActivitySummary.objects.get(athlete=self.athlete)
        summary.analysis_data["laps"] = [
            {"distance": distance, "elapsed_time": seconds}
            for distance, seconds in zip(distances, times)
        ]
        summary.distance_m = sum(distances)
        summary.duration_s = sum(times)
        summary.save()
        self.template = dict(
            wu="4151m", sprint="5*80m", main1="2*1600m z3", main2="2*1000m z3",
            main3="2*800m z4", main4="800m z4", cd="3259m",
        )
        self.mapping = dict(wu=[[1]], sprint=[[2], [4], [6], [8], [10]],
                            main1=[[12], [14]], main2=[[16], [18]],
                            main3=[[20], [22]], main4=[[24]], cd=[[25]])
        self.recovery = [3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23]
        preview = self.assign("match_plan").json()
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["mapping"], self.mapping)
        data = self.assign().json()
        self.assertTrue(data["ok"], data)
        fields = data["fields"]
        self.assertEqual(fields["sprint"], "5*80m")
        save_url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        response = self.client.post(save_url, {
            "wu_text": fields["wu"], "core_text": fields["main"], "cd_text": fields["cd"],
            "sprint_text": fields["sprint"], "watch_origin": "watch_f",
            "watch_validation": data["validation"], "watch_loads": json.dumps(data["watch_loads"]),
        })
        self.assertEqual(response.status_code, 200, response.content[:300])
        slot = TrainingSlot.objects.get(athlete=self.athlete, slot_index=1)
        self.assertEqual(slot.segments.get(type="SPR").text, "5*80m")
        self.assertEqual(slot.segments.filter(type="CORE").count(), 4)
        self.assertEqual(len([lap for lap in slot.watch_loads if lap["segment"] == "SPR"]), 5)
        self.assertEqual(len(slot.watch_main_reps), 7)

    def test_add_sprint_recording_without_main_preserves_existing_main(self):
        def save(result, index, add=False):
            fields = result["fields"]
            url = reverse("slot_modal", args=[2026, 11, 14, index]) + "?" + urlencode(
                dict(athlete=self.athlete.pk, source="athlete_year"))
            payload = dict(wu_text=fields["wu"], core_text=fields["main"], cd_text=fields["cd"],
                           watch_origin="watch_f", watch_validation=result["validation"],
                           watch_loads=json.dumps(result["watch_loads"]))
            if fields.get("sprint"):
                payload["sprint_text"] = fields["sprint"]
            if add:
                payload["watch_fields"] = "running_add"
            return self.client.post(url, payload)

        main = self.assign().json()
        self.assertTrue(main["ok"], main)
        self.assertEqual(save(main, 1).status_code, 200)
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = [(4500, 1200), (40, 8), (100, 120), (40, 8), (1918, 600)]
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s) for m, s in laps]}
        activity.distance_m = sum(m for m, _ in laps)
        activity.duration_s = sum(s for _, s in laps)
        activity.save(update_fields=["analysis_data", "distance_m", "duration_s"])
        self.template = dict(wu="4500m", sprint="2*40m Z6", main1="", main2="", main3="", cd="1918m")
        self.mapping = dict(wu=[[1]], sprint=[[2], [4]], cd=[[5]])
        self.recovery = [3]
        sprint = self.assign().json()
        self.assertTrue(sprint["ok"], sprint)
        for index in (1, 2):
            response = save(sprint, index, add=True)
            self.assertEqual(response.status_code, 200, response.content[:200])
            slot = TrainingSlot.objects.get(athlete=self.athlete, date="2026-11-14", slot_index=index)
            self.assertEqual(slot.segments.get(type="SPR").text, "2*40m Z6")
            self.assertEqual(len([lap for lap in slot.watch_loads if lap.get("segment") == "SPR"]), 2)
            if index == 1:
                self.assertEqual(slot.core_text(), main["fields"]["main"])
            else:
                self.assertEqual(slot.segments.get(type="WU").text, "4500m")
                self.assertEqual(slot.segments.get(type="CD").text, "1918m")
                self.assertEqual(len(slot.watch_loads), 5)

    def test_removed_main_lap_is_not_in_signed_save(self):
        session = self.client.get(self.url).json()["results"][0]
        data = self.client.post(self.url, {
            "action": "manual", "start": session["start"],
            "template": json.dumps({**self.template, "main2": ""}),
            "mapping": json.dumps({**self.mapping, "main2": []}),
            "recovery": json.dumps(self.recovery), "excluded": "[6]",
        }).json()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["recovery"], self.recovery)
        self.assertEqual(len(data["watch_loads"]), 6)
        self.assertNotIn(500, [lap["meters"] for lap in data["watch_loads"]])
        save_url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        response = self.client.post(save_url, {
            "wu_text": data["fields"]["wu"], "core_text": data["fields"]["main"], "cd_text": data["fields"]["cd"],
            "watch_origin": "watch_f", "watch_validation": data["validation"],
            "watch_loads": json.dumps(data["watch_loads"]),
        })
        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=self.athlete, slot_index=1)
        self.assertEqual(len(slot.watch_loads), 6)
        self.assertEqual(sum(lap["meters"] for lap in slot.watch_loads), 4200)

    def test_auto_match_requires_opt_in_and_cannot_save_twice(self):
        from core.models import TrainingPlan
        summary = GarminActivitySummary.objects.get(athlete=self.athlete)
        summary.analysis_data["laps"][0]["distance"] = 1100
        summary.analysis_data["laps"][-1]["distance"] = 1400
        summary.distance_m += 500
        summary.save(update_fields=["analysis_data", "distance_m"])
        plan = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        planned = TrainingSlot.objects.create(plan=plan, athlete=self.athlete, date="2026-11-14", slot_index=1)
        planned.segments.create(type="WU", text=self.template["wu"])
        planned.segments.create(type="CORE", text="2*1000m z2 // 500m z3")
        planned.segments.create(type="CD", text=self.template["cd"])
        diary = reverse("athlete_year_calendar") + "?" + urlencode(
            dict(athlete=self.athlete.pk, start="2026-11-09"))
        self.assertContains(self.client.get(diary), 'data-pending-watch data-date="2026-11-14" data-slot="1"')
        payload = {"action": "auto_match", "slot": "1",
                   "template": json.dumps(dict(self.template, wu="6km z1", cd="4km z1"))}
        self.assertEqual(self.client.post(self.url, payload).status_code, 403)
        with patch("core.views.garmin_f.ask_model") as model:
            preview = self.client.post(self.url, {**payload, "action": "match_plan",
                "start": self.client.get(self.url).json()["results"][0]["start"]}).json()
        model.assert_not_called()
        self.assertTrue(preview["ok"], preview)
        self.assertEqual((preview["fields"]["wu"], preview["fields"]["cd"]), ("1100m", "1400m"))
        self.assertNotIn("f_auto_slot", preview["watch_loads"][0])
        planned.refresh_from_db()
        self.assertEqual(planned.source, "planned")
        self.athlete.garmin_model_f_auto_match = True
        self.athlete.save(update_fields=["garmin_model_f_auto_match"])
        self.assertFalse(self.client.post(self.url, {**payload, "slot": "2"}).json()["ok"])
        with patch("core.views.garmin_f.ask_model") as model:
            proposal = self.client.post(self.url, payload).json()
        model.assert_not_called()
        self.assertTrue(proposal["ok"], proposal)
        save_url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, plan=plan.pk, source="athlete_year"))
        data = {"wu_text": proposal["fields"]["wu"], "core_text": proposal["fields"]["main"],
                "cd_text": proposal["fields"]["cd"], "watch_origin": "watch_f",
                "watch_loads": json.dumps(proposal["watch_loads"]), "watch_validation": proposal["validation"]}
        self.assertEqual(self.client.post(save_url, data).status_code, 204)
        planned.refresh_from_db()
        self.assertEqual(planned.source, "watch_f")
        self.assertEqual(planned.watch_loads[0]["f_auto_slot"], 1)
        self.assertEqual(self.client.post(save_url, data).status_code, 409)
        page = self.client.get(diary)
        self.assertContains(page, 'watch-source-indicator watch-automatic')
        self.assertNotContains(page, 'data-pending-watch data-date="2026-11-14" data-slot="1"')
        GarminActivitySummary.objects.create(
            athlete=self.athlete, activity_id="second-am", activity_date="2026-11-14",
            activity_start=datetime(2026, 11, 14, 9, tzinfo=timezone.utc),
        )
        self.assertContains(self.client.get(diary), '<button hidden type="button" class="watch-source-indicator watch-pending"')
        starts = self.client.get(self.url + "&availability=1").json()["starts"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(datetime.fromisoformat(starts[0]), datetime(2026, 11, 14, 10, tzinfo=timezone.utc))
        self.assertEqual([session["start"] for session in self.client.get(self.url).json()["results"]], starts)

    def test_raw_laps_endpoint_returns_measured_laps_without_polar_or_ai(self):
        with patch("core.views.garmin_f.polar_recordings") as polar, patch("core.views.garmin_f.ask_model") as model:
            data = self.client.get(self.url + "&raw_laps=1").json()
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["results"][0]["parts"][0]["watch_loads"]), 7)
            self.assertEqual(data["results"][0]["garmin_attributions"], ["Garmin"])
            polar.assert_not_called()
            model.assert_not_called()

    def test_model_f_opens_by_default_without_asking_ai(self):
        with patch("core.views.garmin_f.ask_model") as model:
            data=self.client.get(self.url).json()
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["results"][0]["parts"][0]["watch_loads"]),7)
            self.assertEqual(data["results"][0]["parts"][0]["training_fields"],{})
            model.assert_not_called()

    def test_existing_coros_fit_cycling_uses_alternative_preview(self):
        self.athlete.coros_connection_enabled = True
        self.athlete.fit_ai_consent_at = datetime.now(timezone.utc)
        self.athlete.fit_ai_consent_version = CONSENT_VERSION
        self.athlete.save()
        GarminActivity.objects.create(
            athlete=self.athlete, original_filename="coros-bike.fit", file_hash="coros-bike",
            activity_start=datetime(2026, 11, 14, 9, tzinfo=timezone.utc),
            parsed_data={"session": {"field_5": 2, "sport": 0, "avg_heart_rate": 115},
                         "coros_mcp_label": "123", "total_distance_m": 42889.53, "total_elapsed_s": 6308.95,
                         "laps": [{"distance": 42889.53, "elapsed_time": 6308.95, "avg_heart_rate": 115}]},
        )
        for route in ("garmin_type_c_ayc", "garmin_type_d_ayc", "garmin_type_f_ayc"):
            result = self.client.get(reverse(route), {"athlete": self.athlete.pk, "date": "2026-11-14"}).json()
            bike = next(session for session in result["results"] if session["name"] == "coros-bike.fit")
            self.assertTrue(bike["is_fit_upload"])
            part = bike["parts"][0]
            self.assertEqual(part["alternative_label"], "Cycling")
            self.assertFalse(part.get("watch_loads"))
            self.assertEqual(part["alternative_laps"][0]["seconds"], 6308.95)
            self.assertEqual(part["alternative_laps"][0]["average_hr"], 115)
        self.assertTrue(part["f_auto_suggest"])
        self.assertTrue(part["f_is_alternative"])

    def test_combine_keeps_source_order_and_uses_normal_model_f_workflow(self):
        first = GarminActivitySummary.objects.get(athlete=self.athlete)
        first.analysis_data["laps"][0]["elapsed_time"] = 380
        first.save(update_fields=["analysis_data"])
        GarminActivitySummary.objects.create(athlete=self.athlete, activity_id="f-second",
            activity_start=datetime(2026, 11, 14, 11, tzinfo=timezone.utc), activity_date="2026-11-14",
            distance_m=500, duration_s=230, analysis_data={"laps":[{"distance":500, "elapsed_time":230}]})
        sessions = self.client.get(self.url).json()["results"]
        starts = [session["start"] for session in sessions]
        data = self.client.post(self.url, {"action":"combine", "sessions":json.dumps(starts[::-1])}).json()
        self.assertTrue(data["ok"], data)
        combined = data["results"][0]
        self.assertEqual(combined["f_combined_starts"], sorted(starts))
        self.assertEqual([lap["meters"] for lap in combined["parts"][0]["watch_loads"]],
                         [1000, 1000, 100, 1000, 100, 500, 1000, 500])
        request = {"start":combined["start"], "combine_token":data["combine_token"]}
        answer = {"reply":"Checked workout", "intent":"update", "zone_basis":"pace", "proposal":{
            "warmup_laps":[1], "recovery_laps":[3, 5], "cooldown_laps":[7, 8],
            "reps":[{"laps":[2], "target_meters":1000}, {"laps":[4], "target_meters":1000},
                    {"laps":[6], "target_meters":500}],
        }}
        with patch("core.views.garmin_e.ask_model", return_value=answer) as model:
            suggestion = self.client.post(self.url, {**request, "action":"suggest"}).json()
            self.assertEqual(len(model.call_args.args[0]), 8)
            self.assertTrue(model.call_args.kwargs["model_f"])
        self.assertTrue(suggestion["ok"], suggestion)
        self.assertEqual(suggestion["mapping"]["cd"], [[7, 8]])
        checked = self.client.post(self.url, {**request, "action":"manual",
            "template":json.dumps(suggestion["template"]), "mapping":json.dumps(suggestion["mapping"]),
            "recovery":json.dumps(suggestion["recovery"])}).json()
        self.assertTrue(checked["ok"], checked)
        self.assertEqual(len(checked["watch_loads"]), 8)
        self.assertIn("validation", checked)
        save_url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        fields = checked["fields"]
        response = self.client.post(save_url, {
            "watch_origin":"watch_f", "watch_validation":checked["validation"],
            "watch_loads":json.dumps(checked["watch_loads"]),
            "wu_text":fields["wu"], "core_text":fields["main"], "cd_text":fields["cd"],
        })
        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=self.athlete, slot_index=1)
        self.assertEqual(slot.source, "watch_f")
        self.assertEqual(len(slot.watch_loads), 8)
        self.assertEqual(self.client.post(self.url, {**request, "action":"suggest",
            "combine_token":"invalid"}).status_code, 400)
        self.assertEqual(GarminActivitySummary.objects.filter(athlete=self.athlete).count(), 2)

    def test_ai_main_uses_selected_measured_zone_and_can_switch_without_ai(self):
        from django.http import JsonResponse
        self.athlete.zone_speed_mps = {"0": 1000 / 360, "1": 1000 / 240, "2": 1000 / 185,
                                       "3": 1000 / 165, "4": 1000 / 150, "5": 1000 / 135, "6": 8.5}
        self.athlete.zone_hr_bpm = {"0": "151", "1": "152-161", "2": "162-172", "3": "173-181"}
        self.athlete.save(update_fields=["zone_speed_mps", "zone_hr_bpm"])
        # The six variable-distance work laps from the screenshot.
        measured = [(2085.82, 618.42, 89), (1097.98, 240.36, 151), (190.88, 60.86, 116),
                    (1289.57, 323.67, 130), (209.33, 81.25, 133), (1602.72, 359, 142),
                    (325.3, 100.41, 133), (2011.72, 420.57, 156), (351.73, 106.99, 129),
                    (2209.89, 482.53, 160), (290.34, 120.97, 126), (2989.54, 602.06, 161)]
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        samples, offset = [], 0
        for _, seconds, hr in measured:
            samples.append({"timestamp": (activity.activity_start + timedelta(seconds=offset + seconds - 2)).isoformat(),
                            "heart_rate": hr})
            offset += seconds
        activity.analysis_data = {"laps": [dict(distance=m, elapsed_time=s, avg_heart_rate=hr)
                                            for m, s, hr in measured], "heart_rate_samples": samples}
        activity.distance_m = sum(m for m, _, _ in measured)
        activity.duration_s = sum(s for _, s, _ in measured)
        activity.save()
        session = self.client.get(self.url).json()["results"][0]
        raw = session["parts"][0]["watch_loads"]
        work = [2, 4, 6, 8, 10, 12]
        self.assertEqual([raw[i-1]["hr_zone"] for i in work], ["Z0", "Z0", "Z0", "Z1", "Z1", "Z1"])
        self.assertEqual([raw[i-1]["pace_zone"] for i in work], ["Z2", "Z1", "Z2", "Z2", "Z2", "Z2"])
        proposal = deepcopy(raw)
        for i, lap in enumerate(proposal, 1):
            lap.update(segment="WU" if i == 1 else "CORE", work_rep=i in work)
            if i in work:
                lap["ai_rep"] = work.index(i) + 1
        nominal = [1100, 1300, 1600, 2000, 2200, 3000]
        main = " // ".join(f"{m} m {raw[i-1]['hr_zone']}" for m, i in zip(nominal, work))
        e_result = {"results": [{"parts": [{"e_usable": True, "training_fields": {"main": main}, "watch_loads": proposal}]}]}
        with patch("core.views.garmin_f.garmin_type_e_ayc_view", return_value=JsonResponse(e_result)) as model:
            speed = self.client.post(self.url, {"action": "suggest", "start": session["start"], "zone_basis": "speed"}).json()
            self.assertTrue(speed["ok"], speed)
            self.assertEqual([speed["watch_loads"][i-1]["zone"] for i in work], ["2", "1", "2", "2", "2", "2"])
            self.assertEqual(speed["fields"]["main"], "1100 m Z2 // 1300 m Z1 // 1600 m Z2 // 2000 m Z2 // 2200 m Z2 // 3000 m Z2")
            self.assertEqual(speed["recovery"], [3, 5, 7, 9, 11])
            stored = GarminFPreview.objects.get(user=self.coach, athlete=self.athlete)
            legacy = deepcopy(stored.result)
            legacy.pop("measured_main_zones")
            for i, key in zip(work, (f"main{n}" for n in range(1, 7))):
                legacy["template"][key] = f"{nominal[work.index(i)]} m {raw[i-1]['hr_zone']}"
                legacy["watch_loads"][i-1].update(zone=raw[i-1]["hr_zone"][1:], f_text=legacy["template"][key])
            legacy["fields"]["main"] = main
            stored.result = legacy
            stored.save(update_fields=["result"])
            restored = self.client.get(self.url).json()["results"][0]["parts"][0]["f_checked_preview"]
            self.assertEqual(restored["fields"], speed["fields"])
            self.assertEqual(restored["mapping"], speed["mapping"])
            switched = self.client.post(self.url, {"action": "manual", "start": session["start"], "zone_basis": "hr", "rezone": "1",
                "template": json.dumps(speed["template"]), "mapping": json.dumps(speed["mapping"]),
                "recovery": json.dumps(speed["recovery"])}).json()
            self.assertTrue(switched["ok"], switched)
            self.assertEqual([switched["watch_loads"][i-1]["zone"] for i in work], ["0", "0", "0", "1", "1", "1"])
            self.assertEqual(switched["fields"]["main"], main)
            self.assertEqual(switched["mapping"], speed["mapping"])
            self.assertEqual(switched["recovery"], speed["recovery"])
            self.assertEqual(model.call_count, 1)
            hr = self.client.post(self.url, {"action": "suggest", "start": session["start"], "zone_basis": "hr"}).json()
            self.assertTrue(hr["ok"], hr)
            self.assertEqual(hr["fields"]["main"], main)

    def test_auto_suggestion_uses_model_e_assignments_and_model_f_validation(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        laps = activity.analysis_data["laps"]
        laps[0]["elapsed_time"] = laps[-1]["elapsed_time"] = 380
        activity.duration_s = sum(lap["elapsed_time"] for lap in laps)
        activity.save(update_fields=["analysis_data", "duration_s"])
        answer = {
            "reply": "Checked workout",
            "intent": "update",
            "zone_basis": "pace",
            "proposal": {
                "warmup_laps": [1], "recovery_laps": [3, 5], "cooldown_laps": [7],
                "reps": [{"laps": [2], "target_meters": 1000}, {"laps": [4], "target_meters": 1000},
                         {"laps": [6], "target_meters": 500}],
            },
        }
        with patch("core.views.garmin_e.ask_model", return_value=answer) as model:
            response = self.assign("suggest")
            self.assertTrue(response.json()["ok"], response.json())
            call_count = model.call_count
            self.assertGreater(call_count, 0)
            cached = self.assign("suggest")
            self.assertEqual(model.call_count, call_count)
        data = response.json()
        self.assertTrue(data["ok"], data)
        self.assertEqual(cached.json()["mapping"], data["mapping"])
        self.assertEqual(data["template"]["wu"], "1000m")
        self.assertEqual(data["mapping"]["main1"], [[2], [4]])
        self.assertEqual(data["mapping"]["main2"], [[6]])
        self.assertEqual(data["recovery"], [3, 5])
        self.assertIn("validation", data)
        self.assertFalse(TrainingSlot.objects.filter(athlete=self.athlete).exists())
        self.template = {**data["template"], "main1": "2*1000m z4"}
        self.mapping = data["mapping"]
        self.recovery = data["recovery"]
        manual = self.assign().json()
        self.assertTrue(manual["ok"], manual)
        self.assertEqual([i for i, lap in enumerate(manual["watch_loads"], 1) if lap.get("f_zone_overwritten")], [2, 4])
        save_url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        response = self.client.post(save_url, {
            "wu_text": manual["fields"]["wu"], "core_text": manual["fields"]["main"], "cd_text": manual["fields"]["cd"],
            "watch_origin": "watch_f", "watch_validation": manual["validation"],
            "watch_loads": json.dumps(manual["watch_loads"]),
        })
        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=self.athlete, slot_index=1)
        self.assertEqual([rep["overwritten_zones"] for rep in slot.watch_main_reps], [["4"], ["4"], []])
        self.assertEqual(slot.watch_main_reps[0]["counted_zones"], ["4"])
        self.assertEqual(slot.watch_main_reps[0]["comparison_zones"], {"4": [data["watch_loads"][1]["zone"]]})
        session = self.client.get(self.url).json()["results"][0]
        preview = self.client.post(self.url, {
            "action": "manual", "start": session["start"],
            "template": json.dumps({**self.template, "main2": ""}),
            "mapping": json.dumps({**self.mapping, "main2": []}),
            "recovery": json.dumps(self.recovery), "excluded": "[6]",
        }).json()
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(len(preview["watch_loads"]), 6)
        self.assertEqual([lap["f_comparison_zone"] for lap in preview["watch_loads"]
                          if lap.get("f_zone_overwritten")],
                         [data["watch_loads"][i]["zone"] for i in (1, 3)])
        self.athlete.garmin_ai_consent_at = None
        self.athlete.save(update_fields=["garmin_ai_consent_at"])
        self.assertEqual(self.assign("suggest").status_code, 403)

    def test_alternative_suggest_and_analyze_use_local_interval_recognition(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        activity.distance_m = None
        durations = [900, 180, 45, 191, 45, 180, 46, 181, 45, 180, 45, 180, 46,
                     180, 45, 181, 46, 180, 45, 181, 480]
        activity.duration_s = sum(durations)
        activity.analysis_data = {"activity_metrics": {"sport": "ELLIPTICAL", "average_hr": 150},
                                  "laps": [{"elapsed_time": seconds, "avg_heart_rate": 155, "hr_tail": 155}
                                           for seconds in durations]}
        activity.save()
        self.athlete.zone_hr_bpm = {"1": "145", "2": "175"}
        self.athlete.save(update_fields=["zone_hr_bpm"])
        with patch("core.views.garmin_e.ask_model") as model:
            for action in ("suggest", "retry_alternative"):
                data = self.assign(action).json()
                self.assertTrue(data["ok"], data)
                self.assertIn("10*3' Z2 p45s", data["fields"]["alt"])
                self.assertEqual(sum(load["seconds"] for load in data["watch_loads"]), sum(durations))
        model.assert_not_called()

    def test_alternative_suggestion_saves_measured_laps_as_model_f(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        activity.distance_m = None
        activity.duration_s = 1080
        activity.analysis_data = {
            "activity_metrics": {"sport": "ELLIPTICAL", "average_hr": 120},
            "laps": [{"elapsed_time": seconds, "avg_heart_rate": hr, "hr_tail": hr}
                     for seconds, hr in ((300, 105), (480, 150), (300, 110))],
        }
        activity.save()
        self.athlete.zone_hr_bpm = {"1": "130", "2": "145", "3": "160"}
        self.athlete.save(update_fields=["zone_hr_bpm"])
        part = self.client.get(self.url).json()["results"][0]["parts"][0]
        self.assertTrue(part["f_is_alternative"])
        self.assertTrue(part["f_auto_suggest"])
        self.assertEqual([lap["seconds"] for lap in part["alternative_laps"]], [300, 480, 300])
        answer = {"reply": "Checked elliptical workout", "intent": "update", "zone_basis": "hr",
                  "proposal": {"warmup_laps": [1], "reps": [{"laps": [2], "target_seconds": 480}],
                               "cooldown_laps": [3]}}
        with patch("core.views.garmin_e.ask_model", return_value=answer):
            data = self.assign("suggest").json()
        self.assertTrue(data["ok"], data)
        conversation = GarminEConversation.objects.get(athlete=self.athlete)
        conversation.state["part"].pop("alternative_measured_loads", None)
        conversation.save(update_fields=["state"])
        with patch("core.views.garmin_e.ask_model") as model:
            cached = self.assign("suggest").json()
        model.assert_not_called()
        self.assertEqual(cached["watch_loads"], data["watch_loads"])
        self.assertIn("Elliptical", data["fields"]["alt"])
        restored = self.client.get(self.url).json()["results"][0]["parts"][0]["f_checked_preview"]
        self.assertEqual(restored["watch_loads"], data["watch_loads"])
        session = self.client.get(self.url).json()["results"][0]
        edits = [
            {"text": "Elliptical 5' Z1", "laps": [1], "role": "Warm-up"},
            {"text": "Elliptical 8'05\" Z4", "laps": [2], "role": "Work"},
            {"text": "Elliptical 5' Z1", "laps": [3], "role": "Cooldown"},
        ]
        with patch("core.views.garmin_e.ask_model") as model:
            response = self.client.post(self.url, {
                "action": "check_alternative", "start": session["start"], "blocks": json.dumps(edits),
            })
        model.assert_not_called()
        data = response.json()
        self.assertTrue(data["ok"], data)
        self.assertIn("8'05\"", data["fields"]["alt"])
        save_url = reverse("slot_modal", args=[2026, 11, 14, 2]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        self.assertEqual(sum(load["seconds"] for load in data["watch_loads"]), 1080)
        response = self.client.post(save_url, {
            "alt_text": data["fields"]["alt"], "watch_origin": "watch_f", "watch_fields": "alternative_replace",
            "watch_validation": data["validation"], "watch_loads": json.dumps(data["watch_loads"]),
        })
        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=self.athlete, date="2026-11-14", slot_index=2)
        self.assertEqual(slot.source, "watch_f")
        laps = [lap for segment in slot.segments.filter(type="ALT").order_by("order")
                for lap in segment.watch_alternative_data["laps"]]
        self.assertEqual((laps[1]["zone"], laps[1]["measured_zone"]), ("4", "3"))
        self.assertEqual([lap["seconds"] for lap in laps], [300, 480, 300])
        slot.segments.create(type="CORE", order=1, text="1000m Z1")
        previous_loads = slot.watch_loads
        response = self.client.post(save_url + "&plan=" + str(slot.plan_id), {
            "alt_text": data["fields"]["alt"], "watch_origin": "watch_f", "watch_fields": "alternative",
            "watch_validation": data["validation"], "watch_loads": json.dumps(data["watch_loads"]),
        })
        self.assertEqual(response.status_code, 200)
        slot.refresh_from_db()
        self.assertEqual(slot.core_text(), "1000m Z1")
        self.assertEqual(slot.watch_loads, previous_loads)
        self.assertEqual(slot.segments.filter(type="ALT").count(), 6)

    def test_pilates_can_be_added_as_strength_in_model_f(self):
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        activity.distance_m = None
        activity.duration_s = 3537
        activity.analysis_data = {"activity_metrics": {"sport": "PILATES", "average_hr": 74}}
        activity.save()
        with patch("core.views.garmin_e.ask_model") as model:
            data = self.assign("suggest").json()
        model.assert_not_called()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["fields"], {"strength": "Pilates 58'57\""})
        url = reverse("slot_modal", args=[2026, 11, 14, 1]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        self.assertEqual(self.client.post(url, {"core_text": "1000m Z1", "core2_text": "Gym 15min"}).status_code, 200)
        response = self.client.post(url, {"watch_origin": "watch_f", "watch_fields": "strength_add",
            "watch_strength_text": data["fields"]["strength"], "watch_loads": "[]", "watch_validation": data["validation"]})
        self.assertEqual(response.status_code, 204)
        slot = TrainingSlot.objects.get(athlete=self.athlete, slot_index=1)
        self.assertEqual(slot.core_text(), "1000m Z1")
        self.assertEqual(slot.segments.get(type="CORE2").text, "Gym 15min\nPilates 58'57\"")

    def test_ai_cannot_rewrite_template_and_partial_cannot_save(self):
        with patch("core.views.garmin_f.ask_model",return_value=dict(reply="Done",mapping=self.mapping,recovery=self.recovery,template={"main1":"8000m z6"})):
            data=self.assign("match").json()
        self.assertTrue(data["ok"],data)
        self.assertEqual(data["fields"]["main"],"2*1000m z2 // 500m z3")
        self.mapping = {}
        self.recovery = []
        with patch("core.views.garmin_f.ask_model",return_value=dict(reply="Done",mapping={},recovery=[])):
            partial=self.assign("match").json()
        self.assertFalse(partial["ok"])
        self.assertNotIn("validation",partial)
        self.assertIn("WU",partial["message"])

    def test_match_keeps_entered_laps_and_finds_main_from_measurements(self):
        self.mapping = {"wu": [[1]], "cd": [[7]]}
        self.recovery = [3]
        with patch("core.views.garmin_f.ask_model") as model:
            data = self.assign("match").json()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["mapping"]["wu"], [[1]])
        self.assertEqual(data["mapping"]["main1"], [[2], [4]])
        self.assertEqual(data["recovery"], [3, 5])
        model.assert_not_called()

    def test_matches_continuous_main_from_eight_autolaps_without_ai(self):
        distances = [1006.02, 1001.98, 996.6, 1001.02, 1000.24, 1000.83, 999.16, 706.62]
        laps = [dict(distance=distance, elapsed_time=240 if i < 7 else 171)
                for i, distance in enumerate(distances)]
        GarminActivitySummary.objects.filter(athlete=self.athlete).update(
            distance_m=sum(distances), duration_s=1851, analysis_data={"laps": laps})
        self.template = dict(wu="", main1="7700m z1>z2", main2="", main3="", cd="")
        self.mapping = {}
        self.recovery = []
        with patch("core.views.garmin_f.ask_model") as model:
            data = self.assign("match").json()
        model.assert_not_called()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["mapping"]["main1"], [list(range(1, 9))])
        self.assertEqual(data["recovery"], [])
        self.assertIn("validation", data)

    def test_reports_which_template_field_is_invalid(self):
        self.template["main2"] = "enkeldrills"
        with patch("core.views.garmin_f.ask_model") as model:
            response = self.assign("match")
        model.assert_not_called()
        self.assertEqual(response.status_code, 400)
        self.assertIn("Main 2", response.json()["message"])

    def test_reports_expected_and_measured_distance_for_rejected_rep(self):
        self.mapping["main1"][1] = [3]
        self.recovery = [5]
        data = self.assign().json()
        self.assertIn("Main 1, group 2 (laps 3): expected 1000 m, measured 100.0 m", data["message"])
        self.assertNotIn("validation", data)

    def test_reports_ai_timeout_without_exposing_provider_details(self):
        self.mapping = {}
        with patch("core.views.garmin_f.ask_model", side_effect=TimeoutError("provider details")):
            response = self.assign("match")
        self.assertEqual(response.status_code, 504)
        self.assertIn("timed out", response.json()["message"])
        self.assertNotIn("provider details", response.json()["message"])

    def test_complete_local_match_uses_recovery_without_ai(self):
        self.mapping.pop("main1")
        self.recovery = []
        with patch("core.views.garmin_f.ask_model") as model:
            data = self.assign("match").json()
        model.assert_not_called()
        self.assertTrue(data["ok"], data)
        self.assertEqual(data["mapping"]["main1"], [[2], [4]])
        self.assertEqual(data["recovery"], [3, 5])

    def test_checked_preview_restored_until_recording_changes(self):
        from django.core import signing
        from core.views.garmin_e import preview_digest

        checked = self.assign().json()
        self.assertTrue(checked["ok"], checked)
        preview = self.client.get(self.url).json()["results"][0]["parts"][0]["f_checked_preview"]
        for key in ("template", "mapping", "recovery", "excluded", "fields", "watch_loads"):
            self.assertEqual(preview[key], checked[key])
        self.assertEqual(signing.loads(preview["validation"], salt="garmin-f-save"),
                         [self.coach.pk, self.athlete.pk, "2026-11-14", preview_digest(preview["fields"], preview["watch_loads"])])
        self.mapping["main1"] = [[99]]
        self.assertFalse(self.assign().json()["ok"])
        restored = self.client.get(self.url).json()["results"][0]["parts"][0]["f_checked_preview"]
        self.assertEqual(restored["mapping"], checked["mapping"])
        activity = GarminActivitySummary.objects.get(athlete=self.athlete)
        activity.analysis_data["laps"][0]["elapsed_time"] += 1
        activity.save(update_fields=["analysis_data"])
        self.assertNotIn("f_checked_preview", self.client.get(self.url).json()["results"][0]["parts"][0])

    def test_model_f_preserves_planned_race_in_either_daypart(self):
        from core.models import TrainingPlan
        plan = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        for index, distance, title, special in [(1, 5000, "Trier 5k RACE", "RACE"),
                                                (2, 1500, "Track final", "IMPORTANT_RACE")]:
            planned = TrainingSlot.objects.create(plan=plan, athlete=self.athlete, date="2026-11-14", slot_index=index)
            planned.segments.create(type="CORE", text=title, special=special, distance_m=distance)
            summary = GarminActivitySummary.objects.get(athlete=self.athlete)
            summary.analysis_data["laps"] = [{"distance": m, "elapsed_time": m * 0.2}
                                             for m in (3751, distance, 1941)]
            summary.distance_m = 5692 + distance
            summary.duration_s = round(summary.distance_m * 0.2)
            summary.save()
            self.template = dict(wu="", main1="3751 m Z1", main2=f"{distance} m Z4", main3="1941 m Z1", cd="")
            self.mapping = dict(wu=[], main1=[[1]], main2=[[2]], main3=[[3]], cd=[])
            self.recovery = []
            data = self.assign().json()
            self.assertTrue(data["ok"], data)
            url = reverse("slot_modal", args=[2026, 11, 14, index]) + "?" + urlencode(
                dict(athlete=self.athlete.pk, source="athlete_year", plan=plan.pk))
            saved = self.client.post(url, dict(watch_origin="watch_f", watch_validation=data["validation"],
                watch_loads=json.dumps(data["watch_loads"]), core_text=data["fields"]["main"]))
            self.assertEqual(saved.status_code, 200, saved.content[:300])
            planned.refresh_from_db()
            self.assertEqual(planned.segments.get(special=special).text, self.template["main2"])
            self.assertEqual([l["meters"] for l in planned.watch_loads if l.get("race")], [distance])
            planned.segments.update(special="")
            planned.watch_loads = data["watch_loads"]
            planned.save(update_fields=["watch_loads"])
        diary = self.client.get(reverse("athlete_year_calendar"), {
            "athlete": self.athlete.pk, "start": "2026-11-09"})
        week = diary.context["week_rows"][0]
        self.assertEqual(week["sum_race_km"], "6.5")
        for index, label in [(1, "Trier 5k RACE"), (2, "Track final Race!")]:
            cell = week["mobile_days"][5][f"slot{index}"]
            self.assertIn(label, cell["slot"].segments.all()[1].display_text)
            self.assertIn("Z4", cell["slot"].segments.all()[1].display_text)

        # Identical distance and zone without a race in the plan remain regular training.
        planned.watch_plan_snapshot = {"segments": [{"type": "CORE", "text": "1500 m Z4", "distance_m": 1500}]}
        planned.save(update_fields=["watch_plan_snapshot"])
        diary = self.client.get(reverse("athlete_year_calendar"), {
            "athlete": self.athlete.pk, "start": "2026-11-09"})
        week = diary.context["week_rows"][0]
        self.assertEqual(week["sum_race_km"], "5.0")
        self.assertFalse(week["cells2"][5]["slot"].segments.all()[1].special)

    def test_pm_watch_visible_after_save_with_race_attendance_only(self):
        from core.models import RaceAttendance, RaceEvent
        race = RaceEvent.objects.create(owner=self.coach, name="Barcelona 5k", date="2026-11-14")
        RaceAttendance.objects.create(athlete=self.athlete, race=race)
        distances = [1000,1000,1000,10,396,51,393,10,190,10,50,100,50,150,50] + [1000]*9 + [68]
        summary = GarminActivitySummary.objects.get(athlete=self.athlete)
        summary.analysis_data["laps"] = [
            {"distance": m, "elapsed_time": m * 0.2} for m in distances]
        summary.distance_m = sum(distances)
        summary.duration_s = round(sum(distances) * 0.2)
        summary.save()
        self.template = dict(wu="", main1="3000 m Z1", main2="2×400 m Z4 p45", main3="200 m Z5",
                             main4="100 m Z6", main5="150 m Z5", main6="5000m Z4", main7="4068 m Z1", cd="")
        self.mapping = dict(wu=[], main1=[[1,2,3,4]], main2=[[5],[7,8]], main3=[[9,10]],
                            main4=[[12]], main5=[[14]], main6=[[16,17,18,19,20]], main7=[[21,22,23,24,25]], cd=[])
        self.recovery = [6,11,13,15]
        data = self.assign().json()
        fields = data["fields"]
        url = reverse("slot_modal", args=[2026, 11, 14, 2]) + "?" + urlencode(
            dict(athlete=self.athlete.pk, source="athlete_year"))
        saved = self.client.post(url, dict(
            watch_origin="watch_f", watch_validation=data["validation"],
            watch_loads=json.dumps(data["watch_loads"]), wu_text=fields["wu"],
            core_text=fields["main"], cd_text=fields["cd"]))
        self.assertEqual(saved.status_code, 200, saved.content[:300])
        stored = TrainingSlot.objects.get(athlete=self.athlete, date=race.date, slot_index=2)
        self.assertEqual(stored.segments.get(special="RACE_PENDING").text, "5000m Z4")
        self.assertEqual([l["f_field"] for l in stored.watch_loads if l.get("race")], ["main6"] * 5)
        # Reproduce an older save hidden behind an attendance-only race.
        stored.segments.update(special="")
        stored.watch_loads = data["watch_loads"]
        stored.save(update_fields=["watch_loads"])
        diary = self.client.get(reverse("athlete_year_calendar"), {
            "athlete": self.athlete.pk, "start": "2026-11-09"})
        week = diary.context["week_rows"][0]
        self.assertEqual(week["sum_race_km"], "5.0")
        for slot in (week["cells2"][5]["slot"], week["mobile_days"][5]["slot2"]["slot"]):
            self.assertEqual(slot.source, "watch_f")
            self.assertEqual(len(slot.watch_loads), len(data["watch_loads"]))
            races = [seg for seg in slot.segments.all() if seg.special == "RACE_PENDING"]
            self.assertEqual([seg.text for seg in races], ["5000m Z4"])
            self.assertIn("Barcelona 5k", races[0].display_text)
            self.assertEqual(sum(l["meters"] for l in slot.watch_loads if l.get("race")), 5000)

    def test_manual_save_clock_diary_and_tamper(self):
        GarminActivitySummary.objects.filter(athlete=self.athlete).update(device_name="fēnix 8")
        session = self.client.get(self.url).json()["results"][0]
        self.assertEqual(session["garmin_attributions"], ["Garmin fēnix 8"])
        self.template.update(wu="1000m", cd="1000m")
        data=self.assign().json()
        self.assertTrue(data["ok"],data)
        fields=data["fields"]
        self.assertEqual((fields["wu"], fields["cd"]), ("1000m", "1000m"))
        self.assertEqual([lap["zone"] for lap in data["watch_loads"] if lap["f_field"] in {"wu", "cd"}], ["0", "0"])
        url=reverse("slot_modal",args=[2026,11,14,1])+"?"+urlencode(dict(athlete=self.athlete.pk,source="athlete_year"))
        payload=dict(watch_origin="watch_f",watch_validation=data["validation"],watch_loads=json.dumps(data["watch_loads"]),
                     wu_text=fields["wu"],core_text=fields["main"],cd_text=fields["cd"])
        rejected=self.client.post(url,dict(payload,core_text="8000m z6"))
        self.assertEqual(rejected.status_code,400)
        saved=self.client.post(url,payload)
        self.assertEqual(saved.status_code,200,saved.content[:300])
        slot=TrainingSlot.objects.get(athlete=self.athlete,date="2026-11-14",slot_index=1)
        TrainingSlot.objects.filter(pk=slot.pk).update(source="watch_e")
        replaced = self.client.post(url + "&plan=" + str(slot.plan_id), payload)
        self.assertEqual(replaced.status_code, 200)
        slot.refresh_from_db()
        self.assertEqual(slot.source,"watch_f")
        restored = self.client.get(self.url).json()["results"][0]["parts"][0]["f_checked_preview"]
        self.assertEqual(restored["mapping"], data["mapping"])
        self.assertEqual(slot.core_text(),fields["main"])
        self.assertEqual(slot.watch_loads[0]["garmin_attributions"], ["Garmin fēnix 8"])
        diary_url = reverse("athlete_year_calendar") + "?" + urlencode({
            "athlete": self.athlete.pk, "start": "2026-11-09",
        })
        diary = self.client.get(diary_url)
        self.assertContains(diary, 'data-garmin-source="Garmin fēnix 8"')
        self.assertNotContains(diary, '>Garmin fēnix 8<')
        # Older Model F saves can look up the exact recording by start time.
        for load in slot.watch_loads:
            load.pop("garmin_attributions")
        slot.save(update_fields=["watch_loads"])
        diary = self.client.get(diary_url)
        self.assertContains(diary, 'data-garmin-source="Garmin fēnix 8"')
        self.assertNotContains(diary, '>Garmin fēnix 8<')
        from core.views.calendar import _annotate_slot_segment_display_times
        display_slot=TrainingSlot.objects.prefetch_related("segments").get(pk=slot.pk)
        _annotate_slot_segment_display_times(display_slot,self.athlete)
        for seg in display_slot.segments.all():
            self.assertTrue(seg.display_text.startswith(seg.text),seg.display_text)
        self.assertEqual([r["measured_seconds"] for r in slot.watch_main_reps],[240,230,100])
        self.assertEqual([r["counted_zones"] for r in display_slot.watch_main_reps], [["2"], ["2"], ["3"]])
        from core.views.calendar import _watch_segment_loads, _ayc_slot_loads_for_totals
        first=slot.segments.filter(type="CORE").order_by("order").first()
        self.assertEqual([l["seconds"] for l in _watch_segment_loads(first)],[240,230])
        totals=_ayc_slot_loads_for_totals(slot,self.athlete)
        self.assertEqual(sum(l["meters"] for l in totals if l["zone"]=="3"),500)

    def test_other_coach_denied_and_manual_without_ai_consent(self):
        other=get_user_model().objects.create_user(username="other-f",is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.force_login(self.coach)
        self.athlete.garmin_ai_consent_at=None;self.athlete.save()
        self.assertTrue(self.assign().json()["ok"])
        with patch("core.views.garmin_f.ask_model") as model:
            self.assertEqual(self.assign("match").status_code,403)
            model.assert_not_called()

    def test_athlete_info_hides_model_f_toggle_but_keeps_auto_match(self):
        settings_url=reverse("coach_athlete_edit",args=[self.athlete.pk])
        settings = self.client.get(settings_url)
        self.assertNotContains(settings, 'id="garmin_model_f_enabled"')
        self.assertContains(settings, 'id="garmin_model_f_auto_match"')

    def test_identical_main_fields_keep_distinct_source_times(self):
        self.template["main1"]="1000m z2"
        self.template["main2"]="1000m z2"
        self.template["main3"]="500m z3"
        self.mapping.update(main1=[[2]],main2=[[4]],main3=[[6]])
        data=self.assign().json();self.assertTrue(data["ok"],data)
        url=reverse("slot_modal",args=[2026,11,14,1])+"?"+urlencode(dict(athlete=self.athlete.pk,source="athlete_year"))
        fields=data["fields"]
        response=self.client.post(url,dict(watch_origin="watch_f",watch_validation=data["validation"],watch_loads=json.dumps(data["watch_loads"]),
            wu_text=fields["wu"],core_text=fields["main"],cd_text=fields["cd"]))
        self.assertEqual(response.status_code,200)
        slot=TrainingSlot.objects.get(athlete=self.athlete,date="2026-11-14",slot_index=1)
        from core.views.calendar import _watch_segment_loads
        segments=list(slot.segments.filter(type="CORE").order_by("order"))
        self.assertEqual([_watch_segment_loads(s)[0]["seconds"] for s in segments],[240,230,100])

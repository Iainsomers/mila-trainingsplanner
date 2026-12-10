from types import SimpleNamespace
from django.test import SimpleTestCase
from core.views.calendar import _ayc_slot_loads_for_totals, _VirtualSlot, _virtual_segment_from_text
from core.stats import _alt_zone_durations


class AlternativeProgressionTests(SimpleTestCase):
    def test_standard_alternative_compact_and_trailing_set_pauses(self):
        from core.alternative import parse_alternative_text

        for text, expected in (
            ("Elliptical (15' z2) sp2", [("2", 900), ("1", 120)]),
            ("Elliptical (3*10' z3 p2)", [("3", 1800), ("1", 240)]),
        ):
            with self.subTest(text=text):
                parsed = parse_alternative_text(text)
                self.assertEqual(parsed.duration_s, sum(seconds for _, seconds in expected))
                self.assertEqual(_alt_zone_durations(_virtual_segment_from_text("ALT", text)), expected)

    def test_calendar_colors_mixed_elliptical_and_xt_by_work_duration(self):
        import json
        from django.template.loader import render_to_string
        from core.views.calendar import _annotate_slot_segment_display_times

        for text in (
            "Elliptical 10' z2 - 2' z1 - 10' z3 - 2' z1 - 10' z3 - 2' z1 - 10' z3",
            "XT (10' z2-120s z1-10' z3-120s z1-10' z3-120s z1-10' z3)",
            "Elliptical (10' z2-2' z1-10' z3-2' z1-10' z3-2' z1-10' z3)",
        ):
            with self.subTest(text=text):
                segment = _virtual_segment_from_text("ALT", text)
                slot = _VirtualSlot([segment])
                _annotate_slot_segment_display_times(slot, None)
                self.assertEqual(json.loads(segment.alt_display_color_parts), [["2", 600], ["3", 1800]])
                self.assertIn("data-alt-color-parts=", render_to_string(
                    "core/partials/segment_display.html", {"seg": segment},
                ))
                loads = _ayc_slot_loads_for_totals(slot)
                self.assertEqual(sum(row["seconds"] for row in loads if row["zone"] == "1"), 360)

    def test_diary_colors_compact_alternative_by_work_zone(self):
        from django.template.loader import render_to_string
        from core.views.calendar import _annotate_slot_segment_display_times

        text = "Elliptical 15*3' Z2 p75s"
        segment = _virtual_segment_from_text("ALT", text)
        slot = _VirtualSlot([segment])
        _annotate_slot_segment_display_times(slot, None)
        html = render_to_string("core/partials/segment_display.html", {"seg": segment})
        self.assertIn('class="pill pill-z2"', html)
        self.assertEqual(_alt_zone_durations(segment), [("2", 2700), ("1", 1050)])

    def test_unzoned_cycling_keeps_full_minutes_in_alt_z1(self):
        from core.alternative import parse_alternative_text

        text = """Indoor Cycling 56'27" """
        parsed = parse_alternative_text(text)
        self.assertEqual((parsed.zone, parsed.duration_s), (1, 3387))
        segment = SimpleNamespace(type="ALT", text=text.strip(), zone="", duration_s=27)
        self.assertEqual(_alt_zone_durations(segment), [("1", 3387)])
        loads = _ayc_slot_loads_for_totals(_VirtualSlot([segment]))
        self.assertEqual([(load["zone"], load["seconds"]) for load in loads], [("1", 3387)])

    def test_compound_main_counts_each_distance_in_its_zone(self):
        from core.stats import _compound_rep_loads

        text = "3x (200m Z2 + 150m Z3 + 200m Z3 + 150m Z4 p2 sp5)"
        expected = [("2", 600), ("3", 450), ("3", 600), ("4", 450)]
        for notation in (text, text.replace(" + ", "-"), text.replace(" + ", "-").rstrip(")")):
            with self.subTest(notation=notation):
                segment = _virtual_segment_from_text("CORE", notation)
                diary = _ayc_slot_loads_for_totals(_VirtualSlot([segment]))
                self.assertEqual([(row["zone"], row["meters"]) for row in diary], expected)
                stats = _compound_rep_loads(segment, "2", {"2": 4, "3": 5, "4": 6})
                self.assertEqual([(row["zone"], row["distance_m"]) for row in stats], expected)

    def test_pilates_counts_as_strength_in_stats_and_diary(self):
        segment = SimpleNamespace(type="ALT", text="Bike 30' Z1 // 53'30\" Pilates Z1", zone="1")
        expected = [("1", 1800), ("7", 3210)]
        self.assertEqual(_alt_zone_durations(segment), expected)
        loads = _ayc_slot_loads_for_totals(_VirtualSlot([segment]))
        self.assertEqual([(load["zone"], load["seconds"]) for load in loads], expected)
        segment.text = "Pilates 54' Z1"
        segment.watch_alternative_data = {"text": segment.text, "laps": [{"seconds": 3210.5}]}
        self.assertEqual(_alt_zone_durations(segment), [("7", 3210.5)])

    def test_plus_and_double_slash_give_same_totals_in_existing_and_base_slots(self):
        from core.views.calendar import _virtual_slot_from_base_training
        expected = [('1',1500),('2',1800),('1',1500)]
        for separator in [' + ', '//', ' + // ']:
            text = separator.join(["25'z1", "3*10' z2", "25'z1 elliptical"])
            seg = SimpleNamespace(type='ALT',text=text,zone='1',duration_s=1500)
            self.assertEqual(_alt_zone_durations(seg),expected)
            for slot in [_VirtualSlot([seg]),_virtual_slot_from_base_training('ALT='+text)]:
                loads = _ayc_slot_loads_for_totals(slot)
                self.assertEqual([(l['zone'],l['seconds']) for l in loads],expected)
                self.assertTrue(all(l['kind']=='alt' and not l.get('meters') for l in loads))

    def test_plus_does_not_split_nested_sets_or_zone_ranges(self):
        from core.alternative import split_alternative_segments
        self.assertEqual(split_alternative_segments("2*(5' z1 + 3' z2) + 10' z2-z3 // 5' z1"),
                         ["2*(5' z1 + 3' z2)","10' z2-z3","5' z1"])

    def test_combined_and_split_segments_agree_on_repeated_progression(self):
        text = "20'z1 // 15*3' z2>z3 // 10'z1 p1"
        combined = SimpleNamespace(type='ALT', text=text, zone='1', duration_s=1200)
        expected = [('1',1200),('2',1350),('3',1350),('1',600)]
        self.assertEqual(_alt_zone_durations(combined), expected)
        split = [_virtual_segment_from_text('ALT', part.strip()) for part in text.split('//')]
        self.assertEqual([pair for seg in split for pair in _alt_zone_durations(seg)], expected)
        for segments in [[combined],split]:
            loads = _ayc_slot_loads_for_totals(_VirtualSlot(segments))
            self.assertEqual([(l['zone'],l['seconds']) for l in loads], expected)
            self.assertTrue(all(l['kind']=='alt' and not l.get('meters') for l in loads))

    def test_downward_and_three_zone_ranges_preserve_total_duration(self):
        for text, expected in [("9' z1>z3", [('1',180),('2',180),('3',180)]),
                               ("3*3' z3>z2", [('3',270),('2',270)]),
                               ("9' z2", [('2',540)])]:
            seg = SimpleNamespace(type='ALT',text=text,zone='2',duration_s=None)
            self.assertEqual(_alt_zone_durations(seg),expected)
            self.assertEqual(sum(s for _,s in expected),540)

    def test_high_alternative_zones_are_counted(self):
        seg = SimpleNamespace(
            type='ALT',
            text="30' warm up // 3x 8' z4 (40\" @ 350w / 20\" @ 250w) p6' // 30' cooldown",
            zone='1',
            duration_s=None,
        )
        self.assertEqual(_alt_zone_durations(seg), [('1',1800), ('4',1440), ('1',1800)])

    def test_prefixed_repeat_symbols_override_stale_stored_duration(self):
        for symbol in ['*', 'x', '×']:
            seg = SimpleNamespace(
                type='ALT',
                text=f"Elliptical 16{symbol}3' p45 Z2>Z3",
                zone='2',
                duration_s=180,
            )
            self.assertEqual(_alt_zone_durations(seg), [('2',1440), ('3',1440)])

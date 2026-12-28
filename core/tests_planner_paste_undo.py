import json
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Athlete, CoachAccess, CoachSettings, PlannerPasteUndo, StandardStrengthProgram, TrainingPhoto, TrainingPlan, TrainingSegment, TrainingSlot


class PlannerPasteUndoTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="undo-coach", is_staff=True)
        self.athlete = Athlete.objects.create(owner=self.coach, name="Undo Runner", birth_year=2000, gender="X")
        self.plan = TrainingPlan.objects.create(owner=self.coach, name="General undo", plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        self.flex = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        self.client.force_login(self.coach)
        self.day = date(2026, 12, 21)
        self.target = self.day + timedelta(days=7)

    def make_slot(self, plan, day, text, slot_index=1, athlete=None, **fields):
        slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=slot_index, athlete=athlete, **fields)
        slot.segments.create(type="CORE", text=text, zone="2", order=1, parsed_at=timezone.now())
        return slot

    def post_slot(self, action, day, plan, athlete=None):
        params = f"?plan={plan.pk}"
        if athlete:
            params += f"&athlete={athlete.pk}&source=flex"
        return self.client.post(f"/slot-{action}/{day:%Y/%m/%d}/1/" + params)

    def post_week(self, action, day):
        return self.client.post(f"/week-{action}/{day:%Y/%m/%d}/?plan={self.plan.pk}")

    def pending(self, scope):
        return PlannerPasteUndo.objects.get(user=self.coach, scope=scope)

    def undo(self, record):
        return self.client.post(reverse("planner_paste_undo", args=[record.token]))

    def test_general_week_restores_overwritten_and_empty_destinations(self):
        self.make_slot(self.plan, self.day, "Copied training")
        original = self.make_slot(self.plan, self.target, "Original Monday", segment_order=["WU", "CORE", "MOB", "CORE2", "SPR", "ALT", "CD"])
        other = self.make_slot(self.plan, self.target + timedelta(days=2), "Original Wednesday", slot_index=2)
        untouched = self.make_slot(self.plan, self.target + timedelta(days=7), "Following week")
        original_segment = original.segments.get()
        original_segment.watch_alternative_data = {"test": 15}
        original_segment.save(update_fields=["watch_alternative_data"])
        self.assertEqual(self.post_week("copy", self.day).status_code, 200)
        self.assertEqual(self.post_week("paste", self.target).status_code, 200)
        record = self.pending(PlannerPasteUndo.GENERAL)
        self.assertEqual(original.segments.get().text, "Copied training")
        self.assertEqual(other.segments.count(), 0)
        self.assertEqual(len(record.before), 14)
        page = self.client.get(reverse("trainer_planning_detail", args=[self.plan.pk]))
        self.assertContains(page, f'data-undo-url="{reverse("planner_paste_undo", args=[record.token])}"')
        self.assertEqual(self.undo(record).status_code, 200)
        original.refresh_from_db()
        self.assertEqual(original.segment_order, ["WU", "CORE", "MOB", "CORE2", "SPR", "ALT", "CD"])
        restored = original.segments.get()
        self.assertEqual(restored.text, "Original Monday")
        self.assertEqual(restored.parsed_at, original_segment.parsed_at)
        self.assertEqual(restored.watch_alternative_data, {"test": 15})
        self.assertEqual(other.segments.get().text, "Original Wednesday")
        self.assertEqual(untouched.segments.get().text, "Following week")
        self.assertEqual(TrainingSlot.objects.filter(plan=self.plan, date__range=(self.target, self.target+timedelta(days=6))).count(), 2)
        self.assertEqual(self.undo(record).status_code, 409)

    def test_general_slot_undo_is_only_latest_and_refuses_intervening_edit(self):
        self.make_slot(self.plan, self.day, "Copied")
        self.assertEqual(self.post_slot("copy", self.day, self.plan).status_code, 200)
        self.assertEqual(self.post_slot("paste", self.target, self.plan).status_code, 200)
        first = self.pending(PlannerPasteUndo.GENERAL)
        other_day = self.target + timedelta(days=1)
        self.assertEqual(self.post_slot("paste", other_day, self.plan).status_code, 200)
        second = self.pending(PlannerPasteUndo.GENERAL)
        self.assertNotEqual(first.token, second.token)
        self.assertEqual(self.undo(first).status_code, 409)
        self.assertEqual(self.undo(second).status_code, 200)
        self.assertTrue(TrainingSlot.objects.filter(plan=self.plan, date=self.target).exists())
        self.assertFalse(TrainingSlot.objects.filter(plan=self.plan, date=other_day).exists())
        self.assertEqual(self.post_slot("paste", other_day, self.plan).status_code, 200)
        third = self.pending(PlannerPasteUndo.GENERAL)
        segment = TrainingSegment.objects.get(slot__plan=self.plan, slot__date=other_day)
        segment.text = "Later edit"
        segment.save(update_fields=["text"])
        self.assertEqual(self.undo(third).status_code, 409)
        segment.refresh_from_db()
        self.assertEqual(segment.text, "Later edit")

    def test_individual_slot_undo_removes_new_override_without_touching_base(self):
        self.make_slot(self.flex, self.day, "Copied personal", athlete=self.athlete)
        base = self.make_slot(self.plan, self.target, "Shared original")
        self.assertEqual(self.post_slot("copy", self.day, self.flex, self.athlete).status_code, 200)
        self.assertEqual(self.post_slot("paste", self.target, self.plan, self.athlete).status_code, 200)
        record = self.pending(PlannerPasteUndo.INDIVIDUAL)
        self.assertTrue(TrainingSlot.objects.filter(plan=self.flex, athlete=self.athlete, date=self.target).exists())
        CoachSettings.objects.update_or_create(user=self.coach, defaults={"individual_plans_day_cards": True})
        page = self.client.get(reverse("flex_planner") + f"?weeks=1&start={self.target.isoformat()}&athletes={self.athlete.pk}")
        self.assertContains(page, f'data-undo-url="{reverse("planner_paste_undo", args=[record.token])}"')
        self.assertContains(page, "flex-mobile-planner")
        self.assertEqual(self.undo(record).status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(plan=self.flex, athlete=self.athlete, date=self.target).exists())
        self.assertEqual(base.segments.get().text, "Shared original")

    def test_individual_week_undo_restores_watch_metadata_and_skips_untouched(self):
        original = self.make_slot(self.flex, self.target, "Measured", athlete=self.athlete,
                                  source="watch_f", watch_loads=[{"meters": 1000}], watch_main_reps=[{"meters":1000}],
                                  watch_plan_snapshot={"segments": [{"text": "Planned"}]}, running_zero_zone=False)
        program = StandardStrengthProgram.objects.create(owner=self.coach, name="Strength undo")
        photo = TrainingPhoto.objects.create(owner=self.coach, image=b"photo", thumbnail=b"thumb")
        original.segments.create(type="CORE2", text="Strength", order=2, standard_strength_program=program, photo_ids=[str(photo.pk)])
        skip = self.make_slot(self.flex, self.target, "Skip", slot_index=2, athlete=self.athlete)
        payload = {"days": [{"1": {"segments": [{"type": "CORE", "text": "Copied", "zone": "2"}]}, "2": {"skip": True}}, {"1": {"segments": [{"type": "CORE", "text": "New", "zone": "2"}]}}]}
        params = f"?athlete={self.athlete.pk}&source=flex"
        self.assertEqual(self.client.post(reverse("flex_week_copy") + params, {"payload": json.dumps(payload)}).status_code, 200)
        self.assertEqual(self.client.post(reverse("flex_week_paste") + params, {"target_week_start": self.target.isoformat()}).status_code, 200)
        record = self.pending(PlannerPasteUndo.INDIVIDUAL)
        self.assertEqual(len(record.before), 2)
        self.assertEqual(self.undo(record).status_code, 200)
        original.refresh_from_db()
        self.assertEqual(original.source, "watch_f")
        self.assertEqual(original.watch_loads, [{"meters": 1000}])
        self.assertEqual(original.watch_main_reps, [{"meters": 1000}])
        self.assertEqual(original.watch_plan_snapshot, {"segments": [{"text": "Planned"}]})
        self.assertFalse(original.running_zero_zone)
        self.assertEqual(original.segments.get(type="CORE").text, "Measured")
        strength = original.segments.get(type="CORE2")
        self.assertEqual(strength.standard_strength_program_id, program.pk)
        self.assertEqual(strength.photo_ids, [str(photo.pk)])
        self.assertEqual(skip.segments.get().text, "Skip")
        self.assertFalse(TrainingSlot.objects.filter(plan=self.flex, athlete=self.athlete, date=self.target + timedelta(days=1)).exists())

    def test_other_user_and_revoked_editor_cannot_undo(self):
        editor = get_user_model().objects.create_user(username="undo-editor", is_staff=True)
        access = CoachAccess.objects.create(owner=self.coach, grantee=editor, can_edit=True)
        self.make_slot(self.plan, self.day, "Copied")
        self.client.force_login(editor)
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.pk
        session.save()
        self.assertEqual(self.post_slot("copy", self.day, self.plan).status_code, 200)
        self.assertEqual(self.post_slot("paste", self.target, self.plan).status_code, 200)
        record = PlannerPasteUndo.objects.get(user=editor, scope=PlannerPasteUndo.GENERAL)
        self.client.force_login(self.coach)
        self.assertEqual(self.undo(record).status_code, 409)
        access.can_edit = False
        access.save(update_fields=["can_edit"])
        self.client.force_login(editor)
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.pk
        session.save()
        self.assertEqual(self.undo(record).status_code, 403)
        self.assertEqual(TrainingSlot.objects.get(plan=self.plan, date=self.target).segments.get().text, "Copied")

    def test_week_undo_is_atomic_if_any_destination_has_changed(self):
        self.make_slot(self.plan, self.day, "Copied")
        original = self.make_slot(self.plan, self.target, "Original")
        other = self.make_slot(self.plan, self.target + timedelta(days=1), "Other original")
        self.assertEqual(self.post_week("copy", self.day).status_code, 200)
        self.assertEqual(self.post_week("paste", self.target).status_code, 200)
        record = self.pending(PlannerPasteUndo.GENERAL)
        other.segments.create(type="CORE", text="Newer edit")
        self.assertEqual(self.undo(record).status_code, 409)
        self.assertEqual(original.segments.get().text, "Copied")
        self.assertEqual(other.segments.get().text, "Newer edit")
        self.assertTrue(PlannerPasteUndo.objects.filter(pk=record.pk).exists())

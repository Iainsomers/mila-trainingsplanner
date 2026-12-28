"""One-step, server-side undo for the coach planners' paste operations."""
from datetime import date
import uuid

from django.contrib.auth import get_user_model

from core.models import PlannerPasteUndo, TrainingPlan, TrainingSlot, TrainingSegment
from core.views.common import _active_coach_user, _active_coach_can_edit, _can_edit_coach_owner, _is_coach_user


SLOT_FIELDS = (
    "source", "running_zero_zone", "watch_loads", "watch_main_reps", "watch_plan_snapshot",
    "watch_training_snapshot", "segment_order", "main_pace_adjustments",
)
SEGMENT_FIELDS = (
    "order", "type", "zone", "special", "t_type", "reps", "distance_m", "duration_s",
    "norm_distance_m", "text", "photo_ids", "watch_alternative_data",
    "standard_strength_program_id", "parse_ok", "parse_message", "parsed_at",
)


def can_undo_paste(request, scope, plan, athlete):
    if scope not in {PlannerPasteUndo.GENERAL, PlannerPasteUndo.INDIVIDUAL} or plan is None:
        return False
    if not _is_coach_user(request.user) or not _active_coach_can_edit(request):
        return False
    if plan.owner_id is not None and not _can_edit_coach_owner(request, plan.owner_id):
        return False
    if scope == PlannerPasteUndo.GENERAL:
        return athlete is None and plan.plan_kind == TrainingPlan.PLAN_KIND_TRAINER
    if scope == PlannerPasteUndo.INDIVIDUAL:
        owner_id = _active_coach_user(request).pk
        return bool(athlete and athlete.owner_id == owner_id == plan.owner_id and plan.name.startswith("Flex Planner"))
    return False


def latest_paste_undo(request, scope, plan=None):
    if not _is_coach_user(request.user):
        return None
    query = PlannerPasteUndo.objects.filter(user=request.user, scope=scope).select_related("plan", "athlete")
    if plan is not None:
        query = query.filter(plan=plan)
    undo = query.first()
    return undo if undo and can_undo_paste(request, scope, undo.plan, undo.athlete) else None


def _locked_slots(plan, athlete):
    return TrainingSlot.objects.select_for_update().filter(plan=plan, athlete=athlete)


def _snapshot(slot):
    if slot is None:
        return None
    segments = list(slot.segments.select_for_update().order_by("order", "id").values("id", *SEGMENT_FIELDS))
    for segment in segments:
        if segment["parsed_at"] is not None:
            segment["parsed_at"] = segment["parsed_at"].isoformat()
    return {
        "id": slot.pk,
        "updated_at": slot.updated_at.isoformat(),
        "fields": {field: getattr(slot, field) for field in SLOT_FIELDS},
        "segments": segments,
        "athletes": list(slot.athletes.order_by("pk").values_list("pk", flat=True)),
        "groups": list(slot.groups.order_by("pk").values_list("pk", flat=True)),
        "logs": list(slot.logs.order_by("pk").values_list("pk", flat=True)),
    }


class PasteUndoRecorder:
    """Used within the paste transaction, prior to modifying each destination."""

    def __init__(self, request, scope, plan, athlete=None):
        self.request = request
        self.scope = scope
        self.plan = plan
        self.athlete = athlete
        self.before = {}
        self.enabled = can_undo_paste(request, scope, plan, athlete)
        if self.enabled:
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            TrainingPlan.objects.select_for_update().get(pk=plan.pk)

    def remember(self, day, slot_index):
        if self.enabled:
            key = f"{day.isoformat()}/{slot_index}"
            slot = _locked_slots(self.plan, self.athlete).filter(date=day, slot_index=slot_index).first()
            self.before[key] = _snapshot(slot)

    def finish(self):
        if not self.before:
            return
        after = _snapshots(self.plan, self.athlete, self.before)
        PlannerPasteUndo.objects.update_or_create(
            user=self.request.user, scope=self.scope,
            defaults={"plan": self.plan, "athlete": self.athlete, "token": uuid.uuid4(),
                      "before": self.before, "after": after},
        )


def _snapshots(plan, athlete, keys):
    result = {}
    for key in keys:
        day, index = key.split("/")
        slot = _locked_slots(plan, athlete).filter(date=date.fromisoformat(day), slot_index=int(index)).first()
        result[key] = _snapshot(slot)
    return result


def restore_paste(undo):
    """Restore all destinations together only if they still match the paste."""
    TrainingPlan.objects.select_for_update().get(pk=undo.plan_id)
    current = _snapshots(undo.plan, undo.athlete, undo.before)
    if current != undo.after:
        return False
    for key, original in undo.before.items():
        state = current[key]
        if state is None:
            continue
        slot = TrainingSlot.objects.get(pk=state["id"])
        if original is None:
            slot.delete()
            continue
        slot.segments.all().delete()
        TrainingSegment.objects.bulk_create([
            TrainingSegment(slot=slot, **{field: segment[field] for field in SEGMENT_FIELDS})
            for segment in original["segments"]
        ])
        for field in SLOT_FIELDS:
            setattr(slot, field, original["fields"][field])
        slot.save(update_fields=[*SLOT_FIELDS, "updated_at"])
    undo.delete()
    return True

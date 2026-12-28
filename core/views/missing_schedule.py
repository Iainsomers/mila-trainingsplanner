from calendar import monthrange
from collections import defaultdict
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from core.access import is_coach_tools_only_user
from core.models import (
    Athlete, AthleteBasePlanningBlock, AthleteBasePlanningSlot, CoachSettings,
    MissingScheduleAcknowledgement, TrainingPlan, TrainingSlot,
)
from core.views.calendar import (
    _athlete_plan_for_day, _base_planning_slot_for_day, _calendar_race_slots,
    _is_flex_planner_plan, _slot_has_race, _slot_is_visually_empty, _virtual_slot_from_base_training,
)
from core.views.common import _active_coach_user, _coach_view_owner_ids, _is_coach_user


def athletes_without_schedule(coach, athletes, start, days):
    """Check effective future AM/PM slots without creating or changing plans."""
    if not athletes:
        return []
    athlete_ids = [athlete.pk for athlete in athletes]
    end = start + timedelta(days=days)
    blocks = defaultdict(list)
    base_plan_ids = defaultdict(set)
    base_slots = AthleteBasePlanningSlot.objects.order_by("weekday", "slot_index")
    for block in AthleteBasePlanningBlock.objects.filter(
        athlete_id__in=athlete_ids, planning_kind=AthleteBasePlanningBlock.KIND_BASE,
    ).prefetch_related(Prefetch("slots", queryset=base_slots, to_attr="_prefetched_base_slots")).order_by(
        "athlete_id", "sort_order", "start_month", "start_day", "id",
    ):
        blocks[block.athlete_id].append(block)
        for slot in block._prefetched_base_slots:
            if slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and slot.trainer_plan_id:
                base_plan_ids[block.athlete_id].add(slot.trainer_plan_id)

    assigned_plan_ids = set().union(*base_plan_ids.values())
    plans = list(TrainingPlan.objects.filter(Q(owner=coach) | Q(pk__in=assigned_plan_ids)).exclude(
        plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS,
    ).order_by("name", "id"))
    sources = [plan for plan in plans if not _is_flex_planner_plan(plan)]
    flex = next((plan for plan in sorted(plans, key=lambda plan: plan.pk)
                 if plan.owner_id == coach.pk and _is_flex_planner_plan(plan)), None)
    targets = {plan.pk: plan.targeted_athlete_ids() for plan in sources if plan.owner_id == coach.pk}
    lookup = {}
    personal_plans = defaultdict(set)
    for slot in TrainingSlot.objects.filter(
        plan__in=plans, date__gte=start, date__lt=end, slot_index__in=(1, 2),
    ).filter(Q(athlete_id__in=athlete_ids) | Q(athlete__isnull=True)).prefetch_related("segments"):
        lookup[slot.plan_id, slot.athlete_id, slot.date, slot.slot_index] = slot
        if slot.athlete_id and not _slot_is_visually_empty(slot):
            personal_plans[slot.athlete_id, slot.date].add(slot.plan_id)
    races = _calendar_race_slots(athlete_ids, start, end)

    def has_schedule(athlete, day):
        if races.get((athlete.pk, day)):
            return True
        overrides = personal_plans[athlete.pk, day]
        assigned = base_plan_ids[athlete.pk]
        candidates = [plan for plan in sources if plan.pk in overrides and
                      (plan.owner_id == coach.pk or plan.pk in assigned)]
        regular = [plan for plan in sources if athlete.pk in targets.get(plan.pk, set())]
        day_plan = next(iter(candidates), None) or _athlete_plan_for_day(regular, day)
        for index in (1, 2):
            direct = (lookup.get((day_plan.pk, athlete.pk, day, index)) or lookup.get(
                (day_plan.pk, None, day, index),
            )) if day_plan else None
            if flex:
                override = lookup.get((flex.pk, athlete.pk, day, index))
                if override is not None:
                    if not _slot_is_visually_empty(override) or _slot_has_race(direct):
                        return True
                    continue
            personal = lookup.get((day_plan.pk, athlete.pk, day, index)) if day_plan else None
            if personal is not None:
                if not _slot_is_visually_empty(personal):
                    return True
                continue
            base = _base_planning_slot_for_day(blocks, athlete.pk, day, index)
            if base and base.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                slot = _virtual_slot_from_base_training(base.training_text, base.running_zero_zone)
            elif base and base.mode == AthleteBasePlanningSlot.MODE_TRAINER and base.trainer_plan_id:
                slot = lookup.get((base.trainer_plan_id, athlete.pk, day, index)) or lookup.get(
                    (base.trainer_plan_id, None, day, index),
                )
            elif base and base.mode == AthleteBasePlanningSlot.MODE_REST:
                slot = direct if _slot_has_race(direct) else None
            else:
                slot = direct
            if not _slot_is_visually_empty(slot):
                return True
        return False

    return [athlete for athlete in athletes if not any(
        has_schedule(athlete, start + timedelta(days=offset)) for offset in range(days)
    )]


def next_month(day):
    year = day.year + (day.month == 12)
    month = day.month % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, monthrange(year, month)[1]))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def missing_schedule_view(request):
    viewer = request.user
    if not _is_coach_user(viewer) or is_coach_tools_only_user(viewer):
        return JsonResponse({"error": "Forbidden"}, status=403)
    coach = _active_coach_user(request)
    # Bind requests to the page's coach so that a second tab switching View as
    # cannot redirect an acknowledgement to another coach's reminder.
    raw_owner = request.GET.get("coach")
    if raw_owner is not None:
        if not raw_owner.isdecimal() or len(raw_owner) > 18:
            return JsonResponse({"error": "Invalid coach."}, status=400)
        owner_id = int(raw_owner)
        allowed_ids = _coach_view_owner_ids(viewer) if viewer.is_staff or viewer.is_superuser else [viewer.pk]
        if owner_id not in allowed_ids:
            return JsonResponse({"error": "Forbidden"}, status=403)
        coach = get_user_model().objects.get(pk=owner_id)
    today = timezone.localdate()
    athletes = Athlete.objects.filter(owner=coach).order_by("name", "pk")
    if coach.pk != viewer.pk:
        athletes = athletes.filter(is_private=False)
    if request.method == "POST":
        action = request.POST.get("action")
        athlete_id = request.POST.get("athlete", "")
        if action not in {"noted", "month_off"} or not athlete_id.isdecimal() or len(athlete_id) > 18:
            return JsonResponse({"error": "Invalid acknowledgement."}, status=400)
        if request.POST.get("day") != today.isoformat():
            return JsonResponse({"error": "The day has changed. Please refresh the reminder."}, status=409)
        athlete = athletes.filter(pk=int(athlete_id)).first()
        if not athlete:
            return JsonResponse({"error": "Athlete not found."}, status=404)
        until = next_month(today) if action == "month_off" else today + timedelta(days=1)
        with transaction.atomic():
            acknowledgement, _ = MissingScheduleAcknowledgement.objects.select_for_update().get_or_create(
                coach=coach, athlete=athlete, defaults={"suppressed_until": until},
            )
            if acknowledgement.suppressed_until < until:
                acknowledgement.suppressed_until = until
                acknowledgement.save(update_fields=["suppressed_until"])
        return JsonResponse({"ok": True})

    days = CoachSettings.objects.filter(user=coach).values_list("missing_schedule_days", flat=True).first() or 1
    if days not in dict(CoachSettings.MISSING_SCHEDULE_CHOICES):
        days = 1
    suppressed = MissingScheduleAcknowledgement.objects.filter(
        coach=coach, suppressed_until__gt=today,
    ).values_list("athlete_id", flat=True)
    missing = athletes_without_schedule(coach, list(athletes.exclude(pk__in=suppressed)), today + timedelta(days=1), days)
    return JsonResponse({"day": today.isoformat(), "athletes": [{"id": athlete.pk, "name": athlete.name} for athlete in missing]})

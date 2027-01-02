from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import json
import re
from uuid import UUID, uuid4

from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse, QueryDict
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.html import escape
from django.utils import timezone
from django.db import transaction
from django.db.models import Q, Prefetch
from django.core.cache import cache
from django.contrib.auth.decorators import login_required

from core.alternative import (compact_alternative_work_zone, display_measured_alternative,
                              split_alternative_segments, watch_alternative_blocks, zone_durations)
from core.access import evaluation_visibility_for_request

from core.garmin_attribution import fit_garmin_label, garmin_label
from core.models import (
    AthleteDayCheck,
    EvaluationReaction,
    EvaluationLactateLog,
    AthleteDayComment,
    TrainingSlot,
    TrainingSegment,
    TrainingPlan,
    GarminActivity,
    GarminActivitySummary,
    Athlete,
    Group,
    AthleteBasePlanningBlock,
    AthleteBasePlanningSlot,
    PlanWeekPhase,
    AthleteWeekPhaseOverride,
    AthleteWeekReport,
    AthleteDailyVital,
    OuraConnection,
    CoachAccess,
    CoachSettings,
    RaceEntry,
    RaceAttendance,
    StandardStrengthProgram,
    YearPlannerEntry,
    YearPlannerWhereabout,
)
from core.planner_undo import latest_paste_undo
from core.stats import active_pause_distance_m, base_week_stats, athlete_week_stats, group_week_stats, STATS_VERSION_KEY
from core.parser import implicit_timed_set_seconds, parse_segment_text
from core.training_text import display_long_durations, display_pause_times, split_main_segments
from core.wucd import apply_auto_wucd_texts
from core.zone_adjustments import ZONES, offsets_for_day
from .common import (
    _calendar_display_mode,
    _get_selected_plan,
    _get_selected_athlete_from_request,
    _format_km,
    _pct,
    _parse_int,
    _apply_parse_to_segment,
    _compute_norm_distance_m,
    _active_coach_user,
    _active_coach_can_edit,
    _can_edit_coach_owner,
    _is_coach_user,
    _live_shared_trainer_plans_for_request,
)
from core.watch_processing import save_processed_main_reps
from .athlete_identity import _athlete_for_user, _is_ayc_coach_user

from core.views.slots import (
    _expand_repeated_core_set_parts,
    _core_zone_range_parts,
    _core_t_range_parts,
    _parse_core_segment_text,
)


WHEREABOUT_DOT_COLORS = {
    "camp": "#2e7d5b",
    "travel": "#9ccc65",
    "test": "#8a4f7d",
    "championship": "#d32f2f",
    "diamond_l": "#e6a8c2",
    "race_gold": "#c99a00",
    "race_silver": "#9e9e9e",
    "race_bronze": "#a66a3f",
    "race_other": "#ef6c00",
    "expermeetings": "#1976d2",
    "medical": "#f2c200",
    "brinec": "#ef6c00",
    "other": "#34495e",
}


def _whereabout_dots(owner, athlete_ids, start, end):
    """Return distinct whereabouts types per athlete/day for planner markers."""
    athlete_ids = {int(value) for value in (athlete_ids or []) if value}
    if not owner or not athlete_ids:
        return {}
    # Athlete-calendar dots represent athlete-specific whereabouts only.
    # Coach and basis-plan rows have no athlete_id and must not fan out to
    # every athlete selected in Flex Planner (or the single AYC athlete).
    ranges = YearPlannerWhereabout.objects.filter(
        owner=owner,
        athlete_id__in=athlete_ids,
        start_date__lt=end,
        end_date__gte=start,
    ).only(
        "athlete_id", "start_date", "end_date", "whereabouts_type"
    )
    values = {}
    for item in ranges:
        first = max(start, item.start_date)
        last = min(end - timedelta(days=1), item.end_date)
        target_ids = [item.athlete_id]
        for athlete_id in target_ids:
            for day_offset in range((last - first).days + 1):
                key = (athlete_id, first + timedelta(days=day_offset))
                values.setdefault(key, set()).add(item.whereabouts_type)
    color_order = {kind: index for index, kind in enumerate(WHEREABOUT_DOT_COLORS)}
    return {
        key: [
            {"type": kind, "color": WHEREABOUT_DOT_COLORS[kind]}
            for kind in sorted(
                (kind for kind in kinds if kind in WHEREABOUT_DOT_COLORS),
                key=color_order.__getitem__,
            )
        ]
        for key, kinds in values.items()
    }


def _athlete_plan_for_day(athlete_plans, day):
    for plan in athlete_plans or []:
        if plan.start_date and plan.start_date > day:
            continue
        if plan.end_date and plan.end_date < day:
            continue
        return plan
    return None


def _request_and_user(user_or_request):
    if hasattr(user_or_request, "user"):
        return user_or_request, user_or_request.user
    return None, user_or_request


def _shared_owner_ids(user):
    if not user.is_authenticated:
        return []
    return list(CoachAccess.objects.filter(grantee=user).values_list("owner_id", flat=True))


def _filter_owned(qs, user_or_request):
    request, user = _request_and_user(user_or_request)
    if request:
        active_owner = _active_coach_user(request)
        qs = qs.filter(owner=active_owner)
        if active_owner.id != user.id and any(f.name == "is_private" for f in qs.model._meta.fields):
            qs = qs.filter(is_private=False)
        return qs.distinct()
    if user.is_superuser:
        return qs
    return qs.filter(owner=user)


def _filter_accessible(qs, user_or_request):
    request, user = _request_and_user(user_or_request)
    if request:
        return _filter_owned(qs, request)

    if user.is_superuser:
        return qs

    model = getattr(qs, "model", None)
    shared_owner_ids = _shared_owner_ids(user)

    if model is TrainingPlan:
        return qs.filter(
            Q(owner=user) |
            Q(owner_id__in=shared_owner_ids, is_private=False)
        ).distinct()

    if model is Athlete:
        return qs.filter(
            Q(owner=user) |
            Q(owner_id__in=shared_owner_ids, is_private=False)
        ).distinct()

    return _filter_owned(qs, user)


@login_required
def calendar_test(request):
    slots = TrainingSlot.objects.order_by("date", "slot_index", "athlete_id")
    lines = []
    for s in slots:
        who = f" athlete={s.athlete_id}" if s.athlete_id else ""
        lines.append(f"{s.date} slot {s.slot_index}{who}: {escape(s.core_text())}")
    return HttpResponse("<br>".join(lines) or "no slots")


def _build_effective_slot_maps(slot_qs):
    base_map = {}
    override_map = {}

    for s in slot_qs:
        key = (s.date, s.slot_index)
        if s.athlete_id:
            override_map[key] = s
        else:
            base_map[key] = s

    slot_map = dict(base_map)
    slot_map.update(override_map)
    has_fix_keys = set(override_map.keys())
    return slot_map, has_fix_keys



def _slot_is_visually_empty(slot) -> bool:
    if not slot:
        return True
    try:
        return not slot.segments.exists()
    except Exception:
        return False


def _visible_year_slot(slot_map, has_fix_keys, key):
    slot = slot_map.get(key)
    if key in has_fix_keys and _slot_is_visually_empty(slot):
        return None
    return slot


def _slot_is_off_only(slot):
    """Off is a scheduled rest, so only evaluation logic should skip it."""
    if not slot:
        return False
    found = False
    for segment in slot.segments.all():
        if (getattr(segment, "photo_ids", None) or getattr(segment, "standard_strength_program_id", None)
                or getattr(segment, "standard_strength_program", None) or getattr(segment, "special", "")):
            return False
        text = (segment.text or "").strip()
        if text:
            if text.casefold() != "off":
                return False
            found = True
    return found


def _slot_evaluation_training_text(slot):
    if not slot:
        return ''
    return '\n'.join(str(getattr(segment,'display_text',None) or segment.text or '').strip()
                     for segment in slot.segments.all()
                     if getattr(segment,'display_text',None) or segment.text)


def _slot_watch_plan_text(slot) -> str:
    if not slot:
        return ""
    try:
        segment_source = slot.segments.all()
        if hasattr(segment_source, "order_by"):
            segment_source = segment_source.order_by("order", "id")
        segments = list(segment_source)
    except Exception:
        segment_source = getattr(slot, "segments", []) or []
        try:
            if hasattr(segment_source, "all"):
                segment_source = segment_source.all()
            segments = list(segment_source)
        except Exception:
            segments = []
    watch_parts = []
    all_parts = []
    for seg in segments:
        text = str(getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        all_parts.append(text)
        seg_type = str(getattr(seg, "type", "") or "").upper()
        if seg_type in {"WU", "CORE", "CORE2", "CD"}:
            watch_parts.append(text)
    return " // ".join(watch_parts or all_parts)


def _slot_modal_prefill_texts(slot):
    fields = {
        "wu_text": "",
        "mob_text": "",
        "sprint_text": "",
        "core_text": "",
        "core2_text": "",
        "alt_text": "",
        "cd_text": "",
    }
    if not slot:
        return fields
    try:
        segments = list(slot.segments.all())
    except Exception:
        segments = list(getattr(slot, "segments", []) or [])

    type_to_field = {
        "WU": "wu_text",
        "MOB": "mob_text",
        "SPR": "sprint_text",
        "CORE": "core_text",
        "CORE2": "core2_text",
        "ALT": "alt_text",
        "CD": "cd_text",
    }
    collected = {key: [] for key in fields}
    for seg in segments:
        seg_type = str(getattr(seg, "type", "") or "").upper()
        field = type_to_field.get(seg_type)
        text = str(getattr(seg, "text", "") or "").strip()
        if field and text:
            collected[field].append(text)
    for field, parts in collected.items():
        fields[field] = " // ".join(parts)
    return fields


def _model_f_plan_template(slot):
    if not slot:
        return ""
    if isinstance(slot.watch_plan_snapshot, dict):
        from types import SimpleNamespace
        slot = _VirtualSlot([SimpleNamespace(**segment) for segment in slot.watch_plan_snapshot.get("segments", [])])
    elif slot.source != "planned":
        return ""
    fields = _slot_modal_prefill_texts(slot)
    from core.garmin_f import MAIN_FIELDS

    if _slot_has_race(slot):
        return ""
    if fields["alt_text"] and not (fields["core_text"] or fields["sprint_text"]):
        return json.dumps({"alt": split_alternative_segments(fields["alt_text"])})
    if not (fields["core_text"] or fields["sprint_text"]) or fields["alt_text"]:
        return ""
    main = fields["core_text"].split(" // ")
    if len(main) > len(MAIN_FIELDS):
        return ""
    template = {
        "wu": fields["wu_text"], "cd": fields["cd_text"],
        **{key: main[i] if i < len(main) else "" for i, key in enumerate(MAIN_FIELDS[:max(3, len(main))])},
    }
    if fields["sprint_text"]:
        template["sprint"] = fields["sprint_text"]
    return json.dumps(template)


def _slot_has_race(slot) -> bool:
    if not slot:
        return False
    try:
        for seg in slot.segments.all():
            special = (getattr(seg, "special", "") or "").upper()
            text = (getattr(seg, "text", "") or "").lower()
            if special in {"RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING"} or "race" in text:
                return True
    except Exception:
        return False
    return False

def _km_str_with_small(meters) -> str:
    try:
        m = float(meters or 0)
    except Exception:
        m = 0.0
    if 0 < m < 50:
        return "<0.1"
    return _format_km(m)


def _to_week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


# -----------------------------
# BASE week phase (plan)
# -----------------------------
@login_required
def week_phase_set(request, y: int, m: int, d: int):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    plan_id = request.GET.get("plan")
    if not plan_id:
        return HttpResponseBadRequest("Missing plan")

    try:
        plan = _filter_accessible(TrainingPlan.objects.all(), request).get(id=int(plan_id))
    except Exception:
        return HttpResponseBadRequest("Invalid plan")

    try:
        raw_date = date(int(y), int(m), int(d))
    except Exception:
        return HttpResponseBadRequest("Invalid date")

    if hasattr(plan, "week_phases_enabled") and not bool(plan.week_phases_enabled):
        return HttpResponseBadRequest("Week phases disabled for this plan")

    week_start = _to_week_start(raw_date)

    phase = (request.POST.get("phase") or "").strip()
    allowed = {"", "recovery", "aerobe", "specific", "intense", "taper"}
    if phase not in allowed:
        return HttpResponseBadRequest("Invalid phase")

    if phase == "":
        PlanWeekPhase.objects.filter(plan=plan, week_start=week_start).delete()
    else:
        PlanWeekPhase.objects.update_or_create(
            plan=plan,
            week_start=week_start,
            defaults={"phase": phase},
        )

    return HttpResponse("", status=204)


# -----------------------------
# OVERRIDE week phase (athlete)
# -----------------------------
@login_required
def athlete_week_phase_set(request, y: int, m: int, d: int):
    """
    POST /athlete-week-phase/YYYY/MM/DD/?plan=<id>&athlete=<id>
    body: phase = "" | recovery | aerobe | specific | intense | taper

    phase=="" => delete override => fallback to plan phase
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    plan_id = request.GET.get("plan")
    athlete_id = request.GET.get("athlete")
    if not plan_id or not athlete_id:
        return HttpResponseBadRequest("Missing plan/athlete")

    try:
        plan = _filter_accessible(TrainingPlan.objects.all(), request).get(id=int(plan_id))
    except Exception:
        return HttpResponseBadRequest("Invalid plan")

    try:
        athlete = Athlete.objects.get(id=int(athlete_id))
    except Exception:
        return HttpResponseBadRequest("Invalid athlete")

    try:
        raw_date = date(int(y), int(m), int(d))
    except Exception:
        return HttpResponseBadRequest("Invalid date")

    if hasattr(plan, "week_phases_enabled") and not bool(plan.week_phases_enabled):
        return HttpResponseBadRequest("Week phases disabled for this plan")

    week_start = _to_week_start(raw_date)

    ids = plan.targeted_athlete_ids() if plan else set()
    if athlete.id not in ids and not _is_flex_planner_plan(plan):
        return HttpResponseBadRequest("Athlete not targeted by this plan")

    phase = (request.POST.get("phase") or "").strip()
    allowed = {"", "recovery", "aerobe", "specific", "intense", "taper"}
    if phase not in allowed:
        return HttpResponseBadRequest("Invalid phase")

    if phase == "":
        AthleteWeekPhaseOverride.objects.filter(plan=plan, athlete=athlete, week_start=week_start).delete()
    else:
        AthleteWeekPhaseOverride.objects.update_or_create(
            plan=plan,
            athlete=athlete,
            week_start=week_start,
            defaults={"phase": phase},
        )

    return HttpResponse("", status=204)


@login_required
def calendar_view(request):
    coach_settings, _ = CoachSettings.objects.get_or_create(user=_active_coach_user(request))
    plans = (
        _filter_accessible(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request)
        .exclude(name__startswith="Flex Planner")
        .exclude(plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
    )

    selected_plan = None
    plan_id = request.GET.get("plan")
    if plan_id:
        try:
            selected_plan = _filter_accessible(TrainingPlan.objects.all(), request).get(id=int(plan_id))
        except Exception:
            selected_plan = None
    else:
        fallback_plan = _get_selected_plan(request)
        if fallback_plan and _filter_accessible(TrainingPlan.objects.filter(id=fallback_plan.id), request).exists():
            selected_plan = fallback_plan
        else:
            selected_plan = plans.first()

    if selected_plan and getattr(selected_plan, "plan_kind", "") == TrainingPlan.PLAN_KIND_TRAINER:
        return redirect("trainer_planning_detail", plan_id=selected_plan.id)

    selected_athlete = _get_selected_athlete_from_request(request)
    if selected_athlete and not _filter_accessible(Athlete.objects.filter(id=selected_athlete.id), request).exists():
        selected_athlete = None

    split_running_zones = (CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
                           if request.user.is_staff or request.user.is_superuser else bool(selected_athlete and selected_athlete.split_z0_z1))
    if selected_athlete:
        selected_athlete.display_split_z0_z1 = split_running_zones
    plan_athletes = []
    if selected_plan:
        ids = set(selected_plan.targeted_athlete_ids())
        ids |= set(
            TrainingSlot.objects
            .filter(plan=selected_plan, athlete__isnull=False)
            .values_list("athlete_id", flat=True)
        )
        ids.discard(None)
        plan_athletes = list(_filter_accessible(Athlete.objects.filter(id__in=ids).order_by("name"), request))
        if selected_athlete and selected_athlete.id not in ids:
            return redirect(f"/calendar/?plan={selected_plan.id}")

    # window
    if selected_plan and selected_plan.start_date:
        start = selected_plan.start_date - timedelta(days=selected_plan.start_date.weekday())
    else:
        today = date.today()
        start = today - timedelta(days=today.weekday())

    if selected_plan and selected_plan.end_date:
        end_inclusive = selected_plan.end_date + timedelta(days=(6 - selected_plan.end_date.weekday()))
        end = end_inclusive + timedelta(days=1)
        weeks = ((end - start).days // 7)
        if weeks < 1:
            weeks = 1
    else:
        weeks = 8
        end = start + timedelta(days=7 * weeks)

    if selected_plan:
        slot_q = TrainingSlot.objects.filter(date__gte=start, date__lt=end, plan=selected_plan)
        if selected_athlete:
            slot_q = slot_q.filter(Q(athlete__isnull=True) | Q(athlete=selected_athlete))
        else:
            slot_q = slot_q.filter(athlete__isnull=True)
    else:
        slot_q = TrainingSlot.objects.none()

    slot_q = slot_q.prefetch_related("segments")
    slot_map, has_fix_keys = _build_effective_slot_maps(slot_q)

    week_starts = [start + timedelta(days=7 * i) for i in range(weeks)]

    base_phase_by_week = {}
    if selected_plan:
        for obj in PlanWeekPhase.objects.filter(plan=selected_plan, week_start__in=week_starts):
            base_phase_by_week[obj.week_start] = (obj.phase or "")

    athlete_phase_by_week = {}
    if selected_plan and selected_athlete:
        for obj in AthleteWeekPhaseOverride.objects.filter(plan=selected_plan, athlete=selected_athlete, week_start__in=week_starts):
            athlete_phase_by_week[obj.week_start] = (obj.phase or "")

    phase_label = {
        "": "",
        "recovery": "Recovery",
        "aerobe": "Aerobe",
        "specific": "Specific",
        "intense": "Intense",
        "racing": "Racing",
        "taper": "Taper",
    }

    week_rows = []
    d = start
    for _ in range(weeks):
        week_start = d
        week_end = d + timedelta(days=6)
        days = [week_start + timedelta(days=i) for i in range(7)]

        cells1, cells2 = [], []
        for day in days:
            k1 = (day, 1)
            k2 = (day, 2)
            cells1.append({"day": day, "slot": slot_map.get(k1), "is_override": (k1 in has_fix_keys)})
            cells2.append({"day": day, "slot": slot_map.get(k2), "is_override": (k2 in has_fix_keys)})

        z_m = {str(i): 0.0 for i in range(0, 7)}
        z_time_s = {str(i): 0.0 for i in range(0, 7)}
        race_m = 0.0
        race_time_s = 0.0
        t_m = {
            "10000": 0.0,
            "5000": 0.0,
            "3000": 0.0,
            "1500": 0.0,
            "1000": 0.0,
            "800": 0.0,
            "600": 0.0,
            "TM": 0.0,
            "THM": 0.0,
            "T4": 0.0,
        }

        alt_z1_min = 0
        alt_z2_min = 0
        alt_z3_min = 0

        if selected_plan:
            if selected_athlete:
                st = athlete_week_stats(
                    selected_plan,
                    selected_athlete,
                    week_start,
                    selected_athlete.pause_mode or coach_settings.pause_mode,
                )
            elif plan_athletes:
                st = group_week_stats(selected_plan, plan_athletes, week_start, coach_settings.pause_mode)
            else:
                st = base_week_stats(selected_plan, week_start, coach_settings.pause_mode)

            zones = st.get("zones") or {}
            race = st.get("race") or {"distance_m": 0, "duration_s": 0}
            t_totals = st.get("t_totals") or {}

            alt = st.get("alt_zones") or {}
            alt_z1_min = float(alt.get("1", {}).get("duration_s", 0) or 0) / 60.0
            alt_z2_min = float(alt.get("2", {}).get("duration_s", 0) or 0) / 60.0
            alt_z3_min = float(alt.get("3", {}).get("duration_s", 0) or 0) / 60.0

            for z in ("0", "1", "2", "3", "4", "5", "6"):
                vals = zones.get(z) or {"distance_m": 0, "duration_s": 0}
                z_m[z] = float(vals.get("distance_m") or 0)
                z_time_s[z] = float(vals.get("duration_s") or 0)

            race_m = float(race.get("distance_m") or 0)
            race_time_s = float(race.get("duration_s") or 0)

            for t in ("10000", "5000", "3000", "1500", "1000", "800", "600", "TM", "THM", "T4"):
                vals = t_totals.get(t) or {"distance_m": 0, "duration_s": 0}
                t_m[t] = float(vals.get("distance_m") or 0)

        if not split_running_zones:
            z_m["1"] += z_m["0"]
            z_time_s["1"] += z_time_s["0"]
            z_m["0"] = z_time_s["0"] = 0
        tot_m = sum(z_m.values()) + race_m
        total_time_s = sum(z_time_s.values()) + race_time_s

        def _fmt_min(t_s: float) -> str:
            return f"{int(round(float(t_s) / 60.0))}'"

        sum_pct_tooltip = (
            (f"Z0: {_fmt_min(z_time_s['0'])}/{_pct(z_time_s['0'], total_time_s)}\n" if z_time_s["0"] else "") +
            f"Z1: {_fmt_min(z_time_s['1'])}/{_pct(z_time_s['1'], total_time_s)}\n"
            f"Z2: {_fmt_min(z_time_s['2'])}/{_pct(z_time_s['2'], total_time_s)}\n"
            f"Z3: {_fmt_min(z_time_s['3'])}/{_pct(z_time_s['3'], total_time_s)}\n"
            f"Z4: {_fmt_min(z_time_s['4'])}/{_pct(z_time_s['4'], total_time_s)}\n"
            f"Z5: {_fmt_min(z_time_s['5'])}/{_pct(z_time_s['5'], total_time_s)}\n"
            f"Z6: {_fmt_min(z_time_s['6'])}/{_pct(z_time_s['6'], total_time_s)}\n"
            f"Race: {_fmt_min(race_time_s)}/{_pct(race_time_s, total_time_s)}"
        )

        has_z = {z: (z_m[z] > 0) for z in ("0", "1", "2", "3", "4", "5", "6")}
        has_race = (race_m > 0)
        has_t = {t: (t_m[t] > 0) for t in ("10000", "5000", "3000", "1500", "1000", "800", "600", "TM", "THM", "T4")}

        base_phase = base_phase_by_week.get(week_start, "")
        athlete_phase = athlete_phase_by_week.get(week_start, "")

        effective_phase = athlete_phase if (selected_athlete and athlete_phase) else base_phase
        is_phase_override = bool(selected_athlete and athlete_phase)

        has_alt = (alt_z1_min > 0 or alt_z2_min > 0 or alt_z3_min > 0)

        week_rows.append({
            "week_start": week_start,
            "week_end": week_end,
            "cells1": cells1,
            "cells2": cells2,
            "week_phase_base": base_phase,
            "week_phase_athlete": athlete_phase,
            "week_phase": effective_phase,
            "week_phase_is_override": is_phase_override,
            "week_phase_label": phase_label.get(effective_phase, ""),
            "sum_tot_km": _format_km(tot_m),
            "sum_z0_km": _km_str_with_small(z_m["0"]),
            "has_z0": has_z["0"],
            "sum_z1_km": _km_str_with_small(z_m["1"]),
            "sum_z2_km": _km_str_with_small(z_m["2"]),
            "sum_z3_km": _km_str_with_small(z_m["3"]),
            "sum_z4_km": _km_str_with_small(z_m["4"]),
            "sum_z5_km": _km_str_with_small(z_m["5"]),
            "sum_z6_km": _km_str_with_small(z_m["6"]),
            "sum_race_km": _km_str_with_small(race_m),
            "sum_t10000_km": _km_str_with_small(t_m["10000"]),
            "sum_t5000_km": _km_str_with_small(t_m["5000"]),
            "sum_t3000_km": _km_str_with_small(t_m["3000"]),
            "sum_t1500_km": _km_str_with_small(t_m["1500"]),
            "sum_t1000_km": _km_str_with_small(t_m["1000"]),
            "sum_t800_km": _km_str_with_small(t_m["800"]),
            "sum_t600_km": _km_str_with_small(t_m["600"]),
            "sum_tm_km": _km_str_with_small(t_m["TM"]),
            "sum_thm_km": _km_str_with_small(t_m["THM"]),
            "sum_t4_km": _km_str_with_small(t_m["T4"]),
            "has_z1": has_z["1"],
            "has_z2": has_z["2"],
            "has_z3": has_z["3"],
            "has_z4": has_z["4"],
            "has_z5": has_z["5"],
            "has_z6": has_z["6"],
            "has_race": has_race,
            "has_t10000": has_t["10000"],
            "has_t5000": has_t["5000"],
            "has_t3000": has_t["3000"],
            "has_t1500": has_t["1500"],
            "has_t1000": has_t["1000"],
            "has_t800": has_t["800"],
            "has_t600": has_t["600"],
            "has_tm": has_t["TM"],
            "has_thm": has_t["THM"],
            "has_t4": has_t["T4"],
            "alt_z1_min": alt_z1_min,
            "alt_z2_min": alt_z2_min,
            "alt_z3_min": alt_z3_min,
            "has_alt": has_alt,
            "sum_pct_tooltip": sum_pct_tooltip,
        })

        d += timedelta(days=7)

    week_phases_enabled = bool(getattr(selected_plan, "week_phases_enabled", False)) if selected_plan else False
    weekcolors_enabled = True
    show_all_zones = True
    show_t_totals = bool(request.session.get("show_t_totals", getattr(coach_settings, "show_t_totals", True)))
    show_all_t_totals = bool(request.session.get("show_all_t_totals", getattr(coach_settings, "show_all_t_totals", True)))

    return render(
        request,
        "core/calendar.html",
        {
            "week_rows": week_rows,
            "display_mode": _calendar_display_mode(request),
            "plans": plans,
            "selected_plan": selected_plan,
            "plan_athletes": plan_athletes,
            "selected_athlete": selected_athlete,
            "zones_times_rows": _build_zones_times_rows(selected_athlete),
            "show_all_zones": show_all_zones,
            "show_t_totals": show_t_totals,
            "show_all_t_totals": show_all_t_totals,
            "has_week_clipboard": bool(request.session.get("week_clipboard")),
            "week_phases_enabled": week_phases_enabled,
            "weekcolors_enabled": weekcolors_enabled,
        },
    )




def _is_flex_planner_plan(plan) -> bool:
    name = (getattr(plan, "name", "") or "").strip()
    return bool(plan and name.startswith("Flex Planner"))


def _flex_planner_plan_name(user) -> str:
    user_id = getattr(user, "id", None) or getattr(user, "pk", None) or "unknown"
    return f"Flex Planner {user_id}"


def _get_or_create_flex_planner_plan(user, start: date, end: date):
    if not user or not getattr(user, "is_authenticated", False):
        return None

    fields = {field.name for field in TrainingPlan._meta.get_fields()}
    qs = TrainingPlan.objects.filter(name__startswith="Flex Planner")
    if "owner" in fields:
        qs = qs.filter(owner=user)

    plan = qs.order_by("id").first()
    if not plan:
        kwargs = {"name": _flex_planner_plan_name(user)}
        if "owner" in fields:
            kwargs["owner"] = user
        if "description" in fields:
            kwargs["description"] = "Automatically created fallback plan for Flex Planner cells without a regular plan."
        if "start_date" in fields:
            kwargs["start_date"] = start
        if "end_date" in fields:
            kwargs["end_date"] = end - timedelta(days=1)
        if "is_active" in fields:
            kwargs["is_active"] = True
        if "is_private" in fields:
            kwargs["is_private"] = True
        if "week_phases_enabled" in fields:
            kwargs["week_phases_enabled"] = True
        plan = TrainingPlan.objects.create(**kwargs)
    else:
        changed = []
        if "start_date" in fields and (not plan.start_date or plan.start_date > start):
            plan.start_date = start
            changed.append("start_date")
        if "end_date" in fields:
            target_end = end - timedelta(days=1)
            if not plan.end_date or plan.end_date < target_end:
                plan.end_date = target_end
                changed.append("end_date")
        if "is_active" in fields and not getattr(plan, "is_active", True):
            plan.is_active = True
            changed.append("is_active")
        if "is_private" in fields and not getattr(plan, "is_private", False):
            plan.is_private = True
            changed.append("is_private")
        if "week_phases_enabled" in fields and not getattr(plan, "week_phases_enabled", False):
            plan.week_phases_enabled = True
            changed.append("week_phases_enabled")
        if changed:
            plan.save(update_fields=changed)

    return plan


def _flex_check_payload(check):
    if not check:
        return None

    status = (getattr(check, "effective_status", None) or getattr(check, "status", "") or "").strip()
    rpe = getattr(check, "rpe", None)
    comment = (getattr(check, "comment", "") or "").strip()

    if not check.has_evaluation:
        return None

    status_done = getattr(AthleteDayCheck, "STATUS_DONE_AS_PLANNED", "done_as_planned")
    status_too_hard = getattr(AthleteDayCheck, "STATUS_TOO_HARD_FAST", "too_hard_fast")
    status_adjusted = getattr(AthleteDayCheck, "STATUS_ADJUSTED_OK", "adjusted_ok")
    status_lighter = getattr(AthleteDayCheck, "STATUS_LIGHTER_SLOWER", "lighter_slower")
    status_not_done = getattr(AthleteDayCheck, "STATUS_NOT_DONE", "not_done")

    visuals = {
        status_done: {"icon": "✓", "label": "Done as planned"},
        status_too_hard: {"icon": "↑", "label": "Too hard/fast"},
        status_adjusted: {"icon": "✓", "label": "Adjusted"},
        status_lighter: {"icon": "↓", "label": "Lighter/slower"},
        status_not_done: {"icon": "✕", "label": "Not done"},
        "done": {"icon": "✓", "label": "Done as planned"},
        "done_as_planned": {"icon": "✓", "label": "Done as planned"},
        "too_hard_fast": {"icon": "↑", "label": "Too hard/fast"},
        "adjusted_ok": {"icon": "✓", "label": "Adjusted"},
        "lighter_slower": {"icon": "↓", "label": "Lighter/slower"},
        "not_done": {"icon": "✕", "label": "Not done"},
    }

    visual = visuals.get(status, {"icon": "✓", "label": status.replace("_", " ").strip().title() if status else "Report"})
    try:
        display = check.get_status_display()
        if display:
            visual = {**visual, "label": display}
    except Exception:
        pass

    return {
        "status": status,
        "icon": visual["icon"],
        "label": visual["label"],
        "rpe": rpe,
        "comment": comment,
        "pain": getattr(check, "pain", "") or "",
        "pain_icon": {
            AthleteDayCheck.PAIN_NONE: "🟢",
            AthleteDayCheck.PAIN_SOME: "🟠",
            AthleteDayCheck.PAIN_SERIOUS: "🔴",
        }.get(getattr(check, "pain", ""), ""),
        "pain_label": {
            AthleteDayCheck.PAIN_NONE: "Fit",
            AthleteDayCheck.PAIN_SOME: "Some issues, pls explain!",
            AthleteDayCheck.PAIN_SERIOUS: "Serious issue, talk to staff!",
        }.get(getattr(check, "pain", ""), ""),
    }


class _VirtualSegmentList:
    def __init__(self, segments):
        self._segments = segments

    def all(self):
        return self._segments

    def exists(self):
        return bool(self._segments)


class _VirtualSegment:
    def __init__(self, text, type="CORE", zone="", special="", t_type="", reps=1, distance_m=None, duration_s=None, norm_distance_m=None, standard_strength_program=None):
        self.text = text or ""
        self.display_text = self.text
        self.type = type
        self.zone = str(zone or "")
        self.special = special or ""
        self.t_type = t_type or ""
        self.reps = reps or 1
        self.distance_m = distance_m
        self.duration_s = duration_s
        self.norm_distance_m = norm_distance_m
        self.standard_strength_program = standard_strength_program


class _VirtualSlot:
    def __init__(self, segments, plan_id=None, source="planned", watch_loads=None, watch_main_reps=None, slot_id=None, segment_order=None):
        self.running_zero_zone = False
        self.segment_order = segment_order or []
        self.segments = _VirtualSegmentList(segments)
        self.plan_id = plan_id
        self.id = slot_id
        self.source = source or "planned"
        self.watch_loads = watch_loads if isinstance(watch_loads, list) else []
        self.watch_main_reps = watch_main_reps if isinstance(watch_main_reps, list) else []

    @property
    def display_segments(self):
        from core.segment_order import ordered_training_segments
        return ordered_training_segments(self.segments.all(), self.segment_order)

    def core_text(self):
        return " // ".join(seg.text for seg in self.segments.all() if seg.type == "CORE" and seg.text)


def _clone_slot_for_display(slot):
    if not slot:
        return None

    try:
        source_segments = list(slot.segments.all())
    except Exception:
        return slot

    segments = []
    for seg in source_segments:
        seg_type = getattr(seg, "type", "") or ""
        seg_text = getattr(seg, "text", "") or ""
        if str(seg_type).upper() == "CORE":
            main_parts = split_main_segments(seg_text)
            if len(main_parts) > 1:
                for main_part in main_parts:
                    clone = _virtual_segment_from_text("CORE", main_part)
                    clone.standard_strength_program = getattr(seg, "standard_strength_program", None)
                    segments.append(clone)
                continue
        clone = _VirtualSegment(
            text=seg_text,
            type=seg_type,
            zone=getattr(seg, "zone", "") or "",
            special=getattr(seg, "special", "") or "",
            t_type=getattr(seg, "t_type", "") or "",
            reps=getattr(seg, "reps", 1) or 1,
            distance_m=getattr(seg, "distance_m", None),
            duration_s=getattr(seg, "duration_s", None),
            norm_distance_m=getattr(seg, "norm_distance_m", None),
            standard_strength_program=getattr(seg, "standard_strength_program", None),
        )
        clone.display_text = getattr(seg, "display_text", clone.text) or clone.text
        clone.watch_alternative_data = getattr(seg, "watch_alternative_data", {})
        clone.photo_ids = list(getattr(seg, "photo_ids", []) or [])
        clone.photo_items = getattr(seg, "photo_items", [])
        segments.append(clone)

    clone = _VirtualSlot(
        segments,
        plan_id=getattr(slot, "plan_id", None),
        source=getattr(slot, "source", "planned"),
        watch_loads=getattr(slot, "watch_loads", []),
        watch_main_reps=getattr(slot, "watch_main_reps", []),
        slot_id=getattr(slot, "id", None),
        segment_order=getattr(slot, "segment_order", []),
    )
    clone.running_zero_zone = getattr(slot, "running_zero_zone", False)
    clone.watch_plan_snapshot = getattr(slot, "watch_plan_snapshot", None)
    clone.main_pace_adjustments = getattr(slot, "main_pace_adjustments", {})
    clone.watch_training_snapshot = getattr(slot, "watch_training_snapshot", None)
    if clone.source == "planned" and isinstance(clone.watch_training_snapshot, dict):
        from types import SimpleNamespace
        from core.watch_processing import processed_main_reps
        archived = clone.watch_training_snapshot
        archived_slot = _VirtualSlot([SimpleNamespace(**item) for item in archived.get("segments", [])],
                                     source=archived.get("source"), watch_loads=archived.get("watch_loads", []))
        clone.watch_main_reps = processed_main_reps(archived_slot)
        clone.watch_display_source = clone.watch_training_snapshot.get("source", "")
    else:
        clone.watch_display_source = clone.source
    watch_loads = clone.watch_loads
    if clone.source == "planned" and isinstance(clone.watch_training_snapshot, dict):
        watch_loads = clone.watch_training_snapshot.get("watch_loads", [])
    clone.watch_has_no_recording = not (
        watch_loads or clone.watch_main_reps or watch_alternative_blocks(clone)
    )
    clone.watch_automatched = any(
        isinstance(load, dict) and load.get("f_auto_slot") for load in (watch_loads or [])
    )
    clone.garmin_attributions = list(dict.fromkeys(
        label for load in (watch_loads or []) if isinstance(load, dict)
        for label in load.get("garmin_attributions", []) if isinstance(label, str) and label
    ))
    clone.matched_watch_starts = {
        start for load in (watch_loads or []) if isinstance(load, dict)
        for start in load.get("f_recording_starts", []) if isinstance(start, str)
    }
    for segment in segments:
        segment.slot = clone
    return clone


def _parse_base_training_text(text):
    values = {"WU": "", "MOB": "", "SPR": "", "CORE": "", "CORE2": "", "ALT": "", "CD": ""}
    raw = (text or "").strip()
    if not raw:
        return values

    saw_key = False
    for line in raw.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().upper()
        if key in values:
            values[key] = value.strip()
            saw_key = True

    if not saw_key:
        values["CORE"] = raw

    return values


def _virtual_segment_from_text(seg_type, text):
    if seg_type == "CORE2":
        return _VirtualSegment(text=text, type=seg_type)
    parsed = _parse_core_segment_text(text) if seg_type in {"CORE", "CORE2"} else parse_segment_text(text, zone_required=False)
    if parsed and getattr(parsed, "ok", False):
        return _VirtualSegment(
            text=text,
            type=seg_type,
            zone="6" if seg_type == "SPR" else str(parsed.zone) if parsed.zone is not None else "",
            special=getattr(parsed, "special", "") or "",
            t_type=getattr(parsed, "t_type", "") or "",
            reps=getattr(parsed, "reps", 1) or 1,
            distance_m=getattr(parsed, "rep_distance_m", None) or getattr(parsed, "distance_m", None),
            duration_s=getattr(parsed, "duration_s", None),
            norm_distance_m=getattr(parsed, "distance_m", None),
        )
    return _VirtualSegment(text=text, type=seg_type)


def _virtual_slot_from_base_training(text, running_zero_zone=False):
    values = _parse_base_training_text(text)
    order = ("WU", "MOB", "SPR", "CORE", "CORE2", "ALT", "CD")
    segments = []
    for seg_type in order:
        value = values.get(seg_type) or ""
        if not value:
            continue
        if seg_type == "ALT":
            parts = split_alternative_segments(value)
        elif seg_type == "CORE":
            parts = split_main_segments(value)
        elif seg_type == "SPR":
            parts = split_main_segments(value, split_hyphens=False)
        else:
            parts = [value]
        segments.extend(_virtual_segment_from_text(seg_type, part) for part in parts)
    if not segments:
        return None
    if running_zero_zone:
        for seg in segments:
            if seg.type in {"WU", "CD"} and not re.search(r"\bz\s*[0-6]\b", seg.text, re.I):
                seg.zone = "0"
    slot = _VirtualSlot(segments)
    slot.running_zero_zone = running_zero_zone
    return slot


def _race_entry_count(entry):
    if bool(entry.target_selected):
        return 3
    if bool(entry.coach_selected) or bool(getattr(entry, "athlete_selected", False)):
        return 1
    return 0


def _race_distance_m_from_entry(entry):
    distance = entry.race_distance
    if distance.custom_distance_m:
        return distance.custom_distance_m
    match = re.search(r"\d+", distance.distance or "")
    return int(match.group(0)) if match else None


def _virtual_race_slot_from_entries(entries, attendances=()):
    segments = []
    for entry in entries:
        count = _race_entry_count(entry)
        if count <= 0:
            continue
        distance = entry.race_distance
        race = distance.race
        distance_m = _race_distance_m_from_entry(entry)
        confirmed = bool(entry.coach_selected and entry.athlete_selected)
        if entry.target_selected:
            special = "IMPORTANT_RACE" if confirmed else "RACE_TARGET_PENDING"
            label = "Race!"
        else:
            special = "RACE" if confirmed else "RACE_PENDING"
            label = "Race"
        text = f'"{race.name}" {distance.display_distance} {label}'
        segments.append(_VirtualSegment(
            text=text,
            type="CORE",
            zone="5",
            special=special,
            distance_m=distance_m,
            norm_distance_m=distance_m,
        ))
    selected_race_ids = {entry.race_distance.race_id for entry in entries if _race_entry_count(entry) > 0}
    for attendance in attendances:
        if attendance.race_id not in selected_race_ids:
            segments.append(_VirtualSegment(text=f'"{attendance.race.name}" Race', type="CORE", special="RACE_PENDING"))
    return _VirtualSlot(segments) if segments else None


def _model_f_race_match(slot, race_slot):
    """Match one continuous Main, never an interval set or its recoveries."""
    if not race_slot or getattr(slot, "source", "") != "watch_f":
        return None
    mains = [seg for seg in slot.segments.all() if seg.type == "CORE"]
    for marker in race_slot.segments.all():
        distance = marker.distance_m
        if not distance:
            # Attendance without a selected distance, e.g. "Barcelona 5k".
            hints = re.findall(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(km?|m)\b", marker.text, re.I)
            if len(hints) == 1:
                number, unit = hints[0]
                distance = float(number.replace(",", ".")) * (1 if unit.lower() == "m" else 1000)
        matches = [seg for seg in mains if distance and seg.distance_m == distance and (seg.reps or 1) == 1]
        if len(matches) == 1:
            return matches[0], marker
    return None


def _planned_model_f_races(slot):
    """Read races from the original daypart, even after switching to Watch."""
    snapshot = getattr(slot, "watch_plan_snapshot", None)
    if not isinstance(snapshot, dict):
        return None
    markers = []
    for item in snapshot.get("segments", []):
        if item.get("type") != "CORE":
            continue
        text = item.get("text") or ""
        special = item.get("special")
        if special not in {"RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING"}:
            if not re.search(r"\brace\b", text, re.I):
                continue
            special = "IMPORTANT_RACE" if "race!" in text.lower() else "RACE"
        if not re.search(r"\brace\b", text, re.I):
            text = (text + (" Race!" if special in {"IMPORTANT_RACE", "RACE_TARGET_PENDING"} else " Race")).strip()
        markers.append(_VirtualSegment(text, special=special, distance_m=item.get("distance_m")))
    return _VirtualSlot(markers) if markers else None


def _bind_model_f_race(slot, race_slot=None, *, save=False):
    if getattr(slot, "source", "") != "watch_f":
        return False
    match = _model_f_race_match(slot, race_slot or _planned_model_f_races(slot))
    if not match:
        return False
    main, marker = match
    for seg in slot.segments.all():
        if seg.type != "CORE":
            continue
        if seg == main:
            seg.special = marker.special
            seg.race_label = marker.text
        elif seg.special in {"RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING"}:
            # Older imports marked the first Main unconditionally.
            seg.special = ""
        else:
            continue
        if save:
            seg.save(update_fields=["special"])
    slot.watch_loads = [
        dict(load, race=bool(load.get("work_rep") and load.get("f_text") == main.text))
        if isinstance(load, dict) and load.get("segment") == "CORE" else load
        for load in slot.watch_loads
    ]
    if save:
        slot.save(update_fields=["watch_loads"])
    return True


def _calendar_race_slots(athlete_ids, start, end):
    entries_by_day, attendance_by_day = {}, {}
    for entry in RaceEntry.objects.filter(
        athlete_id__in=athlete_ids, race_distance__race__date__gte=start, race_distance__race__date__lt=end,
    ).filter(Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True)).select_related("race_distance__race").order_by("race_distance__race__date", "race_distance__race__name", "race_distance__id"):
        entries_by_day.setdefault((entry.athlete_id, entry.race_distance.race.date), []).append(entry)
    for attendance in RaceAttendance.objects.filter(
        athlete_id__in=athlete_ids, race__date__gte=start, race__date__lt=end,
    ).select_related("race").order_by("race__date", "race__name", "race_id"):
        attendance_by_day.setdefault((attendance.athlete_id, attendance.race.date), []).append(attendance)
    return {key: _virtual_race_slot_from_entries(entries_by_day.get(key, []), attendance_by_day.get(key, []))
            for key in entries_by_day.keys() | attendance_by_day.keys()}


def _month_day_index_for_flex(day):
    return date(2024, day.month, day.day).timetuple().tm_yday


def _base_block_covers_day(block, day):
    start_idx = date(2024, block.start_month, block.start_day).timetuple().tm_yday
    end_idx = date(2024, block.end_month, block.end_day).timetuple().tm_yday
    day_idx = _month_day_index_for_flex(day)
    if start_idx <= end_idx:
        return start_idx <= day_idx <= end_idx
    return day_idx >= start_idx or day_idx <= end_idx


def _base_planning_slot_for_day(base_blocks_by_athlete, athlete_id, day, slot_index):
    blocks = base_blocks_by_athlete.get(athlete_id, [])
    applicable_blocks = [
        block for block in blocks
        if getattr(block, "effective_from", date(1900, 1, 1)) <= day
    ]
    if not applicable_blocks:
        return None

    latest_effective_from = max(
        getattr(block, "effective_from", date(1900, 1, 1))
        for block in applicable_blocks
    )
    for block in applicable_blocks:
        if getattr(block, "effective_from", date(1900, 1, 1)) != latest_effective_from:
            continue
        if not _base_block_covers_day(block, day):
            continue
        for base_slot in getattr(block, "_prefetched_base_slots", []):
            if base_slot.weekday == day.weekday() and base_slot.slot_index == slot_index:
                return base_slot
    return None


def _get_athlete_year_flex_plan(user, athlete, start, end):
    if not athlete:
        return None
    if user.is_staff:
        return _get_or_create_flex_planner_plan(user, start, end)
    return (
        TrainingPlan.objects
        .filter(owner=getattr(athlete, "owner", None), name__startswith="Flex Planner")
        .order_by("id")
        .first()
    )


def _flex_zone_adjustment(request, is_trainer):
    owner = _active_coach_user(request)
    if not is_trainer or not _can_edit_coach_owner(request, owner.pk) or not CoachSettings.objects.filter(
        user=owner, zone_adjustments_enabled=True,
    ).exists():
        return JsonResponse({"error": "Zone adjustments are unavailable."}, status=403)
    raw_pk = request.GET.get("zone_adjustment", "")
    pk = int(raw_pk) if re.fullmatch(r"[0-9]{1,18}", raw_pk) else None
    athlete = _filter_accessible(Athlete.objects.all(), request).filter(pk=pk).first()
    if not athlete:
        return JsonResponse({"error": "Athlete not found."}, status=404)
    today = timezone.localdate()
    baseline = {}
    for zone in ZONES:
        speed = _zone_speed_mps(athlete, "Z" + zone)
        baseline[zone] = round(1000 / speed) if speed > 0 else None
    if request.method == "GET":
        return JsonResponse({
            "athlete": athlete.name, "baseline": baseline, "settings": athlete.temporary_zone_adjustment,
            "today": today.isoformat(), "default_end": (today + timedelta(weeks=8)).isoformat(),
        })
    if request.method != "POST":
        return JsonResponse({"error": "Unsupported method."}, status=405)
    try:
        data = json.loads(request.body)
        start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
        taper, offsets = data["taper"], data["offsets"]
        if start < today:
            return JsonResponse({"error": "Start date cannot be in the past."}, status=400)
        if end < start or (taper and end == start):
            return JsonResponse({"error": "Choose a valid end date for this period."}, status=400)
        if type(taper) is not bool or not isinstance(offsets, dict) or set(offsets) != set(ZONES) or any(
            type(seconds) is not int or abs(seconds) > 2**53 - 1
            or (seconds and (baseline[zone] is None or baseline[zone] + seconds <= 0))
            for zone, seconds in offsets.items()
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": "Enter valid pace adjustments and dates."}, status=400)
    athlete.temporary_zone_adjustment = {
        "start": start.isoformat(), "end": end.isoformat(), "taper": taper, "offsets": offsets,
    }
    athlete.save(update_fields=["temporary_zone_adjustment"])
    return JsonResponse({"ok": True})


@login_required
def flex_planner_view(request):
    """Show Individual Plans and save the trainer's week preference."""
    week_options = (1, 2, 3, 4, 5, 12, 26, 100)
    is_trainer = request.user.is_staff or request.user.is_superuser
    if "zone_adjustment" in request.GET:
        return _flex_zone_adjustment(request, is_trainer)
    if request.method == "POST":
        if not is_trainer:
            return HttpResponse("Not allowed", status=403)
        weeks = _parse_int(request.POST.get("weeks"))
        if weeks not in week_options:
            return HttpResponseBadRequest("Invalid number of weeks")
        settings, _ = CoachSettings.objects.get_or_create(user=request.user)
        if settings.individual_plans_weeks != weeks:
            settings.individual_plans_weeks = weeks
            settings.save(update_fields=["individual_plans_weeks", "updated_at"])
        filters = QueryDict(mutable=True)
        for key in ("start", "group", "athletes"):
            if key in request.POST:
                filters.setlist(key, request.POST.getlist(key))
        filters["weeks"] = weeks
        return redirect(f"{reverse('flex_planner')}?{filters.urlencode()}")

    accessible_athletes = list(_filter_accessible(Athlete.objects.order_by("name"), request))
    coach_settings, _ = CoachSettings.objects.get_or_create(user=_active_coach_user(request))
    accessible_trainer_plans = list(
        _filter_accessible(
            TrainingPlan.objects.filter(plan_kind=TrainingPlan.PLAN_KIND_TRAINER).order_by("name"),
            request,
        )
    )
    accessible_plans = list(_filter_accessible(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request).exclude(name__startswith="Flex Planner"))

    today = date.today()
    default_start = today - timedelta(days=today.weekday())

    start_raw = (request.GET.get("start") or "").strip()
    try:
        start = date.fromisoformat(start_raw) if start_raw else default_start
    except Exception:
        start = default_start
    start = start - timedelta(days=start.weekday())

    preferred_weeks = 2
    if is_trainer and "weeks" not in request.GET:
        if coach_settings.user_id == request.user.pk:
            preferred_weeks = coach_settings.individual_plans_weeks
        else:
            preferred_weeks = CoachSettings.objects.filter(user=request.user).values_list("individual_plans_weeks", flat=True).first() or 2
    weeks = _parse_int(request.GET.get("weeks")) if "weeks" in request.GET else preferred_weeks
    if weeks not in week_options:
        weeks = 2

    selected_group_value = (request.GET.get("group") or "all").strip()
    selected_group = None
    selected_group_athlete_ids = []
    if selected_group_value and selected_group_value != "all":
        try:
            selected_group = next((p for p in accessible_trainer_plans if p.id == int(selected_group_value)), None)
        except Exception:
            selected_group = None
    if selected_group:
        selected_group_athlete_ids = list(
            AthleteBasePlanningSlot.objects
            .filter(
                mode=AthleteBasePlanningSlot.MODE_TRAINER,
                trainer_plan=selected_group,
                block__athlete__in=accessible_athletes,
            )
            .values_list("block__athlete_id", flat=True)
            .distinct()
        )

    if selected_group:
        visible_athlete_ids = set(selected_group_athlete_ids)
        visible_athletes = [a for a in accessible_athletes if a.id in visible_athlete_ids]
    else:
        selected_group_value = "all"
        visible_athletes = accessible_athletes
        visible_athlete_ids = {a.id for a in visible_athletes}

    split_zones = bool(CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()) if is_trainer else False
    for athlete in visible_athletes:
        athlete.display_split_z0_z1 = split_zones if is_trainer else athlete.split_z0_z1
        athlete.individual_plans_name = athlete.name
    if coach_settings.individual_plans_first_names_only:
        first_names = {athlete.id: athlete.name.strip().partition(" ")[0] for athlete in visible_athletes}
        counts = Counter(name.casefold() for name in first_names.values())
        for athlete in visible_athletes:
            first_name = first_names[athlete.id]
            if counts[first_name.casefold()] == 1:
                athlete.individual_plans_name = first_name

    selected_athlete_ids_raw = request.GET.getlist("athletes")
    selected_athlete_ids = []
    for raw_id in selected_athlete_ids_raw:
        try:
            athlete_id = int(raw_id)
        except Exception:
            continue
        if athlete_id in visible_athlete_ids:
            selected_athlete_ids.append(athlete_id)

    selected_athlete_ids = selected_athlete_ids[:20]
    selected_athlete_ids_set = set(selected_athlete_ids)

    selected_athletes = [a for a in visible_athletes if a.id in selected_athlete_ids_set]

    end = start + timedelta(days=7 * weeks)
    week_starts = [start + timedelta(days=7 * i) for i in range(weeks)]
    owner = _active_coach_user(request)
    whereabouts_dots = _whereabout_dots(owner, selected_athlete_ids, start, end)
    flex_plan = _get_or_create_flex_planner_plan(owner, start, end) if selected_athletes else None

    # Determine which plans are relevant per athlete/date.
    # Current project rule: an athlete should not be in overlapping plans for the same dates.
    plan_targets = {}
    for plan in accessible_plans:
        if _is_flex_planner_plan(plan):
            continue
        try:
            target_ids = set(plan.targeted_athlete_ids())
        except Exception:
            target_ids = set()
        if target_ids:
            plan_targets[plan.id] = target_ids

    base_plan_ids_by_athlete = {}
    if selected_athlete_ids:
        for athlete_id, trainer_plan_id in AthleteBasePlanningSlot.objects.filter(
            block__athlete_id__in=selected_athlete_ids,
            block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
        ).exclude(
            trainer_plan_id__isnull=True,
        ).values_list("block__athlete_id", "trainer_plan_id"):
            base_plan_ids_by_athlete.setdefault(athlete_id, set()).add(trainer_plan_id)

    # A nonempty personal override is the most specific source for that
    # athlete/day. An empty slot in an unrelated old plan is not an active
    # assignment and must not hide the current trainer plan.
    override_plan_ids_by_athlete_day = {}
    if selected_athlete_ids:
        for athlete_id, override_date, plan_id in TrainingSlot.objects.filter(
            athlete_id__in=selected_athlete_ids,
            date__gte=start,
            date__lt=end,
            segments__isnull=False,
        ).values_list("athlete_id", "date", "plan_id").distinct():
            override_plan_ids_by_athlete_day.setdefault((athlete_id, override_date), set()).add(plan_id)

    relevant_plan_ids = set()
    plan_for_athlete_day = {}
    if flex_plan:
        relevant_plan_ids.add(flex_plan.id)

    for athlete in selected_athletes:
        for day_offset in range((end - start).days):
            day = start + timedelta(days=day_offset)
            matching_plan = None

            candidate_plans = [
                plan for plan in accessible_plans
                if (
                    plan.id in override_plan_ids_by_athlete_day.get((athlete.id, day), set())
                    and (
                        athlete.id in plan_targets.get(plan.id, set())
                        or plan.id in base_plan_ids_by_athlete.get(athlete.id, set())
                        # An athlete-specific slot is an explicit assignment
                        # even when an older membership/group link is missing.
                        or plan.id in override_plan_ids_by_athlete_day.get((athlete.id, day), set())
                    )
                )
            ]
            candidate_plan_ids = {plan.id for plan in candidate_plans}
            ordered_plans = candidate_plans + [
                plan for plan in accessible_plans if plan.id not in candidate_plan_ids
            ]
            for plan in ordered_plans:
                target_ids = plan_targets.get(plan.id, set())
                has_targeted_override = plan.id in candidate_plan_ids
                has_base_assignment = plan.id in base_plan_ids_by_athlete.get(athlete.id, set())
                has_direct_override = plan.id in override_plan_ids_by_athlete_day.get((athlete.id, day), set())
                if athlete.id not in target_ids and not has_base_assignment and not has_targeted_override and not has_direct_override:
                    continue
                # A personal override or an explicit Base Planning
                # assignment is the source of truth for this athlete/day.
                # AYC keeps those assignments visible even when the source
                # plan's nominal date range does not cover the date, so Flex
                # must not hide them here.
                if plan.start_date and plan.start_date > day and not (has_targeted_override or has_base_assignment):
                    continue
                if plan.end_date and plan.end_date < day and not (has_targeted_override or has_base_assignment):
                    continue

                matching_plan = plan
                break

            if matching_plan:
                plan_for_athlete_day[(athlete.id, day)] = matching_plan
                relevant_plan_ids.add(matching_plan.id)
            elif flex_plan:
                plan_for_athlete_day[(athlete.id, day)] = flex_plan
                relevant_plan_ids.add(flex_plan.id)

    slot_lookup = {}
    has_fix_keys = set()

    if relevant_plan_ids and selected_athlete_ids:
        slot_qs = (
            TrainingSlot.objects
            .filter(
                plan_id__in=relevant_plan_ids,
                date__gte=start,
                date__lt=end,
            )
            .filter(Q(athlete__isnull=True) | Q(athlete_id__in=selected_athlete_ids))
            .prefetch_related("segments")
            .select_related("plan", "athlete")
        )

        for slot in slot_qs:
            athlete_key = slot.athlete_id or None
            slot_lookup[(slot.plan_id, athlete_key, slot.date, slot.slot_index)] = slot
            if slot.athlete_id:
                has_fix_keys.add((slot.plan_id, slot.athlete_id, slot.date, slot.slot_index))

    check_lookup = {}
    athlete_by_id = {athlete.id: athlete for athlete in selected_athletes}
    training_visible_athlete_ids = {
        athlete_id
        for athlete_id, athlete in athlete_by_id.items()
        if evaluation_visibility_for_request(
            request,
            athlete.owner,
            athlete_self=not _is_coach_user(request.user),
        )["training"]
    }
    if selected_athlete_ids:
        for check in AthleteDayCheck.objects.filter(
            athlete_id__in=selected_athlete_ids,
            date__gte=start,
            date__lt=end,
        ):
            if check.athlete_id in training_visible_athlete_ids:
                check_lookup[(check.athlete_id, check.date, check.slot_index)] = check

    year_training_by_athlete_day = {}
    if selected_athlete_ids:
        for entry in YearPlannerEntry.objects.filter(
            owner=owner,
            date__gte=start,
            date__lt=end,
        ).filter(
            Q(athlete_id__in=selected_athlete_ids) | Q(athlete__isnull=True)
        ).only("athlete_id", "date", "training_type"):
            year_training_by_athlete_day[(entry.athlete_id, entry.date)] = entry.training_type or ""

    year_training_colors = {
        "recovery": "#f8f8f0",
        "aerobe": "#f06f5f",
        "specific": "#bfe7bf",
        "intense": "#b7d7ff",
        "racing": "#4a90d9",
        "taper": "#f2c200",
    }

    def week_training_style(athlete_id, days):
        values = [
            year_training_by_athlete_day.get((athlete_id, day))
            or year_training_by_athlete_day.get((None, day), "")
            for day in days
        ]
        values = [value for value in values if value in year_training_colors]
        if not values:
            return "", ""

        runs = []
        for value in values:
            if runs and runs[-1]["value"] == value:
                runs[-1]["count"] += 1
            else:
                runs.append({"value": value, "count": 1})

        if len(runs) == 1:
            value = runs[0]["value"]
            return f"background: {year_training_colors[value]};", value

        total = sum(item["count"] for item in runs) or 1
        cursor = 0.0
        stops = []
        for item in runs:
            start_pct = cursor
            cursor += (item["count"] / total) * 100.0
            color = year_training_colors[item["value"]]
            stops.append(f"{color} {start_pct:.2f}%, {color} {cursor:.2f}%")
        return f"background: linear-gradient(135deg, {', '.join(stops)});", ""

    base_blocks_by_athlete = {}
    trainer_plan_ids = set()
    if selected_athlete_ids:
        base_slot_qs = AthleteBasePlanningSlot.objects.select_related("trainer_plan").order_by("weekday", "slot_index")
        base_blocks = (
            AthleteBasePlanningBlock.objects
            .filter(athlete_id__in=selected_athlete_ids, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
            .prefetch_related(Prefetch("slots", queryset=base_slot_qs, to_attr="_prefetched_base_slots"))
            .order_by("athlete_id", "sort_order", "start_month", "start_day", "id")
        )
        for block in base_blocks:
            base_blocks_by_athlete.setdefault(block.athlete_id, []).append(block)
            for base_slot in getattr(block, "_prefetched_base_slots", []):
                if base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_slot.trainer_plan_id:
                    trainer_plan_ids.add(base_slot.trainer_plan_id)

    trainer_slot_lookup = {}
    trainer_personal_slot_lookup = {}
    if trainer_plan_ids:
        trainer_slot_qs = (
            TrainingSlot.objects
            .filter(
                plan_id__in=trainer_plan_ids,
                date__gte=start,
                date__lt=end,
            )
            .filter(Q(athlete__isnull=True) | Q(athlete_id__in=selected_athlete_ids))
            .prefetch_related("segments")
            .select_related("plan")
        )
        for trainer_slot in trainer_slot_qs:
            if trainer_slot.athlete_id is None:
                trainer_slot_lookup[(trainer_slot.plan_id, trainer_slot.date, trainer_slot.slot_index)] = trainer_slot
            else:
                trainer_personal_slot_lookup[
                    (trainer_slot.plan_id, trainer_slot.athlete_id, trainer_slot.date, trainer_slot.slot_index)
                ] = trainer_slot

    calendar_race_slots = _calendar_race_slots(selected_athlete_ids, start, end)

    week_rows = []
    for week_start in week_starts:
        days = [week_start + timedelta(days=i) for i in range(7)]
        athlete_rows = []

        for athlete in selected_athletes:
            am_cells = []
            pm_cells = []

            for day in days:
                day_plan = plan_for_athlete_day.get((athlete.id, day))

                for slot_index, target_cells in ((1, am_cells), (2, pm_cells)):
                    calendar_race_day = slot_index == 2 and bool(calendar_race_slots.get((athlete.id, day)))
                    plan = day_plan
                    base_planning_slot = _base_planning_slot_for_day(
                        base_blocks_by_athlete, athlete.id, day, slot_index
                    )
                    slot = None
                    is_override = False
                    flex_blocks_base = False
                    no_plan = bool(flex_plan and plan and plan.id == flex_plan.id)

                    if plan:
                        override_slot = slot_lookup.get((plan.id, athlete.id, day, slot_index))
                        base_slot = slot_lookup.get((plan.id, None, day, slot_index))
                        slot = override_slot or base_slot
                        is_override = override_slot is not None

                    # Base Planning selects a source per daypart, not per day.
                    # Keep an explicit personal edit, but do not let another
                    # plan's shared (possibly empty) slot mask this assignment.
                    if base_planning_slot and not is_override:
                        if (
                            base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
                            and base_planning_slot.trainer_plan_id
                        ):
                            plan = base_planning_slot.trainer_plan
                            assigned_override = trainer_personal_slot_lookup.get(
                                (plan.id, athlete.id, day, slot_index)
                            )
                            slot = assigned_override or trainer_slot_lookup.get(
                                (plan.id, day, slot_index)
                            )
                            is_override = assigned_override is not None
                            no_plan = False
                        elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                            slot = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                            plan = flex_plan or plan
                            no_plan = False

                    if flex_plan:
                        flex_override_slot = slot_lookup.get((flex_plan.id, athlete.id, day, slot_index))
                        if flex_override_slot is not None:
                            if _slot_is_visually_empty(flex_override_slot):
                                if not calendar_race_day:
                                    slot = None
                                    plan = flex_plan
                                    flex_blocks_base = True
                                    no_plan = False
                            else:
                                slot = flex_override_slot
                                plan = flex_plan
                                is_override = True
                                no_plan = False

                    if slot_index == 2:
                        race_slot = calendar_race_slots.get((athlete.id, day))
                        if race_slot and not _slot_has_race(slot) and not _model_f_race_match(slot, race_slot):
                            slot = race_slot
                            if flex_plan:
                                plan = flex_plan
                                no_plan = False

                    if (
                        base_planning_slot
                        and base_planning_slot.mode == AthleteBasePlanningSlot.MODE_REST
                        and not is_override
                        and not _slot_has_race(slot)
                    ):
                        # Rest is an explicit base-planning choice. It must
                        # hide the trainer-plan slot instead of falling back
                        # to that slot in Flex Planner.
                        slot = None
                        flex_blocks_base = True
                        no_plan = False

                    if not slot and not flex_blocks_base:
                        if base_planning_slot:
                            if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                                slot = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                            elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_planning_slot.trainer_plan_id:
                                slot = trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, day, slot_index))
                                if not slot:
                                    # The assignment itself is authoritative.
                                    # Fall back to a direct lookup when the
                                    # preload did not include this trainer plan.
                                    slot = (
                                        TrainingSlot.objects
                                        .filter(
                                            plan_id=base_planning_slot.trainer_plan_id,
                                            date=day,
                                            slot_index=slot_index,
                                        )
                                        .filter(Q(athlete__isnull=True) | Q(athlete_id=athlete.id))
                                        .prefetch_related("segments")
                                        .first()
                                    )
                            if slot and flex_plan:
                                plan = flex_plan
                                no_plan = False

                    slot = _clone_slot_for_display(slot)
                    _bind_model_f_race(slot, race_slot if slot_index == 2 else None)
                    _annotate_slot_segment_display_times(slot, athlete, day=day)

                    target_cells.append({
                        "day": day,
                        "slot_index": slot_index,
                        "plan": plan,
                        # A trainer-plan slot can be displayed through the
                        # athlete's Flex plan. Keep the real slot plan in the
                        # action URLs so copying reads the correct source.
                        "plan_id": (
                            slot.plan_id
                            if slot and getattr(slot, "plan_id", None)
                            else (plan.id if plan else "")
                        ),
                        "slot": None if _slot_is_visually_empty(slot) else slot,
                        "has_race": _slot_has_race(slot),
                        "calendar_race_locked": calendar_race_day and _slot_has_race(slot),
                        "is_override": is_override,
                        "no_plan": no_plan,
                        "check": _flex_check_payload(check_lookup.get((athlete.id, day, slot_index))),
                        "session_km": _ayc_slot_session_km(
                            slot,
                            athlete,
                            athlete.pause_mode or coach_settings.pause_mode,
                        ) if coach_settings.see_session_km else "",
                        "session_zones": _ayc_slot_session_zones(
                            slot,
                            athlete,
                            athlete.pause_mode or coach_settings.pause_mode,
                        ) if getattr(athlete, "see_session_zones", True) else [],
                        "watch_source": getattr(slot, "watch_display_source", getattr(slot, "source", "")) if slot else "",
                        "watch_main_reps_json": json.dumps(
                            getattr(slot, "watch_main_reps", []) or [], separators=(",", ":")
                        ),
                        "watch_alt_blocks_json": json.dumps(watch_alternative_blocks(slot), separators=(",", ":")),
                        "whereabouts": whereabouts_dots.get((athlete.id, day), []),
                    })

            # Keep a compact copy of exactly what is displayed in this week.
            # The Flex week clipboard uses this payload so copying a week
            # follows the same source/override resolution as the grid.
            flex_week_days = []
            for offset, day in enumerate(days):
                day_payload = {}
                for slot_index, source_cells in ((1, am_cells), (2, pm_cells)):
                    source_cell = source_cells[offset]
                    source_slot = source_cell.get("slot")
                    segments = []
                    if source_slot:
                        segments = [
                            {
                                "type": seg.type,
                                "order": int(getattr(seg, "order", 0) or 0),
                                "text": seg.text or "",
                                "photo_ids": list(getattr(seg, "photo_ids", []) or []),
                                "zone": seg.zone or "",
                                "reps": int(seg.reps or 1),
                                "distance_m": int(seg.distance_m) if seg.distance_m is not None else None,
                                "duration_s": int(seg.duration_s) if seg.duration_s is not None else None,
                                "norm_distance_m": int(seg.norm_distance_m) if seg.norm_distance_m is not None else None,
                                "parse_ok": bool(getattr(seg, "parse_ok", False)),
                                "parse_message": getattr(seg, "parse_message", "") or "",
                                "special": getattr(seg, "special", "") or "",
                                "t_type": getattr(seg, "t_type", "") or "",
                                "standard_strength_program_id": getattr(getattr(seg, "standard_strength_program", None), "pk", None),
                            }
                            # Display slots already contain segments in display order.
                            # Virtual slots expose all(), not a database QuerySet.
                            for seg in source_slot.segments.all()
                        ]
                    day_payload[str(slot_index)] = {
                        "skip": bool(source_cell.get("has_race")),
                        "segments": segments,
                        "segment_order": getattr(source_slot, "segment_order", []),
                    }
                flex_week_days.append(day_payload)

            # Use the Diary calculation once per effective session, including
            # measured recovery laps that have no visible segment of their own.
            week_loads = []
            for cell in am_cells + pm_cells:
                check = check_lookup.get((athlete.id, cell["day"], cell["slot_index"]))
                if check and check.status == AthleteDayCheck.STATUS_NOT_DONE:
                    continue
                week_loads.extend(_ayc_slot_loads_for_totals(
                    cell.get("slot"), athlete, athlete.pause_mode or coach_settings.pause_mode,
                ))

            week_phase_style, week_phase = week_training_style(athlete.id, days)

            athlete_rows.append({
                "athlete": athlete,
                "zone_speeds_json": json.dumps(athlete.get_zone_speed_mps() or {}),
                "split_z0_z1": athlete.display_split_z0_z1,
                "pause_mode": getattr(athlete, "pause_mode", None) or coach_settings.pause_mode,
                "am_cells": am_cells,
                "pm_cells": pm_cells,
                "flex_week_payload": json.dumps({"days": flex_week_days}),
                "week_loads_json": json.dumps(week_loads),
                "week_phase": week_phase,
                "week_phase_style": week_phase_style,
            })

        week_rows.append({
            "week_start": week_start,
            "week_end": week_start + timedelta(days=6),
            "days": days,
            "athlete_rows": athlete_rows,
            "is_current_week": week_start <= today <= week_start + timedelta(days=6),
        })

    prev_start = start - timedelta(days=7)
    next_start = start + timedelta(days=7)

    selected_query = "&".join(f"athletes={athlete_id}" for athlete_id in selected_athlete_ids)
    prev_url = f"?start={prev_start.isoformat()}&weeks={weeks}"
    next_url = f"?start={next_start.isoformat()}&weeks={weeks}"
    prev_url += f"&group={selected_group_value}"
    next_url += f"&group={selected_group_value}"
    if selected_query:
        prev_url += f"&{selected_query}"
        next_url += f"&{selected_query}"

    return render(
        request,
        "core/flex_planner.html",
        {
            "athletes": visible_athletes,
            "groups": accessible_trainer_plans,
            "selected_group": selected_group,
            "selected_group_value": selected_group_value,
            "selected_athletes": selected_athletes,
            "selected_athlete_ids": selected_athlete_ids_set,
            "week_rows": week_rows,
            "planner_undo": latest_paste_undo(request, "individual"),
            "start": start,
            "weeks": weeks,
            "week_options": week_options,
            "prev_url": prev_url,
            "next_url": next_url,
            "max_athletes": 20,
            "max_weeks": max(week_options),
            "show_session_km": coach_settings.see_session_km,
            "pause_mode": coach_settings.pause_mode,
            "show_zone_adjustments": is_trainer and coach_settings.zone_adjustments_enabled and _active_coach_can_edit(request),
            "individual_plans_day_cards": (coach_settings.individual_plans_day_cards
                if coach_settings.user_id == request.user.id else CoachSettings.objects.filter(
                    user=request.user, individual_plans_day_cards=True,
                ).exists()),
            "today": today,
        },
    )


def _invalidate_stats_cache():
    try:
        cache.incr(STATS_VERSION_KEY)
    except Exception:
        cache.set(STATS_VERSION_KEY, 1, None)

def _t_type_from_text(text: str) -> str:
    match = re.search(
        r"\b(T\s*(?:600|800|1000|1500|3000|5000|10000|6|8|1|15|3|5|10|4)|TM|THM)\b",
        text or "",
        re.IGNORECASE,
    )
    if not match:
        return ""

    raw = match.group(1).upper().replace(" ", "")
    mapping = {
        "T6": "600",
        "T600": "600",
        "T1": "1000",
        "T1000": "1000",
        "T8": "800",
        "T800": "800",
        "T15": "1500",
        "T1500": "1500",
        "T3": "3000",
        "T3000": "3000",
        "T5": "5000",
        "T5000": "5000",
        "T10": "10000",
        "T10000": "10000",
        "T4": "T4",
        "TM": "TM",
        "THM": "THM",
    }
    return mapping.get(raw, "")


def _zone_from_text(text: str, default: str = "1") -> str:
    match = re.search(r"\bz\s*([0-6])\b", text or "", re.IGNORECASE)
    if match:
        return match.group(1)

    t_type = _t_type_from_text(text)
    if t_type == "TM":
        return "2"
    if t_type == "THM":
        return "3"
    if t_type in ("10000", "5000", "3000"):
        return "4"
    if t_type in ("1500", "1000", "800", "600", "T4"):
        return "5"

    return default


def _format_time_seconds(total_seconds):
    if total_seconds is None:
        return ""

    try:
        seconds = int(round(float(total_seconds)))
    except Exception:
        return ""

    if seconds <= 0:
        return ""

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _seconds_from_time_value(value):
    if value in (None, ""):
        return None

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None

        if ":" in raw:
            try:
                parts = [int(p) for p in raw.split(":")]
            except Exception:
                return None

            if len(parts) == 2:
                return parts[0] * 60 + parts[1]
            if len(parts) == 3:
                return parts[0] * 3600 + parts[1] * 60 + parts[2]
            return None

        raw = raw.replace(",", ".")
        try:
            return float(raw)
        except Exception:
            return None

    try:
        return float(value)
    except Exception:
        return None


def _format_pace_from_speed(speed_mps, distance_m):
    try:
        speed = float(speed_mps or 0)
    except Exception:
        return ""

    if speed <= 0:
        return ""

    return _format_time_seconds(float(distance_m) / speed)


def _format_pace_from_seconds_per_km(seconds_per_km, distance_m):
    try:
        seconds = float(seconds_per_km or 0) * (float(distance_m) / 1000.0)
    except Exception:
        return ""

    if seconds <= 0:
        return ""

    return _format_time_seconds(seconds)


def _first_athlete_attr(athlete, names):
    for name in names:
        if hasattr(athlete, name):
            value = getattr(athlete, name, None)
            if value not in (None, ""):
                return name, value
    return None, None


def _athlete_t_pr_seconds(athlete, key):
    attr_names = {
        "TM": ["pr_tm_s", "pr_tm", "pr_marathon_s", "pr_marathon", "pr_m_s", "pr_m"],
        "THM": ["pr_thm_s", "pr_thm", "pr_half_marathon_s", "pr_half_marathon", "pr_hm_s", "pr_hm"],
        "T10": ["pr_10000_s", "pr_10000", "pr_10k_s", "pr_10k", "pr_t10_s", "pr_t10"],
        "T5": ["pr_5000_s", "pr_5000", "pr_5k_s", "pr_5k", "pr_t5_s", "pr_t5"],
        "T3": ["pr_3000_s", "pr_3000", "pr_3k_s", "pr_3k", "pr_t3_s", "pr_t3"],
        "T15": ["pr_1500_s", "pr_1500", "pr_t15_s", "pr_t15"],
        "T1": ["pr_1000_s", "pr_1000", "pr_t1_s", "pr_t1"],
        "T8": ["pr_800_s", "pr_800", "pr_t8_s", "pr_t8"],
        "T6": ["pr_600_s", "pr_600", "pr_t6_s", "pr_t6"],
        "T4": ["pr_t4_s", "pr_t4", "pr_400_s", "pr_400"],
    }
    _, value = _first_athlete_attr(athlete, attr_names.get(key, []))
    return _seconds_from_time_value(value)


def _athlete_target_t_pr_seconds(athlete, key):
    attr_names = {
        "TM": ["target_pr_tm_s", "target_tm_s", "target_tm", "goal_pr_tm_s", "goal_tm_s", "goal_tm"],
        "THM": ["target_pr_thm_s", "target_thm_s", "target_thm", "goal_pr_thm_s", "goal_thm_s", "goal_thm"],
        "T10": ["target_pr_10000_s", "target_pr_10000", "target_10k_s", "target_10k", "goal_pr_10000_s", "goal_10k_s"],
        "T5": ["target_pr_5000_s", "target_pr_5000", "target_5k_s", "target_5k", "goal_pr_5000_s", "goal_5k_s"],
        "T3": ["target_pr_3000_s", "target_pr_3000", "target_3k_s", "target_3k", "goal_pr_3000_s", "goal_3k_s"],
        "T15": ["target_pr_1500_s", "target_pr_1500", "target_t15_s", "target_t15", "goal_pr_1500_s", "goal_t15_s"],
        "T1": ["target_pr_1000_s", "target_pr_1000", "target_t1_s", "target_t1", "goal_pr_1000_s", "goal_t1_s"],
        "T8": ["target_pr_800_s", "target_pr_800", "target_t8_s", "target_t8", "goal_pr_800_s", "goal_t8_s"],
        "T6": ["target_pr_600_s", "target_pr_600", "target_t6_s", "target_t6", "goal_pr_600_s", "goal_t6_s"],
        "T4": ["target_pr_400_s", "target_t4_s", "target_t4", "goal_pr_400_s", "goal_t4_s", "goal_t4"],
    }
    _, value = _first_athlete_attr(athlete, attr_names.get(key, []))
    return _seconds_from_time_value(value)


def _pace_seconds_per_km_from_value(value):
    if value in (None, ""):
        return None

    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None

        if ":" in raw:
            seconds = _seconds_from_time_value(raw)
            return seconds if seconds and seconds > 0 else None

        raw = raw.replace(",", ".")
        try:
            numeric = float(raw)
        except Exception:
            return None

        if numeric <= 0:
            return None

        if numeric < 20:
            return numeric * 60.0

        return numeric

    try:
        numeric = float(value)
    except Exception:
        return None

    if numeric <= 0:
        return None

    if numeric < 20:
        return numeric * 60.0

    return numeric


def _zone_speed_mps(athlete, label):
    z = label.lower()
    zone_num = z.replace("z", "")

    try:
        speeds = athlete.get_zone_speed_mps()
    except Exception:
        speeds = getattr(athlete, "zone_speed_mps", {}) or {}

    if isinstance(speeds, dict):
        speed_value = speeds.get(zone_num) or speeds.get(str(zone_num))
        try:
            speed = float(speed_value or 0)
        except Exception:
            speed = 0
        if speed > 0:
            return speed

    pace_attr_names = [
        f"zone_pace_{z}",
        f"pace_{z}",
        f"{z}_pace",
        f"zone_{z}_pace",
        f"zone_{z}",
        f"{z}",
        f"zone_{z}_min_per_km",
        f"{z}_min_per_km",
        f"zone_{z}_pace_min_km",
        f"{z}_pace_min_km",
        f"zone_time_{z}",
        f"time_{z}",
        f"{z}_time",
    ]
    _, pace_value = _first_athlete_attr(athlete, pace_attr_names)
    pace_seconds = _pace_seconds_per_km_from_value(pace_value)
    if pace_seconds and pace_seconds > 0:
        return 1000.0 / pace_seconds

    speed_attr_names = [
        f"zone_speed_{z}",
        f"speed_{z}",
    ]
    _, speed_value = _first_athlete_attr(athlete, speed_attr_names)

    try:
        speed = float(speed_value or 0)
    except Exception:
        return None

    if speed <= 0:
        return None

    return speed


def _build_zones_times_rows(athlete):
    labels = ["Z0", "Z1", "Z2", "Z3", "Z4", "Z5", "TM", "THM", "T10", "T5", "T3", "T15", "T1", "T8", "T6", "T4"]
    t_distances = {
        "TM": 42195,
        "THM": 21097.5,
        "T10": 10000,
        "T5": 5000,
        "T3": 3000,
        "T15": 1500,
        "T1": 1000,
        "T8": 800,
        "T6": 600,
        "T4": 400,
    }

    rows = []
    if not athlete:
        for label in labels:
            rows.append({"pr": "-" if label.startswith("Z") else "", "label": label, "per_km": "", "per_400m": "", "per_100m": ""})
        return rows

    for label in labels:
        pr_display = "-" if label.startswith("Z") else ""
        per_km = ""
        per_400m = ""
        per_100m = ""

        if label.startswith("Z"):
            speed = _zone_speed_mps(athlete, label)
            per_km = _format_pace_from_speed(speed, 1000)
            per_400m = _format_pace_from_speed(speed, 400)
            per_100m = _format_pace_from_speed(speed, 100)
        else:
            pr_seconds = _athlete_t_pr_seconds(athlete, label)
            distance = t_distances.get(label)
            if pr_seconds and distance:
                seconds_per_km = float(pr_seconds) / (float(distance) / 1000.0)
                pr_display = _format_time_seconds(pr_seconds)
                per_km = _format_pace_from_seconds_per_km(seconds_per_km, 1000)
                per_400m = _format_pace_from_seconds_per_km(seconds_per_km, 400)
                per_100m = _format_pace_from_seconds_per_km(seconds_per_km, 100)

        rows.append({
            "pr": pr_display,
            "label": label,
            "per_km": per_km,
            "per_400m": per_400m,
            "per_100m": per_100m,
        })

    return rows


def _t_label_from_type(t_type):
    value = str(t_type or "").strip().upper()
    mapping = {
        "600": "T6",
        "T6": "T6",
        "800": "T8",
        "T8": "T8",
        "1000": "T1",
        "T1": "T1",
        "1500": "T15",
        "T15": "T15",
        "3000": "T3",
        "T3": "T3",
        "5000": "T5",
        "T5": "T5",
        "10000": "T10",
        "T10": "T10",
        "T4": "T4",
        "TM": "TM",
        "THM": "THM",
    }
    return mapping.get(value, "")


def _segment_t_labels(seg):
    text = getattr(seg, "text", "") or ""
    labels = []

    for raw in re.findall(r"\b(?:T\s*(?:600|800|1000|1500|3000|5000|10000|6|8|1|15|3|5|10|4)|TM|THM)\b", text, re.IGNORECASE):
        label = _t_label_from_type(raw.upper().replace(" ", ""))
        if label and label not in labels:
            labels.append(label)

    t_label = _t_label_from_type(getattr(seg, "t_type", "") or _t_type_from_text(text))
    if t_label and t_label not in labels:
        labels.append(t_label)

    return labels


def _segment_zone_labels(seg):
    text = getattr(seg, "text", "") or ""
    labels = []

    for zone in re.findall(r"\bz\s*([0-6])\b", text, re.IGNORECASE):
        zone = str(zone)
        if zone not in labels:
            labels.append(zone)

    seg_zone = str(getattr(seg, "zone", "") or "").strip()
    if seg_zone and seg_zone not in labels:
        labels.append(seg_zone)

    return labels


def _segment_rep_distance_m(seg):
    distances = _segment_rep_distances_m(seg)
    return distances[0] if distances else 0.0


def _segment_compound_rep_parts(seg):
    text = getattr(seg, "text", "") or ""
    compound_match = re.search(r"\b\d+\s*[x*×]\s*\(\s*([^()]+)(?:\)|$)", text, re.IGNORECASE)
    if not compound_match:
        return []

    parts = []
    for part in [p.strip() for p in re.split(r"\s*[-+]\s*", compound_match.group(1) or "") if p.strip()]:
        distance_match = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", part, re.IGNORECASE)
        if not distance_match:
            return []
        value = float(distance_match.group(1).replace(",", "."))
        if distance_match.group(2).lower() in ("k", "km"):
            value *= 1000.0
        if value <= 0:
            return []

        progressive_match = re.search(
            r"\bz\s*([0-6])\s*>\s*z?\s*([0-6])\b",
            part,
            re.IGNORECASE,
        )
        zone_match = re.search(r"\bz\s*([0-6])\b", part, re.IGNORECASE)
        zones = []
        if progressive_match:
            start_zone = int(progressive_match.group(1))
            end_zone = int(progressive_match.group(2))
            step = 1 if end_zone >= start_zone else -1
            zones = [str(zone) for zone in range(start_zone, end_zone + step, step)]
        elif zone_match:
            zones = [str(zone_match.group(1))]
        parts.append({
            "distance_m": value,
            "zone": str(zone_match.group(1)) if zone_match else "",
            "zones": zones,
        })

    return parts if len(parts) > 1 else []


def _segment_rep_distances_m(seg):
    compound_parts = _segment_compound_rep_parts(seg)
    if compound_parts:
        return [part["distance_m"] for part in compound_parts]

    def as_float(value):
        try:
            number = float(value or 0)
        except Exception:
            return 0.0
        return number if number > 0 else 0.0

    distance = as_float(getattr(seg, "distance_m", None))
    norm_distance = as_float(getattr(seg, "norm_distance_m", None))
    try:
        reps = int(getattr(seg, "reps", None) or 1)
    except Exception:
        reps = 1

    if distance and norm_distance and reps > 1 and abs(distance - norm_distance) < 0.1:
        return [norm_distance / reps]
    if distance:
        return [distance]

    match = re.search(r"\b\d+\s*[x*]\s*(\d+(?:[.,]\d+)?)\s*(km|m)\b", getattr(seg, "text", "") or "", re.IGNORECASE)
    if match:
        value = float(match.group(1).replace(",", "."))
        return [value * 1000.0 if match.group(2).lower() == "km" else value]

    return []


def _format_rep_time_seconds(total_seconds):
    label = _format_time_seconds(total_seconds)
    if re.match(r"^0\d:\d\d$", label):
        return label[1:]
    return label


def _format_rep_time_range(seconds_values):
    values = []
    for value in seconds_values:
        try:
            seconds = float(value or 0)
        except Exception:
            seconds = 0
        if seconds > 0:
            values.append(seconds)

    if not values:
        return ""

    slowest = max(values)
    fastest = min(values)
    slow_label = _format_rep_time_seconds(slowest)
    fast_label = _format_rep_time_seconds(fastest)
    if not slow_label:
        return ""
    if not fast_label or slow_label == fast_label:
        return slow_label
    return f"{slow_label}-->{fast_label}"


def _format_rep_time_range_parts(distance_seconds_values):
    parts = []
    for seconds_values in distance_seconds_values:
        values = []
        for value in seconds_values:
            try:
                seconds = float(value or 0)
            except Exception:
                seconds = 0
            if seconds > 0:
                values.append(seconds)
        if not values:
            continue
        parts.append((max(values), min(values)))

    if not parts:
        return ""

    slow_labels = [_format_rep_time_seconds(slowest) for slowest, _ in parts]
    fast_labels = [_format_rep_time_seconds(fastest) for _, fastest in parts]
    if not any(slow_labels):
        return ""
    if slow_labels == fast_labels:
        return "/".join(slow_labels)
    return f"{'/'.join(slow_labels)}-->{'/'.join(fast_labels)}"


def _format_min_km_range(seconds_per_km_values):
    values = []
    for value in seconds_per_km_values:
        try:
            seconds = float(value or 0)
        except Exception:
            seconds = 0
        if seconds > 0:
            values.append(seconds)

    if not values:
        return ""

    slow_label = _format_rep_time_seconds(max(values))
    fast_label = _format_rep_time_seconds(min(values))
    if not slow_label:
        return ""
    if not fast_label or slow_label == fast_label:
        return f"{slow_label} min/km"
    return f"{slow_label}-->{fast_label} min/km"


def _watch_segment_loads(seg):
    slot = getattr(seg, "slot", None)
    if not slot or str(getattr(slot, "source", "") or "") not in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        return []
    watch_loads = getattr(slot, "watch_loads", None)
    if not isinstance(watch_loads, list):
        return []
    from core.watch_processing import structured_segment_loads
    structured = structured_segment_loads(seg, watch_loads)
    if structured is not None:
        return structured
    segment_type = str(getattr(seg, "type", "") or "CORE").upper()
    loads = []
    for load in watch_loads:
        if not isinstance(load, dict) or str(load.get("segment") or "CORE").upper() != segment_type:
            continue
        if segment_type in {"CORE", "SPR"} and load.get("work_rep") is False:
            continue
        if load.get("nominal_rep_m") and getattr(seg, "distance_m", None):
            if float(load["nominal_rep_m"]) != float(seg.distance_m):
                continue
        try:
            meters = float(load.get("meters") or 0)
            seconds = float(load.get("seconds") or 0)
        except (TypeError, ValueError):
            continue
        if meters <= 0 and seconds <= 0:
            continue
        loads.append({
            "zone": str(load.get("zone") or "").strip(),
            "meters": meters,
            "seconds": seconds,
            "tKey": str(load.get("t_key") or "").strip(),
            "race": bool(load.get("race")),
        })
    return loads


def _main_zone_speed(athlete, zone, adjustments):
    speed = _zone_speed_mps(athlete, f"Z{zone}")
    if not speed:
        return 0
    pace = 1000 / speed + (adjustments or {}).get(str(zone), 0)
    return 1000 / pace if pace > 0 else 0


def _segment_duration_pace_label(athlete, seg, adjustments=None):
    try:
        duration_s = float(getattr(seg, "duration_s", None) or 0)
    except Exception:
        duration_s = 0
    if duration_s <= 0:
        return ""

    pace_candidates = []
    t_distances = {
        "TM": 42195,
        "THM": 21097.5,
        "T10": 10000,
        "T5": 5000,
        "T3": 3000,
        "T15": 1500,
        "T1": 1000,
        "T8": 800,
        "T6": 600,
        "T4": 400,
    }
    for t_label in _segment_t_labels(seg):
        t_distance = t_distances.get(t_label)
        if not t_distance:
            continue
        for pr_seconds in (
            _athlete_t_pr_seconds(athlete, t_label),
            _athlete_target_t_pr_seconds(athlete, t_label),
        ):
            if pr_seconds:
                pace_candidates.append(float(pr_seconds) / (float(t_distance) / 1000.0))

    if pace_candidates:
        return _format_min_km_range(pace_candidates)

    zone_labels = _segment_zone_labels(seg)
    if not zone_labels:
        fallback_zone = _zone_from_text(getattr(seg, "text", "") or "", "")
        if fallback_zone:
            zone_labels.append(fallback_zone)

    for zone in zone_labels:
        speed = _main_zone_speed(athlete, zone, adjustments)
        try:
            speed = float(speed or 0)
        except Exception:
            speed = 0
        if speed > 0:
            pace_candidates.append(1000.0 / speed)

    return _format_min_km_range(pace_candidates)


def _segment_compound_part_zone_labels(seg, distances_m):
    compound_parts = _segment_compound_rep_parts(seg)
    if not compound_parts or len(compound_parts) != len(distances_m):
        return []

    zone_groups = [part.get("zones") or ([part.get("zone")] if part.get("zone") else []) for part in compound_parts]
    if not any(zone_groups):
        return []

    fallback_zones = [
        zone for zone in _segment_zone_labels(seg)
        if all(zone not in group for group in zone_groups)
    ]
    fallback_zone = fallback_zones[0] if fallback_zones else ""
    return [group or ([fallback_zone] if fallback_zone else []) for group in zone_groups]


def _segment_rep_time_label(athlete, seg, adjustments=None):
    if not athlete or not seg:
        return ""

    seg_type = (getattr(seg, "type", "") or "").upper()
    if seg_type != "CORE":
        return ""

    special = (getattr(seg, "special", "") or "").upper()
    if special in {"RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING"}:
        return ""

    distances_m = _segment_rep_distances_m(seg)
    if not distances_m:
        return _segment_duration_pace_label(athlete, seg, adjustments)

    distance_time_candidates = [[] for _ in distances_m]
    t_labels = _segment_t_labels(seg)
    t_distances = {
        "TM": 42195,
        "THM": 21097.5,
        "T10": 10000,
        "T5": 5000,
        "T3": 3000,
        "T15": 1500,
        "T1": 1000,
        "T8": 800,
        "T6": 600,
        "T4": 400,
    }

    for t_label in t_labels:
        pr_seconds = _athlete_t_pr_seconds(athlete, t_label)
        target_pr_seconds = _athlete_target_t_pr_seconds(athlete, t_label)
        t_distance = t_distances.get(t_label)
        if pr_seconds and t_distance:
            seconds_per_km = float(pr_seconds) / (float(t_distance) / 1000.0)
            for index, distance_m in enumerate(distances_m):
                distance_time_candidates[index].append(seconds_per_km * (distance_m / 1000.0))
        if target_pr_seconds and t_distance:
            seconds_per_km = float(target_pr_seconds) / (float(t_distance) / 1000.0)
            for index, distance_m in enumerate(distances_m):
                distance_time_candidates[index].append(seconds_per_km * (distance_m / 1000.0))

    if any(distance_time_candidates):
        return _format_rep_time_range_parts(distance_time_candidates)

    part_zone_groups = _segment_compound_part_zone_labels(seg, distances_m)
    if part_zone_groups:
        for index, zones in enumerate(part_zone_groups):
            for zone in zones:
                speed = _main_zone_speed(athlete, zone, adjustments)
                try:
                    speed = float(speed or 0)
                except Exception:
                    speed = 0
                if speed > 0 and index < len(distances_m):
                    distance_time_candidates[index].append(distances_m[index] / speed)

        if any(distance_time_candidates):
            return _format_rep_time_range_parts(distance_time_candidates)

    zone_labels = _segment_zone_labels(seg)
    if not zone_labels:
        text = getattr(seg, "text", "") or ""
        fallback_zone = _zone_from_text(text, "")
        if fallback_zone:
            zone_labels.append(fallback_zone)

    for zone in zone_labels:
        speed = _main_zone_speed(athlete, zone, adjustments)
        try:
            speed = float(speed or 0)
        except Exception:
            speed = 0
        if speed > 0:
            for index, distance_m in enumerate(distances_m):
                distance_time_candidates[index].append(distance_m / speed)

    if any(distance_time_candidates):
        return _format_rep_time_range_parts(distance_time_candidates)

    return ""


def _segment_hr_label(athlete, seg):
    """Return configured heart-rate labels for the segment's Z1-Z5 zones."""
    if not athlete or not seg or getattr(seg, "type", "") == "MOB":
        return ""

    text = getattr(seg, "text", "") or ""
    zone_labels = _segment_zone_labels(seg)
    progressive_match = re.search(
        r"\bz\s*([0-6])\s*>\s*z?\s*([0-6])\b",
        text,
        re.IGNORECASE,
    )
    is_progressive = bool(progressive_match)
    if progressive_match:
        start_zone = int(progressive_match.group(1))
        end_zone = int(progressive_match.group(2))
        step = 1 if end_zone >= start_zone else -1
        zone_labels = [str(zone) for zone in range(start_zone, end_zone + step, step)]
    if not zone_labels:
        fallback_zone = _zone_from_text(text, "")
        if fallback_zone:
            zone_labels.append(fallback_zone)

    configured = dict(getattr(athlete, "zone_hr_bpm", {}) or {})
    from core.zones import z0_hr_limit
    configured.setdefault("0", z0_hr_limit(configured))
    if not isinstance(configured, dict):
        return ""

    labels = []
    for zone in zone_labels:
        zone = str(zone).strip()
        if zone not in {"0", "1", "2", "3", "4", "5"}:
            continue
        raw_value = configured.get(zone, configured.get(f"Z{zone}"))
        if raw_value is None:
            continue
        value = str(raw_value).strip()
        if not value:
            continue
        if value.isdigit() and zone in {"0", "1"}:
            if zone == "0":
                value = f"≤{value}"
            elif getattr(athlete, "display_split_z0_z1", False) and str(configured.get("0", "")).isdigit():
                value = f"{int(configured['0']) + 1}-{value}"
            else:
                value = f"<{value}"
        label = f"HR{value}"
        if label not in labels:
            labels.append(label)
    return "-->".join(labels) if is_progressive else "/".join(labels)


def _watch_actual_time_label(actual_loads, seg=None):
    """Return the measured min/km range for a Watch segment."""
    if not actual_loads:
        return ""
    if (str(getattr(seg, "type", "")).upper() in {"WU", "CD"}
            and str(getattr(getattr(seg, "slot", None), "source", "")) in {"watch_c", "watch_d", "watch_e", "watch_f"}):
        meters = seconds = 0.0
        for load in actual_loads:
            try:
                m, s = float(load.get("meters") or 0), float(load.get("seconds") or 0)
            except (TypeError, ValueError):
                continue
            if m > 0 and s > 0:
                meters += m
                seconds += s
        return _format_min_km_range([seconds * 1000 / meters]) if meters > 0 else ""
    measured = actual_loads
    # Type A/B can store short recovery laps in the same CORE bucket as the
    # work laps. For a repeated single-distance Main, exclude those from the
    # displayed repetition time; they remain available for totals/analysis.
    expected_distances = _segment_rep_distances_m(seg) if seg else []
    try:
        reps = int(getattr(seg, "reps", None) or 1)
    except Exception:
        reps = 1
    if len(expected_distances) == 1 and reps > 1 and not all(load.get("matched_rep") for load in actual_loads):
        target_distance = expected_distances[0]
        # A Watch slot can contain multiple Main sets (for example 10x200 m
        # followed by 4x150 m) in the same CORE bucket. Keep each pill's
        # timing tied to laps near that segment's own rep distance; a broad
        # half-distance cutoff mixed the short sets and recovery laps together.
        tolerance = max(25.0 if target_distance <= 50 else 20.0, target_distance * 0.25)
        expected_zones = {str(zone) for zone in _segment_zone_labels(seg)}
        work_loads = []
        for load in actual_loads:
            try:
                meters = float(load.get("meters") or 0)
            except (TypeError, ValueError, AttributeError):
                continue
            zone = str(load.get("zone") or "").strip()
            if (
                meters > 0
                and abs(meters - target_distance) <= tolerance
                and (not expected_zones or not zone or zone in expected_zones)
            ):
                work_loads.append(load)
        if work_loads:
            # Different short-distance Main sets can share CORE and even a
            # zone. Their chronology and planned rep count identify which
            # laps belong to this pill; ignore later sets and long recovery
            # laps without affecting the underlying Watch totals.
            measured = work_loads[:reps]
    duration_values = []
    pace_values = []
    for load in measured:
        try:
            meters = float(load.get("meters") or 0)
            seconds = float(load.get("seconds") or 0)
        except (TypeError, ValueError):
            continue
        if meters > 0 and seconds > 0:
            normalized = seconds
            if len(expected_distances) == 1 and reps > 1 and str(getattr(getattr(seg, "slot", None), "source", "")) != "watch_f":
                normalized = seconds * expected_distances[0] / meters
            duration_values.append(normalized)
            pace_values.append(seconds / (meters / 1000.0))
    duration_label = _format_rep_time_range(duration_values)
    pace_label = _format_min_km_range(pace_values)
    if (str(getattr(getattr(seg, "slot", None), "source", "")) in {"watch_c", "watch_d", "watch_e"}
            and not expected_distances and getattr(seg, "duration_s", None)):
        return pace_label
    if duration_label and pace_label:
        return f"{duration_label} ({pace_label})"
    return pace_label or duration_label


def _single_watch_rep_display(seg, actual_loads):
    """Render one measured Main rep without misleading range notation."""
    if str(getattr(seg, "type", "") or "").upper() != "CORE" or len(actual_loads) != 1:
        return ""
    try:
        reps = int(getattr(seg, "reps", None) or 1)
        meters = float(actual_loads[0].get("meters") or 0)
        seconds = float(actual_loads[0].get("seconds") or 0)
    except (TypeError, ValueError, AttributeError):
        return ""
    if reps != 1 or meters <= 0 or seconds <= 0:
        return ""
    planned = _segment_rep_distances_m(seg)
    distance = round(planned[0] if len(planned) == 1 else meters)
    duration = _format_rep_time_seconds(seconds)
    pace = _format_rep_time_seconds(seconds * 1000.0 / meters)
    return f"{distance}m - {duration} - {pace}/km" if duration and pace else ""


def _annotate_slot_segment_display_times(slot, athlete, *, day=None):
    from core.strength import is_pilates
    if not slot:
        return slot

    try:
        segments = slot.segments.all()
    except Exception:
        return slot

    source = str(getattr(slot, "source", ""))
    adjustments = dict(getattr(slot, "main_pace_adjustments", {}) or {})
    for zone, seconds in offsets_for_day(getattr(athlete, "temporary_zone_adjustment", None), day).items():
        adjustments[zone] = adjustments.get(zone, 0) + seconds
    ordered_rep_loads = {}
    if source in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        from core.watch_processing import processed_main_reps
        slot.watch_main_reps = processed_main_reps(slot)

        # Bind separate distance blocks to their own clock rows, including
        # a repeated distance block followed by single efforts.
        core_segments = [seg for seg in segments if str(getattr(seg, "type", "")).upper() == "CORE"]
        rows = slot.watch_main_reps if isinstance(slot.watch_main_reps, list) else []
        if source in {"watch_c", "watch_d", "watch_e", "watch_f"} and len(core_segments) >= 2:
            pairs = []
            offset = 0
            for seg in core_segments:
                distances = _segment_rep_distances_m(seg)
                try:
                    reps = int(getattr(seg, "reps", None) or 1)
                    planned = float(distances[0]) if len(distances) == 1 else 0
                    block = rows[offset:offset + reps]
                    loads = [{
                        "matched_rep": True,
                        "meters": float(row.get("measured_distance_m") or 0),
                        "seconds": float(row.get("measured_seconds") or row.get("seconds") or 0),
                        "average_hr": row.get("average_hr"),
                        "hr_tail": row.get("hr_tail"),
                    } for row in block if abs(planned - float(row.get("distance_m") or 0)) <= 1]
                except (TypeError, ValueError, AttributeError):
                    break
                if reps > 1 and not re.match(r"^\s*\d+\s*[×x*]\s*\d+(?:[.,]\d+)?\s*(?:km|m)\b",
                                              getattr(seg, "text", "") or "", re.I):
                    break
                if planned <= 0 or reps < 1 or len(loads) != reps or any(
                    load["meters"] <= 0 or load["seconds"] <= 0 for load in loads
                ):
                    break
                pairs.append((id(seg), loads))
                offset += reps
            if len(pairs) == len(core_segments) and offset == len(rows):
                ordered_rep_loads = dict(pairs)

    for seg in segments:
        text = getattr(seg, "text", "") or ""
        if seg.type == "ALT":
            parts = split_alternative_segments(text)
            seg.pilates_strength = bool(parts) and all(is_pilates(part) for part in parts)
            seg.alt_display_zone = compact_alternative_work_zone(text) if len(parts) == 1 else ""
            seg.alt_display_color_parts = ""
            if not seg.pilates_strength and not seg.alt_display_zone:
                weights = {}
                for zone, seconds in zone_durations(
                    text, getattr(seg, "zone", ""), getattr(seg, "duration_s", None) or 0, _ayc_text_duration_s,
                ):
                    if zone in "123456" and seconds > 0:
                        weights[zone] = weights.get(zone, 0) + seconds
                work = {zone: seconds for zone, seconds in weights.items() if zone != "1"}
                colors = work or weights
                seg.alt_display_zone = next(iter(colors), "")
                if colors:
                    seg.alt_display_color_parts = json.dumps(list(colors.items()), separators=(",", ":"))
            text = display_measured_alternative(text, getattr(seg, "watch_alternative_data", None) or {})
        if seg.type in {"ALT", "CORE2"}:
            text = display_long_durations(text)
        matched_loads = ordered_rep_loads.get(id(seg))
        single_match = matched_loads if matched_loads and len(matched_loads) == 1 else None
        actual_loads = single_match or _watch_segment_loads(seg)
        seg.flex_actual_loads_json = json.dumps(actual_loads, separators=(",", ":")) if actual_loads else ""
        # Only segments with measured Watch loads already carry actual timing.
        # A non-Main edit keeps the actual Main loads, while the edited WU/CD
        # (which has no measured load anymore) should still receive the normal
        # planned guidance.
        is_watch_segment = bool(matched_loads or actual_loads)
        single_rep_display = _single_watch_rep_display(seg, actual_loads) if is_watch_segment and source != "watch_f" else ""
        if matched_loads and len(matched_loads) > 1:
            seconds = sum(load["seconds"] for load in matched_loads)
            meters = sum(load["meters"] for load in matched_loads)
            label = (f"{_format_rep_time_seconds(seconds / len(matched_loads))} · "
                     f"{_format_min_km_range([seconds * 1000 / meters])}")
        else:
            label = (_watch_actual_time_label(actual_loads, seg) if is_watch_segment else
                     _segment_rep_time_label(athlete, seg, adjustments))
            if athlete and label and not is_watch_segment and seg.type == "CORE" and _segment_rep_distances_m(seg):
                if any(zone in adjustments for zone in _segment_zone_labels(seg)):
                    speeds = [_main_zone_speed(athlete, zone, adjustments) for zone in _segment_zone_labels(seg)]
                    pace_label = _format_min_km_range([1000 / speed for speed in speeds if speed])
                    if pace_label:
                        label = f"{label} · {pace_label}"
        hr_label = "" if is_watch_segment else _segment_hr_label(athlete, seg)
        display_labels = "; ".join(part for part in (label, hr_label) if part)
        seg.display_text = display_pause_times(
            single_rep_display or (f"{text} ({display_labels})" if text and display_labels else text)
        )
        if getattr(seg, "race_label", ""):
            seg.display_text = f"{seg.race_label} · {seg.display_text}"

    return slot


def _ayc_normalize_t_key(value):
    s = re.sub(r"\s+", "", (value or "").upper())
    mapping = {
        "T6": "600",
        "T600": "600",
        "600": "600",
        "T10": "10000",
        "T10000": "10000",
        "10000": "10000",
        "T5": "5000",
        "T5000": "5000",
        "5000": "5000",
        "T3": "3000",
        "T3000": "3000",
        "3000": "3000",
        "T15": "1500",
        "T1500": "1500",
        "1500": "1500",
        "T1": "1000",
        "T1000": "1000",
        "1000": "1000",
        "T8": "800",
        "T800": "800",
        "800": "800",
        "TM": "TM",
        "THM": "THM",
        "T4": "T4",
    }
    return mapping.get(s, "")


def _ayc_t_key(text):
    s = (text or "").upper()
    m = re.search(
        r"(?:^|[^A-Z0-9])(TM|THM|T\s*4|T\s*(?:10000|5000|3000|1500|1000|800|600|10|5|3|15|1|8|6))(?![A-Z0-9])",
        s,
    )
    return _ayc_normalize_t_key(m.group(1)) if m else ""


def _ayc_zone_for_t_key(t_key):
    mapping = {
        "TM": "2",
        "THM": "3",
        "10000": "4",
        "5000": "4",
        "3000": "4",
        "1500": "5",
        "1000": "5",
        "800": "5",
        "600": "5",
        "T4": "5",
    }
    return mapping.get(str(t_key or ""), "")


def _ayc_progressive_t_keys(text):
    s = (text or "").upper()
    m = re.search(
        r"(?:^|[^A-Z0-9])(TM|THM|T\s*4|T\s*(?:10000|5000|3000|1500|1000|800|600|10|5|3|15|1|8|6))(?:>|-)\s*"
        r"(TM|THM|T\s*4|T\s*(?:10000|5000|3000|1500|1000|800|600|10|5|3|15|1|8|6))(?![A-Z0-9])",
        s,
    )
    if not m:
        return None
    a = _ayc_normalize_t_key(m.group(1))
    b = _ayc_normalize_t_key(m.group(2))
    return _ayc_t_range_keys(a, b) if a and b and a != b else None


def _ayc_zone_range_keys(start_zone, end_zone):
    try:
        start = int(start_zone)
        end = int(end_zone)
    except (TypeError, ValueError):
        return []
    if start == end or start < 0 or start > 6 or end < 0 or end > 6:
        return []
    step = 1 if end > start else -1
    return [str(zone) for zone in range(start, end + step, step)]


def _ayc_t_range_keys(start_key, end_key):
    order = ["TM", "THM", "10000", "5000", "3000", "1500", "1000", "800", "600", "T4"]
    start = _ayc_normalize_t_key(start_key)
    end = _ayc_normalize_t_key(end_key)
    if not start or not end or start == end or start not in order or end not in order:
        return []
    start_index = order.index(start)
    end_index = order.index(end)
    step = 1 if end_index > start_index else -1
    return order[start_index:end_index + step:step]


def _ayc_split_meters(total_meters, count):
    count = int(count or 0)
    if count <= 0:
        return []
    base = float(total_meters or 0) / count
    return [base for _ in range(count)]


def _ayc_meters_from_value(value, unit):
    try:
        n = float(str(value or "0").replace(",", "."))
    except (TypeError, ValueError):
        n = 0.0
    return n * 1000 if str(unit or "m").lower() in ("km", "k") else n


def _ayc_text_duration_s(text):
    s = text or ""
    set_match = re.search(r"\b(\d+)\s*(?:x|\*)\s*\(([^)]+)\)", s, re.I)
    if set_match:
        reps = float(set_match.group(1))
        total = 0.0
        parts = [part.strip() for part in re.split(r"\s*-\s*", set_match.group(2) or "") if part.strip()]
        all_duration = bool(parts)
        for part in parts:
            seconds = 0.0
            tm = re.match(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$", part)
            if tm:
                a = int(tm.group(1))
                b = int(tm.group(2))
                c = tm.group(3)
                seconds = (a * 3600) + (b * 60) + int(c) if c is not None else (a * 60) + b
            else:
                sm = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:\"|sec\b|s\b)\s*$", part, re.I)
                if sm:
                    seconds = float(sm.group(1).replace(",", "."))
            if not seconds:
                mm = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:'|min\b)\s*$", part, re.I)
                if mm:
                    seconds = float(mm.group(1).replace(",", ".")) * 60
            if not seconds:
                all_duration = False
                break
            total += seconds
        if all_duration and total > 0:
            return reps * total

    m = re.search(r"(\d+)\s*(?:x|\*)\s*(\d+(?:[.,]\d+)?)\s*(?:'|min\b)", s, re.I)
    if m:
        return float(m.group(1)) * float(m.group(2).replace(",", ".")) * 60
    m = re.search(r"(\d+)\s*(?:x|\*)\s*(\d+(?:[.,]\d+)?)\s*(?:\"|sec\b|s\b)", s, re.I)
    if m:
        return float(m.group(1)) * float(m.group(2).replace(",", "."))
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:'|min\b)", s, re.I)
    if m:
        return float(m.group(1).replace(",", ".")) * 60
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:\"|sec\b|s\b)", s, re.I)
    return float(m.group(1).replace(",", ".")) if m else 0.0


def _ayc_base_distance_m(text):
    s = text or ""
    m = re.search(r"(\d+)\s*(?:x|\*)\s*\(?\s*(\d+)\s*(?:x|\*)\s*(\d+(?:[.,]\d+)?)\s*(km|k|m)\s*\)?", s, re.I)
    if m:
        return float(m.group(1)) * float(m.group(2)) * _ayc_meters_from_value(m.group(3), m.group(4))
    m = re.search(r"(\d+)\s*(?:x|\*)\s*(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", s, re.I)
    if m:
        return float(m.group(1)) * _ayc_meters_from_value(m.group(2), m.group(3))
    m = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", s, re.I)
    return _ayc_meters_from_value(m.group(1), m.group(2)) if m else 0.0


def _ayc_compound_loads(text, fallback_zone):
    s = text or ""
    match = re.search(r"\b(\d+)\s*[x*×]\s*\(([^()]+)(?:\)|$)", s, re.I)
    if not match:
        return None
    reps = float(match.group(1))
    parts = [part for part in re.split(r"\s*[-+]\s*", match.group(2) or "") if part]
    if len(parts) < 2:
        return None

    loads = []
    for part in parts:
        dm = re.search(r"(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", part, re.I)
        if not dm:
            return None
        zm = re.search(r"\bz\s*([0-6])\b", part, re.I)
        part_t_key = _ayc_t_key(part)
        t_key = part_t_key or ("" if zm else _ayc_t_key(s))
        loads.append({
            "zone": zm.group(1) if zm else (_ayc_zone_for_t_key(t_key) or fallback_zone),
            "meters": reps * _ayc_meters_from_value(dm.group(1), dm.group(2)),
            "t_key": t_key,
            "race": bool(re.search(r"race", s, re.I)),
        })
    return loads


def _ayc_pause_distance_m(text, reps, athlete=None, pause_mode=None, zone="1"):
    """Return active-pause distance in Z1 for one training segment."""
    return active_pause_distance_m(
        text,
        reps,
        _zone_speed_mps(athlete, "Z" + zone),
        pause_mode,
    )


def _ayc_slot_loads_for_totals(slot, athlete=None, pause_mode=None):
    if not slot:
        return []

    pause_zone = "0" if getattr(slot, "running_zero_zone", False) else "1"
    watch_source = str(getattr(slot, "source", "") or "") in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}
    actual_segment_types = set()
    if watch_source:
        watch_loads = getattr(slot, "watch_loads", None)
        if isinstance(watch_loads, list):
            from core.watch_processing import align_watch_loads, is_walking_load
            boundary_text = {str(seg.type).upper(): str(seg.text or "") for seg in slot.segments.all()
                             if str(seg.type).upper() in {"WU", "CD"}}
            watch_loads = align_watch_loads(watch_loads, boundary_text.get("WU", ""), boundary_text.get("CD", ""))
            actual = []
            for load in watch_loads:
                if (not isinstance(load, dict)
                        or str(load.get("segment", "")).upper() in {"CORE2", "IGNORE"}):
                    continue
                try:
                    meters = float(load.get("meters") or 0)
                    seconds = float(load.get("seconds") or 0)
                except (TypeError, ValueError):
                    continue
                if meters <= 0 or seconds <= 0:
                    continue
                segment_type = str(load.get("segment") or "CORE").upper()
                sprint_rep = segment_type == "SPR" and load.get("work_rep") is True
                actual.append({
                    "segment": segment_type,
                    "zone": "6" if sprint_rep else str(load.get("zone") or "1"),
                    "meters": meters,
                    "seconds": seconds,
                    "t_key": str(load.get("t_key") or ""),
                    "race": bool(load.get("race")),
                })
            if actual:
                actual_segment_types = {load["segment"] for load in actual}
                # Keep segment coverage even when every lap is walking: the
                # planned text must not add the excluded distance back again.
                loads = [load for load in actual if not is_walking_load(load["meters"], load["seconds"])]
            else:
                loads = []
        else:
            loads = []
    else:
        loads = []

    try:
        segments = slot.segments.all()
    except Exception:
        return []

    for seg in segments:
        seg_type = (getattr(seg, "type", "") or "").upper()
        if seg_type == "CORE2":
            from core.strength import strength_duration_s
            strength_seconds = strength_duration_s(getattr(seg, "text", ""))
            if strength_seconds:
                loads.append({"kind": "alt", "zone": "7", "seconds": strength_seconds})
            continue
        if seg_type in ("MOB", "TECH"):
            continue
        # Actual Watch laps take precedence for the segment they belong to;
        # edited/non-measured segments are calculated from their current text.
        if seg_type in actual_segment_types:
            continue

        text = getattr(seg, "text", "") or ""
        if seg_type in {"CORE", "CORE2"}:
            main_parts = split_main_segments(text)
            if len(main_parts) > 1:
                for main_part in main_parts:
                    part_segment = _virtual_segment_from_text(seg_type, main_part)
                    part_slot = _VirtualSlot([part_segment])
                    part_slot.running_zero_zone = getattr(slot, "running_zero_zone", False)
                    loads.extend(_ayc_slot_loads_for_totals(part_slot, athlete, pause_mode))
                continue
        special = (getattr(seg, "special", "") or "").upper()
        is_race = special in ("RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING") or bool(re.search(r"race", text, re.I))
        fallback_zone = (str(getattr(seg, "zone", "") or "").strip() or ("4" if is_race else "1"))

        if seg_type == "ALT":
            from core.alternative import segment_zone_durations
            for zone, seconds in segment_zone_durations(seg,_ayc_text_duration_s):
                loads.append({"kind":"alt", "zone":zone, "seconds":seconds})
            continue

        pause_m = _ayc_pause_distance_m(
            text,
            getattr(seg, "reps", 1),
            athlete=athlete,
            pause_mode=pause_mode, zone=pause_zone,
        )
        if pause_m > 0:
            loads.append({"zone": pause_zone, "meters": pause_m, "t_key": "", "race": False})

        compound = _ayc_compound_loads(text, fallback_zone)
        if compound:
            for load in compound:
                load["race"] = bool(is_race or load.get("race"))
                loads.append(load)
            continue

        reps = float(getattr(seg, "reps", None) or 1)
        distance_m = float(getattr(seg, "distance_m", None) or 0)
        duration_s = float(implicit_timed_set_seconds(text) or getattr(seg, "duration_s", None) or 0)
        norm_m = float(getattr(seg, "norm_distance_m", None) or 0)

        meters = 0.0
        if duration_s:
            speed = float(_zone_speed_mps(athlete, f"Z{fallback_zone}") or 0)
            meters = duration_s * speed if speed > 0 else 0
        if not meters:
            meters = norm_m
        if not meters and distance_m:
            meters = reps * distance_m
        if not meters:
            meters = _ayc_base_distance_m(text)
        if not meters:
            parsed_duration = _ayc_text_duration_s(text)
            speed = float(_zone_speed_mps(athlete, f"Z{fallback_zone}") or 0)
            meters = parsed_duration * speed if speed > 0 else 0
        if not meters:
            continue

        progressive = re.search(r"\bz\s*([0-6])\s*(?:>|-)\s*z?\s*([0-6])\b", text, re.I)
        t_range = _ayc_progressive_t_keys(text)
        data_t_key = _ayc_normalize_t_key(getattr(seg, "t_type", "") or "")
        t_key = data_t_key or _ayc_t_key(text)

        if progressive and progressive.group(1) != progressive.group(2):
            zone_range = _ayc_zone_range_keys(progressive.group(1), progressive.group(2))
            t_keys = t_range or []
            for index, zone in enumerate(zone_range):
                loads.append({
                    "zone": zone,
                    "meters": _ayc_split_meters(meters, len(zone_range))[index],
                    "t_key": t_keys[index] if index < len(t_keys) else t_key,
                    "race": is_race,
                })
            continue

        if t_range:
            for index, range_t_key in enumerate(t_range):
                loads.append({
                    "zone": _ayc_zone_for_t_key(range_t_key) or fallback_zone,
                    "meters": _ayc_split_meters(meters, len(t_range))[index],
                    "t_key": range_t_key,
                    "race": is_race,
                })
            continue

        loads.append({"zone": fallback_zone, "meters": meters, "t_key": t_key, "race": is_race})

    return loads


def _ayc_slot_session_km(slot, athlete=None, pause_mode=None):
    """Return planned running distance for a session, excluding Alternative."""
    loads = _ayc_slot_loads_for_totals(slot, athlete, pause_mode)
    meters = sum(
        float(load.get("meters") or 0)
        for load in loads
        if load.get("kind") != "alt"
    )
    return _format_km(round(meters)) if meters > 0 else ""


def _ayc_slot_session_zones(slot, athlete=None, pause_mode=None):
    """Return non-zero running distance per zone for the session header."""
    totals = {str(zone): 0.0 for zone in range(0, 7)}
    for load in _ayc_slot_loads_for_totals(slot, athlete, pause_mode):
        if load.get("kind") == "alt":
            continue
        zone = str(load.get("zone") or "")
        if zone == "0" and not getattr(athlete, "display_split_z0_z1", False):
            zone = "1"
        if zone not in totals:
            continue
        try:
            totals[zone] += float(load.get("meters") or 0)
        except (TypeError, ValueError):
            continue
    return [
        {"zone": zone, "km": f"{meters / 1000:.1f}"}
        for zone, meters in totals.items()
        if meters > 0
    ]


def _ayc_slot_session_alt_zones(slot, athlete=None, pause_mode=None):
    """Alternative minutes per zone, separate from measured running km."""
    totals = {str(zone): 0.0 for zone in range(1, 7)}
    for load in _ayc_slot_loads_for_totals(slot, athlete, pause_mode):
        if load.get('kind') != 'alt':
            continue
        zone = str(load.get('zone') or '')
        if zone in totals:
            totals[zone] += float(load.get('seconds') or 0) / 60
    return [{'zone': zone, 'minutes': f'{minutes:.1f}'.rstrip('0').rstrip('.')}
            for zone, minutes in totals.items() if minutes > 0]


@transaction.atomic
def _save_athlete_slot_override(request, athlete, d, slot_index, slot_text):
    def base_trainer_plan_assigned_for_day(plan):
        if not plan:
            return False
        candidate_slots = (
            AthleteBasePlanningSlot.objects
            .filter(
                block__athlete=athlete,
                block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
                mode=AthleteBasePlanningSlot.MODE_TRAINER,
                trainer_plan=plan,
                weekday=d.weekday(),
                slot_index=slot_index,
            )
            .select_related("block")
        )
        return any(
            getattr(slot.block, "effective_from", date(1900, 1, 1)) <= d
            and _base_block_covers_day(slot.block, d)
            for slot in candidate_slots
        )

    if request.user.is_staff:
        owned_plans = list(_filter_owned(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request))
        # A shared edit grant is tied to the selected athlete's owner, not
        # necessarily to the currently selected dashboard owner.
        requested_plan_id = (request.POST.get("plan") or request.GET.get("plan") or "").strip()
        if requested_plan_id.isdigit():
            requested_plan = TrainingPlan.objects.filter(id=int(requested_plan_id)).first()
            if (
                requested_plan
                and _can_edit_coach_owner(request, requested_plan.owner_id)
                and requested_plan not in owned_plans
            ):
                owned_plans.append(requested_plan)
    else:
        owned_plans = list(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"))

    base_slot = None
    existing_override = None
    selected_plan = None
    requested_plan_id = (request.POST.get("plan") or request.GET.get("plan") or "").strip()

    # AYC cells can display a Watch slot through the athlete's Flex Planner
    # while their data-plan-id still points at the underlying source plan.
    # Prefer the actual Watch override for this athlete/day/slot so a manual
    # edit changes the slot that supplies the visible text and actual loads.
    watch_override = (
        TrainingSlot.objects
        .filter(
            athlete=athlete,
            date=d,
            slot_index=slot_index,
            source__in={"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"},
        )
        .select_related("plan")
        .order_by("-updated_at", "-id")
        .first()
    )
    if watch_override and any(plan.id == watch_override.plan_id for plan in owned_plans):
        selected_plan = watch_override.plan
        existing_override = watch_override

    # Older Watch imports could have been stored as a shared source slot.
    # In that case never mutate the shared training: create the athlete's
    # planned override in the same plan so it hides the actual Watch loads.
    watch_source = None
    if not selected_plan:
        watch_source = (
            TrainingSlot.objects
            .filter(
                athlete__isnull=True,
                date=d,
                slot_index=slot_index,
                source__in={"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"},
            )
            .select_related("plan")
            .order_by("-updated_at", "-id")
            .first()
        )
        if watch_source and any(plan.id == watch_source.plan_id for plan in owned_plans):
            selected_plan = watch_source.plan

    if not selected_plan and requested_plan_id.isdigit():
        for plan in owned_plans:
            if plan.id != int(requested_plan_id):
                continue
            if not _is_flex_planner_plan(plan):
                try:
                    if (
                        athlete.id not in plan.targeted_athlete_ids()
                        and not base_trainer_plan_assigned_for_day(plan)
                    ):
                        continue
                except Exception:
                    continue
                if plan.start_date and plan.start_date > d:
                    continue
                if plan.end_date and plan.end_date < d:
                    continue
            selected_plan = plan
            break

    if not selected_plan:
        for plan in owned_plans:
            if (
                athlete.id not in plan.targeted_athlete_ids()
                and not base_trainer_plan_assigned_for_day(plan)
            ):
                continue

            existing_override = TrainingSlot.objects.filter(
                plan=plan,
                date=d,
                slot_index=slot_index,
                athlete=athlete,
            ).first()

            base_slot = TrainingSlot.objects.filter(
                plan=plan,
                date=d,
                slot_index=slot_index,
                athlete__isnull=True,
            ).first()

            if existing_override or base_slot:
                selected_plan = plan
                break

    if selected_plan and not existing_override and not base_slot:
        existing_override = TrainingSlot.objects.filter(
            plan=selected_plan, athlete=athlete, date=d, slot_index=slot_index).first()
        base_slot = TrainingSlot.objects.filter(
            plan=selected_plan, athlete__isnull=True, date=d, slot_index=slot_index).first()
    source_slot = existing_override or base_slot
    if watch_source and selected_plan and selected_plan.id == watch_source.plan_id and not source_slot:
        source_slot = watch_source
    if not source_slot and not selected_plan:
        return

    calendar_race_segments = []
    if slot_index == 2:
        calendar_race_slot = _calendar_race_slots([athlete.id], d, d + timedelta(days=1)).get((athlete.id, d))
        if calendar_race_slot:
            calendar_race_segments = list(calendar_race_slot.segments.all())

    from core.views.training_photos import prepare_photo
    from core.models import TrainingPhoto
    source_mob = source_slot.segments.filter(type="MOB").first() if source_slot else None
    photo_ids = [key for key in getattr(source_mob, "photo_ids", []) or []
                 if key not in request.POST.getlist("remove_mob_photo")]
    uploads = request.FILES.getlist("mob_photos")
    if len(photo_ids) + len(uploads) > 5:
        raise ValueError("You can attach up to 5 photos per training.")
    prepared_photos = [prepare_photo(upload) for upload in uploads]
    source_strength = source_slot.segments.filter(type="CORE2").first() if source_slot else None
    strength_photo_ids = [key for key in getattr(source_strength, "photo_ids", []) or []
                          if key not in request.POST.getlist("remove_strength_photo")]
    strength_uploads = request.FILES.getlist("strength_photos")
    if len(photo_ids) + len(uploads) + len(strength_photo_ids) + len(strength_uploads) > 5:
        raise ValueError("You can attach up to 5 photos per training.")
    prepared_strength_photos = [prepare_photo(upload) for upload in strength_uploads]


    watch_sources = {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}
    original_source = str(getattr(source_slot, "source", "") or "")
    original_watch_loads = list(getattr(source_slot, "watch_loads", []) or [])
    original_core_text = " // ".join(
        str(getattr(segment, "text", "") or "").strip()
        for segment in source_slot.segments.filter(type="CORE").order_by("order", "id")
    ) if source_slot else ""

    def _normalise_main_text(value):
        return re.sub(r"\s+", " ", str(value or "").strip()).casefold()

    requested_core_text = request.POST.get("core_text", "")
    # WU/CD/Sprint/Alternative edits must not detach the measured Main laps.
    # A changed Main is deliberately treated as a planned override instead.
    keep_watch_main = (
        original_source in watch_sources
        and bool(original_core_text)
        and _normalise_main_text(original_core_text) == _normalise_main_text(requested_core_text)
    )
    preserved_watch_loads = [
        load for load in original_watch_loads
        if isinstance(load, dict)
        and (
            str(load.get("segment") or "CORE").upper() in {"CORE", "IGNORE"}
            or any(
                str(load.get("segment") or "CORE").upper() == segment_type
                and _normalise_main_text(request.POST.get(field_name, ""))
                == _normalise_main_text(" // ".join(
                    str(segment.text or "") for segment in source_slot.segments.filter(type=segment_type).order_by("order", "id")
                ))
                for segment_type, field_name in (("WU", "wu_text"), ("CD", "cd_text"), ("SPR", "sprint_text"))
            )
        )
    ]
    override_source = original_source if keep_watch_main else "planned"
    override_watch_loads = preserved_watch_loads if keep_watch_main else []

    override_slot, _ = TrainingSlot.objects.update_or_create(
        plan=source_slot.plan if source_slot else selected_plan,
        date=d,
        slot_index=slot_index,
        athlete=athlete,
        defaults={"source": override_source, "watch_loads": override_watch_loads,
                  "main_pace_adjustments": getattr(source_slot, "main_pace_adjustments", {})},
    )

    # ``update_or_create`` only applies defaults when it creates a row. Keep
    # actual Main laps for non-Main edits, or clear them when Main changed.
    if override_slot.source != override_source or override_slot.watch_loads != override_watch_loads:
        override_slot.source = override_source
        override_slot.watch_loads = override_watch_loads
        override_slot.save(update_fields=["source", "watch_loads", "updated_at"])

    from core.segment_order import normalize_segment_order, apply_segment_order
    submitted_segment_order = None
    if _is_ayc_coach_user(request.user) or athlete.diary_segment_reordering_enabled:
        submitted_segment_order = request.POST.get("segment_order")
    segment_order = normalize_segment_order(submitted_segment_order or getattr(source_slot, "segment_order", None))

    override_slot.segments.all().delete()
    for prepared in prepared_photos:
        photo = TrainingPhoto.objects.create(owner=override_slot.plan.owner, **prepared)
        photo_ids.append(str(photo.pk))

    for prepared in prepared_strength_photos:
        photo = TrainingPhoto.objects.create(owner=override_slot.plan.owner, **prepared)
        strength_photo_ids.append(str(photo.pk))

    fields = [
        ("WU", request.POST.get("wu_text", ""), "0"),
        ("MOB", request.POST.get("mob_text", ""), "1"),
        ("SPR", request.POST.get("sprint_text", ""), "6"),
        ("CORE", request.POST.get("core_text", ""), "1"),
        ("CORE2", request.POST.get("core2_text", ""), "1"),
        ("ALT", request.POST.get("alt_text", ""), "1"),
        ("CD", request.POST.get("cd_text", ""), "0"),
    ]
    selected_standard_strength = None
    standard_strength_id = (request.POST.get("standard_strength_id") or "").strip()
    if standard_strength_id.isdigit():
        selected_standard_strength = (
            StandardStrengthProgram.objects
            .filter(owner=_active_coach_user(request))
            .filter(id=int(standard_strength_id))
            .first()
        )

    has_field_text = any((value or "").strip() for _, value, _ in fields) or bool(selected_standard_strength or photo_ids or strength_photo_ids)

    if not has_field_text and (slot_text or "").strip():
        fields = [("CORE", slot_text, "1")]
    elif has_field_text:
        core_text = (request.POST.get("core_text") or "").strip()
        wu_text = request.POST.get("wu_text") or ""
        cd_text = request.POST.get("cd_text") or ""
        if core_text:
            wu_text, cd_text = apply_auto_wucd_texts(athlete, source_slot.plan if source_slot else selected_plan, core_text, wu_text.strip(), cd_text.strip())
            fields = [
                ("WU", wu_text, "1"),
                ("MOB", request.POST.get("mob_text", ""), "1"),
                ("SPR", request.POST.get("sprint_text", ""), "6"),
                ("CORE", core_text, "1"),
                ("CORE2", request.POST.get("core2_text", ""), "1"),
                ("ALT", request.POST.get("alt_text", ""), "1"),
                ("CD", cd_text, "1"),
            ]

    now = timezone.now()
    order = 1

    for segment_type, value, default_zone in (
        (segment_type, part, default_zone)
        for segment_type, value, default_zone in fields
        for part in (split_main_segments(value, split_hyphens=False) if segment_type == "SPR" else [value])
    ):
        raw_text = (value or "").strip()
        if not raw_text and not (segment_type == "MOB" and (selected_standard_strength or photo_ids)) and not (segment_type == "CORE2" and strength_photo_ids):
            continue

        if segment_type == "CORE2":
            TrainingSegment.objects.create(slot=override_slot, order=order, type="CORE2", text=raw_text, zone="", photo_ids=strength_photo_ids)
            order += 1
            continue

        if segment_type == "CORE":
            if calendar_race_segments:
                for race_segment in calendar_race_segments:
                    TrainingSegment.objects.create(
                        slot=override_slot,
                        order=order,
                        type="CORE",
                        text=race_segment.text,
                        zone=race_segment.zone,
                        special=race_segment.special,
                        reps=race_segment.reps,
                        distance_m=race_segment.distance_m,
                        duration_s=race_segment.duration_s,
                        norm_distance_m=race_segment.norm_distance_m,
                        parse_ok=True,
                        parsed_at=now,
                    )
                    order += 1
                continue

            parts = []
            for core_part in split_main_segments(raw_text):
                parts.extend(_expand_repeated_core_set_parts(core_part))

            for part in parts:
                zone_range_parts = _core_zone_range_parts(part)
                t_range_parts = None if zone_range_parts else _core_t_range_parts(part)
                range_parts = zone_range_parts or t_range_parts

                if range_parts:
                    source_parse = range_parts["source_parse"]
                    seg = TrainingSegment.objects.create(
                        slot=override_slot,
                        order=order,
                        type="CORE",
                        text=range_parts["source_text"],
                    )
                    seg.parse_ok = True
                    seg.parse_message = source_parse.message
                    if hasattr(seg, "t_type"):
                        seg.t_type = source_parse.t_type or ""
                    seg.zone = str(source_parse.zone) if source_parse.zone is not None else ""
                    seg.reps = int(source_parse.reps or 1)
                    seg.distance_m = source_parse.rep_distance_m if source_parse.rep_distance_m is not None else source_parse.distance_m
                    seg.duration_s = source_parse.duration_s
                    seg.norm_distance_m = None if source_parse.duration_s is not None else _compute_norm_distance_m(seg)
                    seg.parsed_at = now
                    seg.save()
                    order += 1
                    continue

                seg = TrainingSegment.objects.create(
                    slot=override_slot,
                    order=order,
                    type="CORE",
                    text=part,
                )
                parsed = _parse_core_segment_text(part)
                if parsed and parsed.ok:
                    _apply_parse_to_segment(seg, parsed)
                    seg.parsed_at = now
                    seg.save()
                else:
                    seg.zone = _zone_from_text(part, default_zone)
                    seg.t_type = _t_type_from_text(part)
                    seg.parse_ok = False
                    seg.parsed_at = now
                    seg.save()
                order += 1

            continue

        if segment_type == "ALT":
            for alt_part in split_alternative_segments(raw_text):
                parsed = parse_segment_text(alt_part, zone_required=False)
                seg = TrainingSegment.objects.create(
                    slot=override_slot,
                    order=order,
                    type="ALT",
                    text=alt_part,
                )
                if parsed and parsed.ok:
                    _apply_parse_to_segment(seg, parsed)
                    seg.distance_m = None
                    seg.norm_distance_m = None
                    seg.parsed_at = now
                    seg.save()
                else:
                    seg.zone = _zone_from_text(alt_part, default_zone)
                    seg.parse_ok = False
                    seg.parsed_at = now
                    seg.save()
                order += 1
            continue

        parse_text = raw_text
        if segment_type == "SPR":
            parse_text = f"{raw_text} Z6" if not re.search(r"\bz\s*[0-6]\b", raw_text, re.IGNORECASE) else raw_text

        parsed = parse_segment_text(
            parse_text,
            zone_required=segment_type not in {"WU", "CD"},
        )

        seg = TrainingSegment.objects.create(
            slot=override_slot,
            order=order,
            type=segment_type,
            text=raw_text,
        )
        if segment_type == "MOB":
            seg.photo_ids = photo_ids
            if selected_standard_strength:
                seg.standard_strength_program = selected_standard_strength

        if parsed and parsed.ok:
            _apply_parse_to_segment(seg, parsed)
            if segment_type in {"WU", "CD"}:
                seg.zone = _zone_from_text(raw_text, "0")
            if segment_type == "SPR":
                seg.zone = "6"
                seg.norm_distance_m = None if seg.duration_s is not None else _compute_norm_distance_m(seg)
            seg.parsed_at = now
            seg.save()
        else:
            seg.zone = _zone_from_text(raw_text, "0" if segment_type in {"WU", "CD"} else default_zone)
            seg.t_type = _t_type_from_text(raw_text)
            seg.parse_ok = False
            seg.parsed_at = now
            seg.save()

        order += 1

    apply_segment_order(override_slot, segment_order)
    save_processed_main_reps(override_slot)


def _evaluation_lactate_response(request, athlete, is_coach, action):
    visibility = evaluation_visibility_for_request(request, athlete.owner, athlete_self=not is_coach)
    if not athlete.training_reports_enabled or not visibility["training"]:
        return JsonResponse({}, status=403)
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
        slot = int(request.POST.get("slot_index", ""))
        if slot not in (1, 2):
            raise ValueError
    except ValueError:
        return JsonResponse({}, status=400)
    logs = EvaluationLactateLog.objects.filter(athlete=athlete, date=day, slot_index=slot)
    if action == "list":
        return JsonResponse({"rows": logs.values_list("rows", flat=True).first() or []})
    if action != "save":
        return JsonResponse({}, status=400)
    if ((is_coach and not _can_edit_coach_owner(request, athlete.owner_id))
            or (not is_coach and day > timezone.localdate() and not athlete.extended_edit_rights)):
        return JsonResponse({}, status=403)

    limits = {"lactate": 12, "rpe": 12, "comment": 500, "length": 12, "speed": 20, "hr": 6, "end_hr": 6}
    try:
        raw = request.POST.get("rows", "")
        if len(raw) > 240000:
            raise ValueError
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 200:
            raise ValueError
        cleaned = {}
        for row in rows:
            if not isinstance(row, dict) or set(row) - (limits.keys() | {"rep"}):
                raise ValueError
            rep = row.get("rep")
            if type(rep) is not int or not 1 <= rep <= 200 or rep in cleaned:
                raise ValueError
            values = {}
            for field, limit in limits.items():
                value = row.get(field, "")
                if not isinstance(value, str) or len(value) > limit:
                    raise ValueError
                value = value.strip()
                if value and field in {"lactate", "rpe", "length", "hr", "end_hr"}:
                    if not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", value):
                        raise ValueError
                    if field == "rpe" and Decimal(value.replace(",", ".")) > 10:
                        raise ValueError
                if value:
                    values[field] = value
            cleaned[rep] = values
    except (TypeError, ValueError):
        return JsonResponse({"error": "Check the numeric fields and use an RPE from 0 to 10."}, status=400)
    result = [{"rep": rep, **values} for rep, values in sorted(cleaned.items()) if values]
    EvaluationLactateLog.objects.update_or_create(
        athlete=athlete, date=day, slot_index=slot, defaults={"rows": result},
    )
    return JsonResponse({"rows": result})


def _evaluation_reaction_response(request, athlete, is_coach, action):
    visibility = evaluation_visibility_for_request(request, athlete.owner, athlete_self=not is_coach)
    if not athlete.training_reports_enabled or not visibility["training"]:
        return JsonResponse({}, status=403)
    reactions = EvaluationReaction.objects.filter(evaluation__athlete=athlete)
    if action == "read":
        if is_coach:
            return JsonResponse({}, status=403)
        ids = request.POST.getlist("reaction_id")
        if not ids or len(ids) > 50 or any(not value.isascii() or not value.isdigit() or len(value) > 18 for value in ids):
            return JsonResponse({}, status=400)
        reactions.filter(pk__in=ids, read_at__isnull=True).update(read_at=timezone.now())
        return JsonResponse({})
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
        slot = int(request.POST.get("slot_index", ""))
        if slot not in (1, 2):
            raise ValueError
    except ValueError:
        return JsonResponse({}, status=400)
    if action == "create":
        if not is_coach or not _can_edit_coach_owner(request, athlete.owner_id):
            return JsonResponse({}, status=403)
        body = request.POST.get("reaction_text", "").strip()
        if not body or len(body) > 2000:
            return JsonResponse({"error": "Enter a reply of up to 2000 characters."}, status=400)
        with transaction.atomic():
            evaluation, _ = AthleteDayCheck.objects.get_or_create(
                athlete=athlete, date=day, slot_index=slot, defaults={"updated_by": request.user},
            )
            EvaluationReaction.objects.create(
                evaluation=evaluation, author=request.user,
                initials=EvaluationReaction.author_initials(request.user), text=body,
            )
    elif action != "list":
        return JsonResponse({}, status=400)
    session_reactions = reactions.filter(evaluation__date=day, evaluation__slot_index=slot).select_related("author").order_by("pk")
    return JsonResponse({"reactions": [
        {"initials": reaction.display_initials, "text": reaction.text} for reaction in session_reactions
    ]})


@login_required
def athlete_year_calendar_view(request):
    is_ayc_coach = _is_ayc_coach_user(request.user)
    simple_diary_view = bool(is_ayc_coach and request.GET.get("simple") == "1")
    if request.method == "POST":
        date_str = request.POST.get("date")
        text = request.POST.get("comment", "")
        check_status = request.POST.get("check_status")
        toggle_check = request.POST.get("toggle_check")
        report_submit = request.POST.get("report_submit")
        week_report_submit = request.POST.get("week_report_submit")
        daily_vitals_submit = request.POST.get("daily_vitals_submit")
        week_start_raw = request.POST.get("week_start")
        slot_index_raw = request.POST.get("slot_index")
        athlete = None

        if is_ayc_coach:
            athlete_id = request.POST.get("athlete") or request.GET.get("athlete")
            if athlete_id:
                try:
                    athlete = _filter_accessible(Athlete.objects.all(), request).get(id=int(athlete_id))
                except Exception:
                    athlete = None
        else:
            athlete = _athlete_for_user(request.user)

        if athlete is None:
            return HttpResponse("", status=403)

        if request.POST.get("week_report_notice_read"):
            visibility = evaluation_visibility_for_request(request, athlete.owner, athlete_self=True)
            if is_ayc_coach or not athlete.week_report_enabled or not visibility["week"]:
                return JsonResponse({}, status=403)
            try:
                token = UUID(request.POST["week_report_notice_read"])
            except ValueError:
                return JsonResponse({}, status=400)
            AthleteWeekReport.objects.filter(athlete=athlete, trainer_comment_notice=token).update(trainer_comment_notice=None)
            return JsonResponse({})

        reaction_action = request.POST.get("evaluation_reaction")
        if reaction_action:
            return _evaluation_reaction_response(request, athlete, is_ayc_coach, reaction_action)
        lactate_action = request.POST.get("evaluation_lactate")
        if lactate_action:
            return _evaluation_lactate_response(request, athlete, is_ayc_coach, lactate_action)

        if athlete and date_str:
            try:
                d = date.fromisoformat(date_str)
                today = date.today()
                slot_text = request.POST.get("slot_text")
                evaluation_visibility = evaluation_visibility_for_request(
                    request,
                    athlete.owner,
                    athlete_self=not is_ayc_coach,
                )

                if week_report_submit is not None and not evaluation_visibility["week"]:
                    return HttpResponse("", status=403)
                if daily_vitals_submit is not None and not evaluation_visibility["vitals"]:
                    return HttpResponse("", status=403)
                if (check_status is not None or toggle_check is not None or report_submit is not None) and not evaluation_visibility["training"]:
                    return HttpResponse("", status=403)
                if slot_text is None and week_report_submit is None and daily_vitals_submit is None and check_status is None and toggle_check is None and report_submit is None and not evaluation_visibility["training"]:
                    return HttpResponse("", status=403)

                # Shared coaches retain the AYC editing rules of their
                # selected coach: view-only access must never write, while
                # edit access may change past, current, and future training.
                coach_can_edit_training = bool(
                    is_ayc_coach
                    and _can_edit_coach_owner(request, athlete.owner_id)
                )
                if is_ayc_coach and not coach_can_edit_training:
                    return HttpResponse("", status=403)

                if slot_text is not None:
                    if (
                        d > today
                        and not is_ayc_coach
                        and not getattr(athlete, "extended_edit_rights", False)
                    ):
                        return HttpResponse("", status=204)

                    try:
                        slot_index = int(slot_index_raw)
                    except Exception:
                        slot_index = 1

                    try:
                        _save_athlete_slot_override(request, athlete, d, slot_index, slot_text)
                    except ValueError as error:
                        return HttpResponse(str(error), status=400, content_type="text/plain")
                    _invalidate_stats_cache()

                elif week_report_submit is not None:
                    try:
                        week_start = date.fromisoformat(week_start_raw or "")
                    except Exception:
                        week_start = d - timedelta(days=d.weekday())

                    field = (request.POST.get("field") or "").strip()
                    value = (request.POST.get("value") or "").strip()
                    is_coach_user = is_ayc_coach
                    allowed_fields = {"match_report", "injuries"}
                    if is_coach_user:
                        allowed_fields.add("comm_trainer")
                    else:
                        allowed_fields.add("comm_athlete")

                    if field not in allowed_fields or not athlete.week_report_enabled:
                        return HttpResponse("", status=403)
                    with transaction.atomic():
                        report, _ = AthleteWeekReport.objects.select_for_update().get_or_create(
                            athlete=athlete, week_start=week_start, defaults={"updated_by": request.user},
                        )
                        if getattr(report, field) != value:
                            setattr(report, field, value)
                            report.updated_by = request.user
                            fields = [field, "updated_by", "updated_at"]
                            if field == "comm_trainer":
                                report.trainer_comment_notice = uuid4()
                                fields.append("trainer_comment_notice")
                            report.save(update_fields=fields)
                    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return JsonResponse({"has_content": bool(value)})

                elif daily_vitals_submit is not None:
                    if d > today and not is_ayc_coach:
                        return HttpResponse("", status=204)

                    def _parse_vital_value(field_name, raw_value):
                        raw_value = (raw_value or "").strip()
                        if raw_value == "":
                            return None
                        if field_name == "sleep_hours":
                            try:
                                return round(float(raw_value.replace(",", ".")), 2)
                            except Exception:
                                return None
                        if field_name == "sleep_quality":
                            try:
                                value = Decimal(raw_value.replace(",", "."))
                                if value.as_tuple().exponent < -1 or not Decimal("1") <= value <= Decimal("10"):
                                    return None
                                return value
                            except (InvalidOperation, ValueError):
                                return None
                        try:
                            value = int(raw_value)
                        except Exception:
                            return None
                        return value

                    batch = request.POST.get("daily_vitals_batch") == "1"
                    field = (request.POST.get("field") or "").strip()
                    raw_value = (request.POST.get("value") or "").strip()
                    allowed_fields = {"sleep_hours", "sleep_quality", "morning_hr", "hrv"}

                    if batch or field in allowed_fields:
                        values = ({key: _parse_vital_value(key, request.POST.get(key)) for key in allowed_fields}
                                  if batch else {field: _parse_vital_value(field, raw_value)})
                        with transaction.atomic():
                            Athlete.objects.select_for_update().get(pk=athlete.pk)
                            vital, _ = AthleteDailyVital.objects.select_for_update().get_or_create(
                                athlete=athlete, date=d, defaults={"updated_by": request.user},
                            )
                            for key, value in values.items():
                                setattr(vital, key, value)
                            vital.oura_fields = sorted(set(vital.oura_fields) - values.keys())
                            vital.updated_by = request.user
                            vital.save()
                        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                            return HttpResponse("", status=204)
                        if batch:
                            return redirect(request.get_full_path())

                elif check_status is not None or toggle_check is not None or report_submit is not None:
                    if (
                        d > today
                        and not is_ayc_coach
                        and not getattr(athlete, "extended_edit_rights", False)
                    ):
                        return HttpResponse("", status=204)
                    try:
                        slot_index = int(slot_index_raw)
                    except Exception:
                        slot_index = 1

                    allowed_statuses = {
                        AthleteDayCheck.STATUS_NONE,
                        AthleteDayCheck.STATUS_DONE_AS_PLANNED,
                        AthleteDayCheck.STATUS_TOO_HARD_FAST,
                        AthleteDayCheck.STATUS_ADJUSTED_OK,
                        AthleteDayCheck.STATUS_LIGHTER_SLOWER,
                        AthleteDayCheck.STATUS_NOT_DONE,
                    }

                    status = (check_status or "").strip()
                    watch_activity_id = (request.POST.get("watch_activity_id") or "").strip()
                    watch_activity_summary = (request.POST.get("watch_activity_summary") or "").strip()
                    watch_activity_payload_raw = (request.POST.get("watch_activity_payload") or "").strip()
                    watch_activity_payload = {}
                    if watch_activity_payload_raw:
                        try:
                            loaded_payload = json.loads(watch_activity_payload_raw)
                            if isinstance(loaded_payload, dict):
                                watch_activity_payload = loaded_payload
                        except Exception:
                            watch_activity_payload = {}

                    if toggle_check is not None and check_status is None:
                        existing = AthleteDayCheck.objects.filter(
                            date=d,
                            athlete=athlete,
                            slot_index=slot_index,
                        ).first()
                        current_status = existing.effective_status if existing else AthleteDayCheck.STATUS_NONE
                        status = (
                            AthleteDayCheck.STATUS_NONE
                            if current_status == AthleteDayCheck.STATUS_DONE_AS_PLANNED
                            else AthleteDayCheck.STATUS_DONE_AS_PLANNED
                        )

                    if status not in allowed_statuses:
                        status = AthleteDayCheck.STATUS_NONE
                    if report_submit is not None and watch_activity_id and not status:
                        status = AthleteDayCheck.STATUS_DONE_AS_PLANNED

                    if report_submit is not None:
                        rpe_raw = (request.POST.get("rpe") or "").strip()
                        comment_raw = (request.POST.get("report_comment") or "").strip()
                        pain_enabled = CoachSettings.objects.filter(
                            user_id=athlete.owner_id
                        ).values_list("training_evaluation_pain_enabled", flat=True).first()
                        pain_enabled = True if pain_enabled is None else pain_enabled
                        pain_value = (request.POST.get("pain") or "").strip()
                        evaluation_has_content = bool(
                            status or rpe_raw or comment_raw or watch_activity_id
                        )
                        if (
                            pain_enabled
                            and evaluation_has_content
                            and pain_value not in dict(AthleteDayCheck.PAIN_CHOICES)
                        ):
                            return HttpResponse("Choose a pain level.", status=400)

                    obj, _ = AthleteDayCheck.objects.get_or_create(
                        date=d,
                        athlete=athlete,
                        slot_index=slot_index,
                        defaults={"updated_by": request.user},
                    )
                    obj.status = status
                    obj.checked = bool(status)

                    if report_submit is not None:
                        obj.rpe = (
                            0
                            if status == AthleteDayCheck.STATUS_NOT_DONE
                            else int(rpe_raw) if rpe_raw.isdigit() and 0 <= int(rpe_raw) <= 10 else None
                        )
                        obj.comment = comment_raw
                        if pain_enabled and pain_value in dict(AthleteDayCheck.PAIN_CHOICES):
                            obj.pain = pain_value
                        obj.watch_activity_id = watch_activity_id
                        obj.watch_activity_summary = watch_activity_summary
                        obj.watch_activity_payload = watch_activity_payload

                    obj.updated_by = request.user
                    obj.save()
                    _invalidate_stats_cache()

                else:
                    AthleteDayComment.objects.update_or_create(
                        date=d,
                        athlete=athlete,
                        defaults={"text": text, "created_by": request.user},
                    )

            except Exception:
                pass

        response = HttpResponse("", status=200)
        response["HX-Refresh"] = "true"
        return response

    year = request.GET.get("year")
    try:
        year = int(year) if year else date.today().year
    except Exception:
        year = date.today().year

    selected_athlete_id = request.GET.get("athlete", "")
    selected_athlete = None

    if is_ayc_coach:
        athletes = list(_filter_accessible(Athlete.objects.order_by("name"), request))
        if selected_athlete_id:
            try:
                selected_athlete = _filter_accessible(Athlete.objects.all(), request).get(id=int(selected_athlete_id))
            except Exception:
                selected_athlete = None
                selected_athlete_id = ""
        elif athletes:
            selected_athlete = athletes[0]
            selected_athlete_id = str(selected_athlete.id)
    else:
        selected_athlete = _athlete_for_user(request.user)

        if selected_athlete:
            athletes = [selected_athlete]
            selected_athlete_id = str(selected_athlete.id)
        else:
            athletes = []
            selected_athlete_id = ""

    athlete_self_view = bool(selected_athlete and not is_ayc_coach)
    if selected_athlete:
        selected_athlete.display_split_z0_z1 = selected_athlete.split_z0_z1 if athlete_self_view else CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
    coach_pause_mode = (
        CoachSettings.objects.filter(user_id=selected_athlete.owner_id).values_list("pause_mode", flat=True).first()
        if selected_athlete and selected_athlete.owner_id
        else CoachSettings.PAUSE_MODE_ALWAYS_STATIC
    ) or CoachSettings.PAUSE_MODE_ALWAYS_STATIC
    athlete_pause_mode = (
        (getattr(selected_athlete, "pause_mode", None) or coach_pause_mode)
        if selected_athlete
        else coach_pause_mode
    )
    evaluation_visibility = evaluation_visibility_for_request(
        request,
        selected_athlete.owner if selected_athlete else None,
        athlete_self=athlete_self_view,
    )
    evaluation_pain_enabled = (
        CoachSettings.objects.filter(user_id=selected_athlete.owner_id)
        .values_list("training_evaluation_pain_enabled", flat=True)
        .first()
        if selected_athlete and selected_athlete.owner_id
        else None
    )
    if evaluation_pain_enabled is None:
        evaluation_pain_enabled = True
    show_training_reports = bool(
        selected_athlete
        and getattr(selected_athlete, "training_reports_enabled", True)
        and evaluation_visibility["training"]
    )
    show_week_reports = bool(
        selected_athlete
        and getattr(selected_athlete, "week_report_enabled", False)
        and evaluation_visibility["week"]
    )
    show_daily_vitals = bool(
        selected_athlete
        and getattr(selected_athlete, "daily_vitals_enabled", False)
        and evaluation_visibility["vitals"]
    )
    show_oura_vitals_import = bool(
        athlete_self_view
        and show_daily_vitals
        and selected_athlete.oura_connection_enabled
        and OuraConnection.objects.filter(athlete=selected_athlete).exists()
    )
    ayc_rowspan = 2 + (2 if show_training_reports else 0) + (1 if show_daily_vitals else 0)
    is_coach_user = is_ayc_coach
    coach_can_edit_training = bool(
        is_coach_user
        and selected_athlete
        and _can_edit_coach_owner(request, selected_athlete.owner_id)
    )
    visible_until_date = None
    if athlete_self_view:
        try:
            weeks_ahead = int(getattr(selected_athlete, "view_weeks_ahead", 2) or 0)
        except Exception:
            weeks_ahead = 2
        if weeks_ahead < 0:
            weeks_ahead = 0

        today = date.today()
        if weeks_ahead == 0:
            visible_until_date = today
        else:
            current_week_start = today - timedelta(days=today.weekday())
            visible_until_date = current_week_start + timedelta(days=(7 * weeks_ahead) - 1)

    hide_mode = request.GET.get("hide", "t1")
    try:
        week_offset = max(-52, min(52, int(request.GET.get("week_offset", "0") or 0)))
    except (TypeError, ValueError):
        week_offset = 0

    today = date.today()
    current_week_start = today - timedelta(days=today.weekday())

    if hide_mode == "t1":
        cutoff = current_week_start - timedelta(days=7 + (7 * week_offset))
    elif hide_mode == "t4":
        cutoff = current_week_start - timedelta(days=28 + (7 * week_offset))
    else:
        cutoff = None
        week_offset = 0

    requested_start = None
    try:
        requested_start = date.fromisoformat((request.GET.get("start") or "").strip())
    except (TypeError, ValueError):
        requested_start = None

    if requested_start:
        start = requested_start - timedelta(days=requested_start.weekday())
    else:
        jan1 = date(year, 1, 1)
        legacy_year_start = jan1 - timedelta(days=jan1.weekday())
        start = max(legacy_year_start, cutoff) if cutoff else legacy_year_start

    # The Diary is a rolling 53-week view. It is deliberately not capped at
    # 31 December: Previous/Next week and the start-week field may cross any
    # number of year boundaries.
    full_start = start
    weeks = 53
    end = start + timedelta(days=(weeks * 7) - 1)
    recorded_dayparts = {}
    garmin_attributions_by_start = {}
    if selected_athlete:
        from core.garmin_f import recording_daypart
        for model in (GarminActivity, GarminActivitySummary):
            recordings = model.objects.filter(
                athlete=selected_athlete, activity_start__date__range=(start, min(end, today)),
            ).order_by()
            if model is GarminActivitySummary:
                rows = ((recorded, garmin_label(device)) for recorded, device in
                        recordings.values_list("activity_start", "device_name").iterator())
            else:
                rows = ((recorded, fit_garmin_label(file_id, coros)) for recorded, file_id, coros in
                        recordings.values_list("activity_start", "parsed_data__file_id",
                                               "parsed_data__coros_mcp_label").iterator())
            for recorded, attribution in rows:
                local_start = timezone.localtime(recorded)
                timestamp = local_start.isoformat()
                key = (local_start.date(), recording_daypart(timestamp))
                recorded_dayparts.setdefault(key, set()).add(timestamp)
                if attribution:
                    garmin_attributions_by_start[timestamp] = attribution

    def add_saved_recording_attributions(slot):
        if slot and not slot.garmin_attributions:
            slot.garmin_attributions = sorted({
                garmin_attributions_by_start[start]
                for start in slot.matched_watch_starts if start in garmin_attributions_by_start
            })

    def pending_watch(day, daypart, slot):
        recordings = recorded_dayparts.get((day, daypart), set())
        if not str(getattr(slot, "watch_display_source", "")).startswith("watch_"):
            return sorted(recordings)
        matched = getattr(slot, "matched_watch_starts", set())
        return sorted(recordings - matched) if matched else []

    whereabouts_owner = selected_athlete.owner if selected_athlete else None
    whereabouts_dots = _whereabout_dots(
        whereabouts_owner,
        [selected_athlete.id] if selected_athlete else [],
        start,
        end + timedelta(days=1),
    )

    owner = _active_coach_user(request)
    calendar_race_slots = _calendar_race_slots([selected_athlete.id], start, end + timedelta(days=1)) if selected_athlete else {}
    slot_lookup = {}
    has_fix_keys = set()
    flex_plan = None
    flex_override_map = {}
    base_blocks_by_athlete = {}
    trainer_slot_lookup = {}

    if selected_athlete:
        if is_ayc_coach:
            owned_plans = list(_filter_accessible(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request))
        else:
            owned_plans = list(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"))

        flex_plan = _get_athlete_year_flex_plan(owner, selected_athlete, full_start, end)
        if flex_plan and flex_plan not in owned_plans:
            owned_plans.append(flex_plan)

        athlete_plans = []
        override_plan_ids = set(
            TrainingSlot.objects
            .filter(athlete=selected_athlete, date__gte=start, date__lte=end)
            .values_list("plan_id", flat=True)
        )

        for plan in owned_plans:
            try:
                plan_targets_athlete = selected_athlete.id in plan.targeted_athlete_ids()
            except Exception:
                plan_targets_athlete = False
            if _is_flex_planner_plan(plan):
                plan_targets_athlete = True

            if not plan_targets_athlete and plan.id not in override_plan_ids:
                continue

            if plan.start_date and plan.start_date > end:
                continue

            if plan.end_date and plan.end_date < start:
                continue

            athlete_plans.append(plan)

        if athlete_plans:
            slot_q = (
                TrainingSlot.objects
                .filter(
                    plan__in=athlete_plans,
                    date__gte=start,
                    date__lte=end,
                )
                .filter(Q(athlete__isnull=True) | Q(athlete=selected_athlete))
                .prefetch_related("segments")
                .select_related("plan", "athlete")
            )

            for slot in slot_q:
                athlete_key = slot.athlete_id or None
                slot_lookup[(slot.plan_id, athlete_key, slot.date, slot.slot_index)] = slot

        if flex_plan:
            flex_override_qs = (
                TrainingSlot.objects
                .filter(
                    plan=flex_plan,
                    athlete=selected_athlete,
                    date__gte=start,
                    date__lte=end,
                )
                .prefetch_related("segments")
                .select_related("plan", "athlete")
            )
            for flex_override in flex_override_qs:
                flex_override_map[(flex_override.date, flex_override.slot_index)] = flex_override

        base_slot_qs = AthleteBasePlanningSlot.objects.select_related("trainer_plan").order_by("weekday", "slot_index")
        base_blocks = (
            AthleteBasePlanningBlock.objects
            .filter(athlete=selected_athlete, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
            .prefetch_related(Prefetch("slots", queryset=base_slot_qs, to_attr="_prefetched_base_slots"))
            .order_by("sort_order", "start_month", "start_day", "id")
        )
        if is_ayc_coach:
            allowed_base_trainer_plan_ids = set(
                _live_shared_trainer_plans_for_request(request).values_list("id", flat=True)
            )
        else:
            # The coach has already assigned this schedule to the athlete.
            # The trainer-to-trainer sharing rule must not hide it from the
            # athlete's own AYC view.
            allowed_base_trainer_plan_ids = None
        trainer_plan_ids = set()
        for block in base_blocks:
            base_blocks_by_athlete.setdefault(block.athlete_id, []).append(block)
            for base_slot in getattr(block, "_prefetched_base_slots", []):
                if (
                    base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
                    and base_slot.trainer_plan_id
                    and (
                        allowed_base_trainer_plan_ids is None
                        or base_slot.trainer_plan_id in allowed_base_trainer_plan_ids
                    )
                ):
                    trainer_plan_ids.add(base_slot.trainer_plan_id)

        if trainer_plan_ids:
            trainer_slot_qs = (
                TrainingSlot.objects
                .filter(
                    plan_id__in=trainer_plan_ids,
                    athlete__isnull=True,
                    date__gte=start,
                    date__lte=end,
                )
                .prefetch_related("segments")
                .select_related("plan")
            )
            for trainer_slot in trainer_slot_qs:
                trainer_slot_lookup[(trainer_slot.plan_id, trainer_slot.date, trainer_slot.slot_index)] = trainer_slot

    phase_label = {
        "": "",
        "recovery": "Recovery",
        "aerobe": "Aerobe",
        "specific": "Specific",
        "intense": "Intense",
        "racing": "Racing",
        "taper": "Taper",
        "mixed": "Mixed",
    }

    week_starts = [start + timedelta(days=7 * i) for i in range(weeks)]
    year_training_by_day = {}
    if selected_athlete:
        for entry in YearPlannerEntry.objects.filter(
            owner=owner,
            date__gte=start,
            date__lte=end,
        ).filter(
            Q(athlete=selected_athlete) | Q(athlete__isnull=True)
        ).only("athlete_id", "date", "training_type"):
            key = "athlete" if entry.athlete_id else "basis"
            year_training_by_day[(key, entry.date)] = entry.training_type or ""

    year_training_colors = {
        "recovery": "#f8f8f0",
        "aerobe": "#f06f5f",
        "specific": "#bfe7bf",
        "intense": "#b7d7ff",
        "racing": "#4a90d9",
        "taper": "#f2c200",
    }

    def ayc_week_training_style(days):
        values = [
            year_training_by_day.get(("athlete", day))
            or year_training_by_day.get(("basis", day), "")
            for day in days
        ]
        values = [value for value in values if value in year_training_colors]
        if not values:
            return "", ""

        runs = []
        for value in values:
            if runs and runs[-1]["value"] == value:
                runs[-1]["count"] += 1
            else:
                runs.append({"value": value, "count": 1})

        if len(runs) == 1:
            value = runs[0]["value"]
            return f"background: {year_training_colors[value]};", value

        total = sum(item["count"] for item in runs) or 1
        cursor = 0.0
        stops = []
        for item in runs:
            start_pct = cursor
            cursor += (item["count"] / total) * 100.0
            color = year_training_colors[item["value"]]
            stops.append(f"{color} {start_pct:.2f}%, {color} {cursor:.2f}%")
        return f"background: linear-gradient(135deg, {', '.join(stops)});", "mixed"

    # BULK FETCH checks & comments (performance)
    check_map = {}
    comment_map = {}
    not_done_slot_keys = set()
    if selected_athlete:
        not_done_slot_keys = set(
            AthleteDayCheck.objects.filter(
                athlete=selected_athlete,
                date__gte=start,
                date__lte=end,
                status=AthleteDayCheck.STATUS_NOT_DONE,
            ).values_list("date", "slot_index")
        )
    if selected_athlete and evaluation_visibility["training"]:
        checks = AthleteDayCheck.objects.filter(
            athlete=selected_athlete,
            date__gte=start,
            date__lte=end,
        ).defer("watch_activity_payload")
        for c in checks:
            check_map[(c.date, c.slot_index)] = c

        comments = AthleteDayComment.objects.filter(
            athlete=selected_athlete,
            date__gte=start,
            date__lte=end,
        )
        for c in comments:
            comment_map[c.date] = c

    lactate_values = {}
    lactate_slots = set()
    if show_training_reports:
        logs = EvaluationLactateLog.objects.filter(athlete=selected_athlete, date__range=(start, end))
        for day, slot_index, rows in logs.values_list("date", "slot_index", "rows"):
            values = {
                row["rep"]: {field: row[field] for field in ("lactate", "rpe") if row.get(field)}
                for row in rows if row.get("lactate") or row.get("rpe")
            }
            if values:
                lactate_values[(day, slot_index)] = json.dumps(values, separators=(",", ":"))
                if any(value.get("lactate") for value in values.values()):
                    lactate_slots.add((day, slot_index))

    week_report_map = {}
    if selected_athlete and evaluation_visibility["week"]:
        reports = AthleteWeekReport.objects.filter(
            athlete=selected_athlete,
            week_start__in=week_starts,
        )
        for r in reports:
            week_report_map[r.week_start] = r

    daily_vitals_map = {}
    if selected_athlete and evaluation_visibility["vitals"]:
        vitals = AthleteDailyVital.objects.filter(
            athlete=selected_athlete,
            date__gte=start,
            date__lte=end,
        )
        for v in vitals:
            daily_vitals_map[v.date] = v

    week_rows = []
    pending_evaluation_reminders = []
    reminder_start = today - timedelta(days=7)
    reminder_end = today - timedelta(days=1)
    active_source_plans = []
    if selected_athlete:
        targeted_source_plans = []
        assigned_override_source_plans = []
        for plan in athlete_plans:
            if _is_flex_planner_plan(plan):
                continue
            try:
                is_targeted = selected_athlete.id in plan.targeted_athlete_ids()
            except Exception:
                is_targeted = False
            if is_targeted:
                targeted_source_plans.append(plan)
            elif plan.id in override_plan_ids and plan.id in trainer_plan_ids:
                # A trainer-plan slot can be assigned through the athlete's
                # base planning without directly targeting the athlete.
                # Keep its personal override visible, but after directly
                # targeted plans so stale unrelated overrides cannot win.
                assigned_override_source_plans.append(plan)
        active_source_plans = targeted_source_plans + assigned_override_source_plans
    d = start

    for _ in range(weeks):
        week_start = d
        week_end = d + timedelta(days=6)

        days = [week_start + timedelta(days=i) for i in range(7)]

        cells1 = []
        cells2 = []
        cells3 = []
        cells4 = []

        for day in days:
            k1 = (day, 1)
            k2 = (day, 2)

            check1 = None
            check2 = None
            if selected_athlete and (
                day <= date.today() or getattr(selected_athlete, "extended_edit_rights", False)
            ):
                check1 = check_map.get((day, 1))
                check2 = check_map.get((day, 2))

            day_override_plans = [
                plan for plan in active_source_plans
                if (plan.id, selected_athlete.id, day, 1) in slot_lookup
                or (plan.id, selected_athlete.id, day, 2) in slot_lookup
            ] if selected_athlete else []
            day_plan = (
                day_override_plans[0]
                if day_override_plans
                else (_athlete_plan_for_day(active_source_plans, day) if selected_athlete else None)
            )
            slot1 = None
            slot2 = None
            if day_plan and selected_athlete:
                override1 = slot_lookup.get((day_plan.id, selected_athlete.id, day, 1))
                override2 = slot_lookup.get((day_plan.id, selected_athlete.id, day, 2))
                slot1 = override1 or slot_lookup.get((day_plan.id, None, day, 1))
                slot2 = override2 or slot_lookup.get((day_plan.id, None, day, 2))
                if override1 is not None:
                    has_fix_keys.add(k1)
                    if _slot_is_visually_empty(override1):
                        slot1 = None
                if override2 is not None:
                    has_fix_keys.add(k2)
                    if _slot_is_visually_empty(override2):
                        slot2 = None
            plan1 = slot1.plan if slot1 else day_plan
            plan2 = slot2.plan if slot2 else day_plan
            flex_blocks_slot1 = False
            flex_blocks_slot2 = False

            flex_override1 = flex_override_map.get(k1)
            if flex_override1 is not None:
                has_fix_keys.add(k1)
                plan1 = flex_plan
                if _slot_is_visually_empty(flex_override1):
                    if not _slot_has_race(slot1):
                        slot1 = None
                        flex_blocks_slot1 = True
                else:
                    slot1 = flex_override1

            flex_override2 = flex_override_map.get(k2)
            if flex_override2 is not None:
                has_fix_keys.add(k2)
                plan2 = flex_plan
                if _slot_is_visually_empty(flex_override2):
                    if not _slot_has_race(slot2):
                        slot2 = None
                        flex_blocks_slot2 = True
                else:
                    slot2 = flex_override2

            if selected_athlete and not flex_blocks_slot1 and k1 not in has_fix_keys:
                base_planning_slot = _base_planning_slot_for_day(base_blocks_by_athlete, selected_athlete.id, day, 1)
                if base_planning_slot:
                    if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                        slot1 = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                    elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_planning_slot.trainer_plan_id:
                        trainer_override = slot_lookup.get(
                            (base_planning_slot.trainer_plan_id, selected_athlete.id, day, 1)
                        )
                        slot1 = trainer_override or trainer_slot_lookup.get(
                            (base_planning_slot.trainer_plan_id, day, 1)
                        )
                        if trainer_override is not None:
                            has_fix_keys.add(k1)
                        elif slot1 is None:
                            plan1 = base_planning_slot.trainer_plan
                    elif (
                        base_planning_slot.mode == AthleteBasePlanningSlot.MODE_REST
                        and not _slot_has_race(slot1)
                    ):
                        slot1 = None
                    if slot1 and flex_plan:
                        # Keep the underlying trainer plan on the rendered slot.
                        # Flex edits are routed to the athlete owner's Flex plan
                        # by the slot endpoints, but copy actions must still
                        # identify the real source plan.
                        plan1 = flex_plan

            if selected_athlete and not flex_blocks_slot2 and k2 not in has_fix_keys:
                base_planning_slot = _base_planning_slot_for_day(base_blocks_by_athlete, selected_athlete.id, day, 2)
                if base_planning_slot:
                    if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                        slot2 = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                    elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_planning_slot.trainer_plan_id:
                        trainer_override = slot_lookup.get(
                            (base_planning_slot.trainer_plan_id, selected_athlete.id, day, 2)
                        )
                        slot2 = trainer_override or trainer_slot_lookup.get(
                            (base_planning_slot.trainer_plan_id, day, 2)
                        )
                        if trainer_override is not None:
                            has_fix_keys.add(k2)
                        elif slot2 is None:
                            plan2 = base_planning_slot.trainer_plan
                    elif (
                        base_planning_slot.mode == AthleteBasePlanningSlot.MODE_REST
                        and not _slot_has_race(slot2)
                    ):
                        slot2 = None
                    if slot2 and flex_plan:
                        plan2 = flex_plan

            calendar_race_slot = calendar_race_slots.get((selected_athlete.id, day)) if selected_athlete else None
            if calendar_race_slot and not _slot_has_race(slot2) and not _model_f_race_match(slot2, calendar_race_slot):
                slot2 = calendar_race_slot
                plan2 = flex_plan or day_plan
                has_fix_keys.add(k2)

            if athlete_self_view and visible_until_date and day > visible_until_date:
                if not _slot_has_race(slot1):
                    slot1 = None
                    check1 = None
                if not _slot_has_race(slot2):
                    slot2 = None
                    check2 = None

            slot1 = _clone_slot_for_display(slot1)
            slot2 = _clone_slot_for_display(slot2)
            _bind_model_f_race(slot1)
            _bind_model_f_race(slot2, calendar_race_slot)
            add_saved_recording_attributions(slot1)
            add_saved_recording_attributions(slot2)
            _annotate_slot_segment_display_times(slot1, selected_athlete, day=day)
            _annotate_slot_segment_display_times(slot2, selected_athlete, day=day)

            cells1.append({
                "day": day,
                "slot": slot1,
                "is_override": k1 in has_fix_keys,
                "check": check1,
                "slot_index": 1,
                "pending_watch": pending_watch(day, 1, slot1),
                "model_f_plan": _model_f_plan_template(slot1) if selected_athlete else "",
                "plan_id": slot1.plan_id if slot1 and getattr(slot1, "plan_id", None) else (plan1.id if plan1 else ""),
                "modal_prefill": _slot_modal_prefill_texts(slot1),
                "watch_main_reps_json": json.dumps(getattr(slot1, "watch_main_reps", []) or [], separators=(",", ":")),
                "watch_alt_blocks_json": json.dumps(watch_alternative_blocks(slot1), separators=(",", ":")),
                "lactate_values_json": lactate_values.get((day, 1), ""),
                "has_lactate": (day, 1) in lactate_slots,
                "session_km": _ayc_slot_session_km(slot1, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_km", True) else "",
                "session_zones": _ayc_slot_session_zones(slot1, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_zones", True) else [],
                "session_alt_zones": _ayc_slot_session_alt_zones(slot1, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_zones", True) else [],
                "whereabouts": whereabouts_dots.get((selected_athlete.id, day), []) if selected_athlete else [],
            })
            cells2.append({
                "day": day,
                "slot": slot2,
                "is_override": k2 in has_fix_keys,
                "check": check2,
                "slot_index": 2,
                "pending_watch": pending_watch(day, 2, slot2),
                "model_f_plan": _model_f_plan_template(slot2) if selected_athlete else "",
                "plan_id": slot2.plan_id if slot2 and getattr(slot2, "plan_id", None) else (plan2.id if plan2 else ""),
                "modal_prefill": _slot_modal_prefill_texts(slot2),
                "watch_main_reps_json": json.dumps(getattr(slot2, "watch_main_reps", []) or [], separators=(",", ":")),
                "watch_alt_blocks_json": json.dumps(watch_alternative_blocks(slot2), separators=(",", ":")),
                "lactate_values_json": lactate_values.get((day, 2), ""),
                "has_lactate": (day, 2) in lactate_slots,
                "session_km": _ayc_slot_session_km(slot2, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_km", True) else "",
                "session_zones": _ayc_slot_session_zones(slot2, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_zones", True) else [],
                "session_alt_zones": _ayc_slot_session_alt_zones(slot2, selected_athlete, athlete_pause_mode) if selected_athlete and getattr(selected_athlete, "see_session_zones", True) else [],
                "whereabouts": whereabouts_dots.get((selected_athlete.id, day), []) if selected_athlete else [],
            })
            comment = None
            if selected_athlete:
                comment = comment_map.get(day)

            off1, off2 = _slot_is_off_only(slot1), _slot_is_off_only(slot2)
            evaluation1 = None if off1 else slot1
            evaluation2 = None if off2 else slot2
            extended = bool(selected_athlete and selected_athlete.extended_edit_rights)
            report_cell = {
                "day": day,
                "comment": comment,
                "check1": check1,
                "check2": check2,
                "has_slot1": not off1 and bool(slot1 or extended),
                "has_slot2": not off2 and bool(slot2 or extended),
                "evaluation_done": bool(
                    (evaluation1 or evaluation2)
                    and (not evaluation1 or (check1 and check1.effective_status))
                    and (not evaluation2 or (check2 and check2.effective_status))
                ),
                "training_text1": _slot_evaluation_training_text(slot1),
                "training_text2": _slot_evaluation_training_text(slot2),
                "watch_reps1": cells1[-1]["watch_main_reps_json"],
                "watch_reps2": cells2[-1]["watch_main_reps_json"],
                "plan_text1": _slot_watch_plan_text(slot1),
                "plan_text2": _slot_watch_plan_text(slot2),
            }
            cells3.append(report_cell)
            cells1[-1]["report"] = report_cell
            cells2[-1]["report"] = report_cell
            if athlete_self_view and show_training_reports and reminder_start <= day <= reminder_end:
                for reminder_slot_index, reminder_slot, reminder_check, reminder_label in (
                    (1, evaluation1, check1, "AM"),
                    (2, evaluation2, check2, "PM"),
                ):
                    if not reminder_slot:
                        continue
                    if reminder_check and reminder_check.effective_status:
                        continue
                    pending_evaluation_reminders.append({
                        "date": day,
                        "slot_index": reminder_slot_index,
                        "label": reminder_label,
                        "plan_text": _slot_watch_plan_text(reminder_slot) or "Training",
                    })
            cells4.append({
                "day": day,
                "vitals": daily_vitals_map.get(day),
            })

        week_phase_style, week_phase = ayc_week_training_style([week_start + timedelta(days=i) for i in range(7)])

        z_m = {str(i): 0.0 for i in range(0, 7)}
        z_time_s = {str(i): 0.0 for i in range(0, 7)}
        race_m = 0.0
        race_time_s = 0.0
        t_m = {
            "10000": 0.0,
            "5000": 0.0,
            "3000": 0.0,
            "1500": 0.0,
            "1000": 0.0,
            "800": 0.0,
            "600": 0.0,
            "TM": 0.0,
            "THM": 0.0,
            "T4": 0.0,
        }

        alt_z1_min = 0
        alt_z2_min = 0
        alt_z3_min = 0
        alt_z4_min = 0
        alt_z5_min = 0
        alt_z6_min = 0
        alt_z7_min = 0

        show_evaluated_totals = week_start == current_week_start and show_training_reports
        evaluated_z = dict.fromkeys(z_m, 0.0)
        evaluated_t = dict.fromkeys(t_m, 0.0)
        evaluated_race = 0.0
        evaluated_alt = dict.fromkeys("1234567", 0.0)
        if selected_athlete:
            for cell in cells1 + cells2:
                if (cell["day"], cell["slot_index"]) in not_done_slot_keys:
                    continue
                slot = cell.get("slot")
                check = cell["report"][f"check{cell['slot_index']}"]
                evaluated = show_evaluated_totals and check and check.has_evaluation
                for load in _ayc_slot_loads_for_totals(slot, selected_athlete, athlete_pause_mode):
                    zone = str(load.get("zone") or "")
                    if load.get("kind") == "alt":
                        minutes = float(load.get("seconds") or 0) / 60.0
                        if evaluated and zone in evaluated_alt:
                            evaluated_alt[zone] += minutes
                        if zone == "1":
                            alt_z1_min += minutes
                        elif zone == "2":
                            alt_z2_min += minutes
                        elif zone == "3":
                            alt_z3_min += minutes
                        elif zone == "4":
                            alt_z4_min += minutes
                        elif zone == "5":
                            alt_z5_min += minutes
                        elif zone == "6":
                            alt_z6_min += minutes
                        elif zone == "7":
                            alt_z7_min += minutes
                        continue

                    meters = float(load.get("meters") or 0)
                    if meters <= 0:
                        continue

                    speed = float(_zone_speed_mps(selected_athlete, f"Z{zone}") or 0)
                    seconds = float(load.get("seconds") or 0)
                    if seconds <= 0:
                        seconds = (meters / speed) if speed > 0 else 0.0

                    if load.get("race"):
                        race_m += meters
                        race_time_s += seconds
                        if evaluated:
                            evaluated_race += meters
                    elif zone in z_m:
                        z_m[zone] += meters
                        z_time_s[zone] += seconds
                        if evaluated:
                            evaluated_z[zone] += meters

                    t_key = str(load.get("t_key") or "")
                    if t_key in t_m:
                        t_m[t_key] += meters
                        if evaluated:
                            evaluated_t[t_key] += meters

        if not getattr(selected_athlete, "display_split_z0_z1", False):
            z_m["1"] += z_m["0"]
            z_time_s["1"] += z_time_s["0"]
            evaluated_z["1"] += evaluated_z["0"]
            z_m["0"] = z_time_s["0"] = evaluated_z["0"] = 0
        tot_m = sum(z_m.values()) + race_m
        total_time_s = sum(z_time_s.values()) + race_time_s

        def _fmt_min(t_s: float) -> str:
            return f"{int(round(float(t_s) / 60.0))}'"

        sum_pct_tooltip = (
            (f"Z0: {_fmt_min(z_time_s['0'])}/{_pct(z_time_s['0'], total_time_s)}\n" if z_time_s["0"] else "") +
            f"Z1: {_fmt_min(z_time_s['1'])}/{_pct(z_time_s['1'], total_time_s)}\n"
            f"Z2: {_fmt_min(z_time_s['2'])}/{_pct(z_time_s['2'], total_time_s)}\n"
            f"Z3: {_fmt_min(z_time_s['3'])}/{_pct(z_time_s['3'], total_time_s)}\n"
            f"Z4: {_fmt_min(z_time_s['4'])}/{_pct(z_time_s['4'], total_time_s)}\n"
            f"Z5: {_fmt_min(z_time_s['5'])}/{_pct(z_time_s['5'], total_time_s)}\n"
            f"Z6: {_fmt_min(z_time_s['6'])}/{_pct(z_time_s['6'], total_time_s)}\n"
            f"Race: {_fmt_min(race_time_s)}/{_pct(race_time_s, total_time_s)}"
        )

        has_z = {z: (z_m[z] > 0) for z in ("0", "1", "2", "3", "4", "5", "6")}
        has_race = (race_m > 0)
        has_t = {t: (t_m[t] > 0) for t in ("10000", "5000", "3000", "1500", "1000", "800", "600", "TM", "THM", "T4")}
        has_alt = any(value > 0 for value in (
            alt_z1_min, alt_z2_min, alt_z3_min, alt_z4_min, alt_z5_min, alt_z6_min, alt_z7_min
        ))

        def _vitals_week_avg(field_name, decimals=0):
            values = []
            for cell in cells4:
                vital = cell.get("vitals")
                if not vital:
                    continue
                value = getattr(vital, field_name, None)
                if value is None:
                    continue
                try:
                    values.append(float(value))
                except (TypeError, ValueError):
                    continue

            if len(values) < 3:
                return "NA"

            avg = sum(values) / len(values)
            if decimals == 2:
                return f"{avg:.1f}"
            return f"{avg:.1f}"

        daily_vitals_avg = {
            "sleep_hours": _vitals_week_avg("sleep_hours", decimals=2),
            "sleep_quality": _vitals_week_avg("sleep_quality"),
            "morning_hr": _vitals_week_avg("morning_hr"),
            "hrv": _vitals_week_avg("hrv"),
        }

        mobile_days = [
            {
                "day": slot1["day"],
                "slot1": slot1,
                "slot2": slot2,
                "report": report,
                "vitals": vitals.get("vitals"),
                "summary_slots": [
                    {
                        "label": label,
                        "training": cell["slot"],
                        "km": f"{cell['session_km']} km" if cell["session_km"] else "",
                        "zones": [zone for zone in cell["session_zones"] if zone["zone"] != "1" or getattr(selected_athlete, "display_split_z0_z1", False)],
                        "alt_zones": cell["session_alt_zones"],
                        "status": (
                            _flex_check_payload(cell["check"])
                            or ({"label": "Not evaluated", "icon": "○"} if cell["slot"] and cell["day"] <= today else None)
                        ) if show_training_reports and report[f"has_slot{cell['slot_index']}"] else None,
                    }
                    for label, cell in (("AM", slot1), ("PM", slot2))
                ],
            }
            for slot1, slot2, report, vitals in zip(cells1, cells2, cells3, cells4)
        ]

        week_rows.append({
            "week_start": week_start,
            "week_end": week_end,
            "week_report": week_report_map.get(week_start),
            "cells1": cells1,
            "cells2": cells2,
            "cells3": cells3,
            "cells4": cells4,
            "mobile_days": mobile_days,
            "daily_vitals_avg": daily_vitals_avg,
            "week_phase": week_phase,
            "week_phase_style": week_phase_style,
            "week_phase_label": phase_label.get(week_phase, ""),
            "sum_tot_km": _format_km(tot_m),
            "show_evaluated_totals": show_evaluated_totals,
            "evaluated_km": {
                "total": _format_km(sum(evaluated_z.values()) + evaluated_race),
                "race": _km_str_with_small(evaluated_race),
                **{f"z{zone}": _km_str_with_small(meters) for zone, meters in evaluated_z.items()},
                **{f"t{key.lower()}": _km_str_with_small(meters) for key, meters in evaluated_t.items()},
            },
            "evaluated_alt": {f"z{zone}": minutes for zone, minutes in evaluated_alt.items()},
            "sum_z0_km": _km_str_with_small(z_m["0"]),
            "has_z0": has_z["0"],
            "sum_z1_km": _km_str_with_small(z_m["1"]),
            "sum_z2_km": _km_str_with_small(z_m["2"]),
            "sum_z3_km": _km_str_with_small(z_m["3"]),
            "sum_z4_km": _km_str_with_small(z_m["4"]),
            "sum_z5_km": _km_str_with_small(z_m["5"]),
            "sum_z6_km": _km_str_with_small(z_m["6"]),
            "sum_race_km": _km_str_with_small(race_m),
            "sum_t10000_km": _km_str_with_small(t_m["10000"]),
            "sum_t5000_km": _km_str_with_small(t_m["5000"]),
            "sum_t3000_km": _km_str_with_small(t_m["3000"]),
            "sum_t1500_km": _km_str_with_small(t_m["1500"]),
            "sum_t1000_km": _km_str_with_small(t_m["1000"]),
            "sum_t800_km": _km_str_with_small(t_m["800"]),
            "sum_t600_km": _km_str_with_small(t_m["600"]),
            "sum_tm_km": _km_str_with_small(t_m["TM"]),
            "sum_thm_km": _km_str_with_small(t_m["THM"]),
            "sum_t4_km": _km_str_with_small(t_m["T4"]),
            "has_z1": has_z["1"],
            "has_z2": has_z["2"],
            "has_z3": has_z["3"],
            "has_z4": has_z["4"],
            "has_z5": has_z["5"],
            "has_z6": has_z["6"],
            "has_race": has_race,
            "has_t10000": has_t["10000"],
            "has_t5000": has_t["5000"],
            "has_t3000": has_t["3000"],
            "has_t1500": has_t["1500"],
            "has_t1000": has_t["1000"],
            "has_t800": has_t["800"],
            "has_t600": has_t["600"],
            "has_tm": has_t["TM"],
            "has_thm": has_t["THM"],
            "has_t4": has_t["T4"],
            "alt_z1_min": alt_z1_min,
            "alt_z2_min": alt_z2_min,
            "alt_z3_min": alt_z3_min,
            "alt_z4_min": alt_z4_min,
            "alt_z5_min": alt_z5_min,
            "alt_z6_min": alt_z6_min,
            "alt_z7_min": alt_z7_min,
            "has_alt": has_alt,
            "sum_pct_tooltip": sum_pct_tooltip,
        })

        d += timedelta(days=7)

    if athlete_self_view and visible_until_date:
        week_rows = [
            w for w in week_rows
            if w["week_start"] <= visible_until_date or w.get("has_race")
        ]

    return render(
        request,
        "core/athlete_year_calendar.html",
        {
            "year": year,
            "calendar_start": start,
            "week_rows": week_rows,
            "today": date.today(),
            "hide_mode": hide_mode,
            "week_offset": week_offset,
            "athletes": athletes,
            "selected_athlete_id": str(selected_athlete_id or ""),
            "selected_athlete": selected_athlete,
            "show_polar_tools": bool(is_ayc_coach or (selected_athlete and getattr(selected_athlete, "polar_enabled", False))),
            "show_garmin_e": bool(selected_athlete),
            "show_garmin_f": bool(selected_athlete),
            "auto_match_garmin_f": bool(selected_athlete and selected_athlete.garmin_model_f_auto_match),
            "show_session_km": bool(selected_athlete and getattr(selected_athlete, "see_session_km", True)),
            "show_session_zones": bool(selected_athlete and getattr(selected_athlete, "see_session_zones", True)),
            "show_training_reports": show_training_reports,
            "unread_evaluation_reactions": list(EvaluationReaction.objects.filter(
                evaluation__athlete=selected_athlete, read_at__isnull=True,
            ).select_related("evaluation", "author").order_by("pk")[:50]) if athlete_self_view and show_training_reports else [],
            "evaluation_pain_enabled": evaluation_pain_enabled,
            "show_week_reports": show_week_reports,
            "week_report_notices": AthleteWeekReport.objects.filter(
                athlete=selected_athlete, trainer_comment_notice__isnull=False,
            ) if athlete_self_view and show_week_reports else [],
            "show_daily_vitals": show_daily_vitals,
            "show_oura_vitals_import": show_oura_vitals_import,
            "ayc_rowspan": ayc_rowspan,
            "is_coach_user": is_coach_user,
            "simple_diary_view": simple_diary_view,
            "coach_can_edit_training": coach_can_edit_training,
            "athlete_extended_edit_rights": bool(
                selected_athlete and getattr(selected_athlete, "extended_edit_rights", False)
            ),
            "zones_times_rows": _build_zones_times_rows(selected_athlete),
            "pending_evaluation_reminders": pending_evaluation_reminders,
            "enable_idle_evaluation_reminders": bool(athlete_self_view and show_training_reports),
        },
    )

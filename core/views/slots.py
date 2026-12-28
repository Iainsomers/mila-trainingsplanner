from datetime import date, date as date_cls, timedelta
import json
import re

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.http import require_GET, require_http_methods
from django.core.cache import cache
from django.db.models import Q
from django.db import transaction
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required

from core.alternative import split_alternative_segments
from core.models import (
    TrainingSlot,
    PlannerPasteUndo,
    TrainingSegment,
    SavedTrainingTemplate,
    StandardStrengthProgram,
    TrainingPlan,
    Athlete,
    AthleteBasePlanningBlock,
    AthleteBasePlanningSlot,
    RaceEntry,
    CoachAccess,
)
from core.planner_undo import PasteUndoRecorder, can_undo_paste, restore_paste
from core.parser import parse_segment_text
from core.training_text import normalize_watch_main_text, split_main_segments
from core.watch_processing import save_processed_main_reps
from core.views.training_photos import prepare_photo, copy_photo_ids
from core.models import TrainingPhoto
from core.wucd import apply_auto_wucd_texts, sync_athlete_auto_wucd_overrides

from .common import (
    _get_selected_plan,
    _get_selected_athlete_from_request,
    _filter_owned,
    _forbid_if_athlete_not_in_plan,
    _week_start,
    _week_days,
    _ensure_zone_in_text,
    _apply_parse_to_segment,
    _apply_mob_only,
    _compute_norm_distance_m,
    _get_effective_slot,
    _active_coach_user,
    _active_coach_can_edit,
    _can_edit_coach_owner,
    _is_coach_user,
)
from .athlete_identity import _athlete_for_user, _is_ayc_coach_user


def _forbid_if_not_plan_owner(request, plan):
    if plan and hasattr(plan, "owner"):
        owner_id = getattr(plan, "owner_id", None)
        if owner_id is None or owner_id == getattr(request.user, "id", None):
            return None
        active_owner = _active_coach_user(request)
        if (
            getattr(request.user, "is_staff", False)
            and owner_id == getattr(active_owner, "id", None)
            and _active_coach_can_edit(request)
        ):
            return None
        if _can_edit_coach_owner(request, owner_id):
            return None
        return HttpResponse("Forbidden", status=403)
    return None

STATS_VERSION_KEY = "mila:stats:version"


def _is_flex_planner_plan(plan) -> bool:
    name = (getattr(plan, "name", "") or "").strip()
    return bool(plan and name.startswith("Flex Planner"))


def _is_trainer_planning_plan(plan) -> bool:
    return bool(plan and getattr(plan, "plan_kind", "") == TrainingPlan.PLAN_KIND_TRAINER)


def _is_flex_source(request) -> bool:
    return (request.GET.get("source") == "flex") or (request.POST.get("source") == "flex")


def _is_athlete_year_source(request) -> bool:
    return (request.GET.get("source") == "athlete_year") or (request.POST.get("source") == "athlete_year")


def _flex_edit_plan_for_request(request, selected_plan, athlete):
    athlete_year_source = _is_athlete_year_source(request)
    if not (_is_flex_source(request) or athlete_year_source):
        return selected_plan
    if not athlete_year_source and _is_flex_planner_plan(selected_plan):
        return selected_plan

    # Flex Planner renders personal overrides from the active coach's Flex
    # Planner plan. A displayed source slot can belong to another coach's
    # trainer plan, so do not let that source plan's owner redirect the write
    # into a different Flex Planner plan (where the override would be saved
    # and load in the popup, but remain invisible in the current Flex view).
    if _is_flex_source(request):
        owner = _active_coach_user(request)
        if owner:
            plan = (
                TrainingPlan.objects
                .filter(owner=owner, name__startswith="Flex Planner")
                .order_by("id")
                .first()
            )
            if plan:
                return plan
            name = f"Flex Planner {getattr(owner, 'id', 'legacy')}"
            kwargs = {"owner": owner, "name": name}
            fields = {field.name for field in TrainingPlan._meta.fields}
            if "plan_kind" in fields:
                kwargs["plan_kind"] = TrainingPlan.PLAN_KIND_LEGACY
            if "start_date" in fields:
                kwargs["start_date"] = date_cls.today()
            if "end_date" in fields:
                kwargs["end_date"] = date_cls.today()
            if "description" in fields:
                kwargs["description"] = "Automatically created fallback plan for Flex Planner cells."
            return TrainingPlan.objects.create(**kwargs)

    owner = None
    if athlete_year_source:
        # AYC renders personal overrides from the active coach's Flex plan
        # (or the athlete owner's plan for an athlete login). Keep the modal
        # on that same plan even when the clicked cell carries a source-plan ID.
        owner = (
            _active_coach_user(request)
            if _is_ayc_coach_user(request.user)
            else getattr(athlete, "owner", None)
        )
    elif request.user.is_staff or request.user.is_superuser:
        if selected_plan and _can_edit_coach_owner(request, getattr(selected_plan, "owner_id", None)):
            owner = getattr(selected_plan, "owner", None)
        if owner is None and athlete is not None and _can_edit_coach_owner(
            request, getattr(athlete, "owner_id", None)
        ):
            owner = getattr(athlete, "owner", None)
        if owner is None:
            owner = _active_coach_user(request)
    if owner is None and athlete is not None:
        owner = getattr(athlete, "owner", None)
    if owner is None:
        owner = request.user

    plan = (
        TrainingPlan.objects
        .filter(owner=owner, name__startswith="Flex Planner")
        .order_by("id")
        .first()
    )
    if plan:
        return plan

    name = f"Flex Planner {getattr(owner, 'id', 'legacy')}"
    kwargs = {"owner": owner, "name": name}
    fields = {field.name for field in TrainingPlan._meta.fields}
    if "plan_kind" in fields:
        kwargs["plan_kind"] = TrainingPlan.PLAN_KIND_LEGACY
    if "start_date" in fields:
        kwargs["start_date"] = date_cls.today()
    if "end_date" in fields:
        kwargs["end_date"] = date_cls.today()
    if "description" in fields:
        kwargs["description"] = "Automatically created fallback plan for Flex Planner cells."
    return TrainingPlan.objects.create(**kwargs)


def _get_flex_athlete_from_request(request, selected_plan):
    # Flex cells can point at the underlying trainer plan while the actual
    # athlete-specific write belongs in the owner's Flex Planner plan.
    if not _is_flex_source(request):
        return None

    athlete_id = (request.GET.get("athlete") or request.POST.get("athlete") or "").strip()
    if not athlete_id.isdigit():
        return None

    qs = Athlete.objects.filter(id=int(athlete_id))
    if request.user.is_staff or request.user.is_superuser:
        qs = qs.filter(owner=_active_coach_user(request))
    elif not request.user.is_superuser:
        qs = qs.filter(owner=request.user)
    return qs.first()


def _athlete_uses_trainer_plan_in_base_planning(athlete, plan) -> bool:
    if not athlete or not plan:
        return False
    return AthleteBasePlanningSlot.objects.filter(
        block__athlete=athlete,
        mode=AthleteBasePlanningSlot.MODE_TRAINER,
        trainer_plan=plan,
    ).exists()


class _VirtualSegmentList:
    def __init__(self, segments):
        self._segments = segments

    def __iter__(self):
        return iter(self._segments)

    def all(self):
        return self._segments

    def exists(self):
        return bool(self._segments)

    def filter(self, **kwargs):
        items = self._segments
        for key, value in kwargs.items():
            if "__" in key:
                continue
            items = [seg for seg in items if getattr(seg, key, None) == value]
        return _VirtualSegmentList(items)

    def order_by(self, *args):
        return self

    def first(self):
        return self._segments[0] if self._segments else None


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
        self.standard_strength_program_id = getattr(standard_strength_program, "id", None) if standard_strength_program else None


class _VirtualSlot:
    def __init__(self, segments, segment_order=None):
        self.segment_order = segment_order or []
        self.segments = _VirtualSegmentList(segments)

    @property
    def display_segments(self):
        from core.segment_order import ordered_training_segments
        return ordered_training_segments(self.segments.all(), self.segment_order)

    @property
    def core_text(self):
        return " // ".join(seg.text for seg in self.segments.all() if seg.type == "CORE" and seg.text)


def _month_day_index_for_slot_reset(day):
    return date_cls(2024, day.month, day.day).timetuple().tm_yday


def _base_block_covers_day_for_slot_reset(block, day):
    start_idx = date_cls(2024, block.start_month, block.start_day).timetuple().tm_yday
    end_idx = date_cls(2024, block.end_month, block.end_day).timetuple().tm_yday
    day_idx = _month_day_index_for_slot_reset(day)
    if start_idx <= end_idx:
        return start_idx <= day_idx <= end_idx
    return day_idx >= start_idx or day_idx <= end_idx


def _base_planning_slot_for_slot_reset(athlete, day, slot_index):
    blocks = (
        AthleteBasePlanningBlock.objects
        .filter(athlete=athlete, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
        .prefetch_related("slots")
        .order_by("sort_order", "start_month", "start_day", "id")
    )
    applicable_blocks = [
        block for block in blocks
        if getattr(block, "effective_from", date_cls(1900, 1, 1)) <= day
    ]
    if not applicable_blocks:
        return None

    latest_effective_from = max(
        getattr(block, "effective_from", date_cls(1900, 1, 1))
        for block in applicable_blocks
    )
    for block in applicable_blocks:
        if getattr(block, "effective_from", date_cls(1900, 1, 1)) != latest_effective_from:
            continue
        if not _base_block_covers_day_for_slot_reset(block, day):
            continue
        for base_slot in block.slots.all():
            if base_slot.weekday == day.weekday() and base_slot.slot_index == slot_index:
                return base_slot
    return None


def _main_pace_athletes(plan, day, slot_index):
    targeted = plan.targeted_athlete_ids()
    assigned = AthleteBasePlanningSlot.objects.filter(
        trainer_plan=plan, mode=AthleteBasePlanningSlot.MODE_TRAINER,
        block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
        block__effective_from__lte=day, weekday=day.weekday(), slot_index=slot_index,
    ).values_list("block__athlete_id", flat=True)
    for athlete in Athlete.objects.filter(pk__in=targeted | set(assigned)):
        base = _base_planning_slot_for_slot_reset(athlete, day, slot_index)
        if base is None and athlete.pk in targeted:
            yield athlete
        elif base and base.mode == AthleteBasePlanningSlot.MODE_TRAINER and base.trainer_plan_id == plan.pk:
            yield athlete


def _main_pace_ranges(athletes):
    from .calendar import _zone_speed_mps

    ranges = {}
    for athlete in athletes:
        for zone in "123456":
            speed = _zone_speed_mps(athlete, f"Z{zone}")
            if speed:
                pace = 1000 / speed
                low, high = ranges.get(zone, (pace, pace))
                ranges[zone] = (min(low, pace), max(high, pace))
    return ranges


def _annotate_group_main_paces(slot, plan):
    from .calendar import _format_min_km_range, _format_rep_time_seconds, _segment_rep_distances_m, _segment_zone_labels

    adjustments = slot.main_pace_adjustments
    if not adjustments:
        return
    ranges = _main_pace_ranges(_main_pace_athletes(plan, slot.date, slot.slot_index))
    for segment in slot.segments.all():
        if segment.type != "CORE":
            continue
        distances = _segment_rep_distances_m(segment)
        labels = []
        for zone in _segment_zone_labels(segment):
            if zone not in adjustments or zone not in ranges:
                continue
            paces = [pace + adjustments[zone] for pace in ranges[zone]]
            label = _format_min_km_range(paces)
            if len(distances) == 1 and min(paces) > 0:
                times = list(dict.fromkeys(_format_rep_time_seconds(pace * distances[0] / 1000) for pace in paces))
                label = f"{'–'.join(times)} · {label}"
            if label:
                labels.append(f"Z{zone} {label}")
        if labels:
            segment.display_text = f"{segment.text} ({', '.join(labels)})"


def _virtual_segment_from_base_text(seg_type, text):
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


def _virtual_slot_from_base_training_for_slot_reset(text, running_zero_zone=False):
    values = {"WU": "", "MOB": "", "SPR": "", "CORE": "", "CORE2": "", "ALT": "", "CD": ""}
    raw = (text or "").strip()
    if not raw:
        return None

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

    segments = [
        _virtual_segment_from_base_text(seg_type, part)
        for seg_type in ("WU", "MOB", "SPR", "CORE", "CORE2", "ALT", "CD")
        if values.get(seg_type)
        for part in (split_main_segments(values[seg_type], split_hyphens=False) if seg_type == "SPR" else [values[seg_type]])
    ]
    if not segments:
        return None
    if running_zero_zone:
        for seg in segments:
            if seg.type in {"WU", "CD"} and not re.search(r"\bz\s*[0-6]\b", seg.text, re.I):
                seg.zone = "0"
    slot = _VirtualSlot(segments)
    slot.running_zero_zone = running_zero_zone
    return slot


def _virtual_slot_from_modal_prefill(request):
    fields = [
        ("WU", "prefill_wu"),
        ("MOB", "prefill_mob"),
        ("SPR", "prefill_sprint"),
        ("CORE", "prefill_core"),
        ("CORE2", "prefill_core2"),
        ("ALT", "prefill_alt"),
        ("CD", "prefill_cd"),
    ]
    segments = []
    for seg_type, param in fields:
        text = (request.GET.get(param) or request.POST.get(param) or "").strip()
        if text:
            parts = split_main_segments(text, split_hyphens=False) if seg_type == "SPR" else [text]
            segments.extend(_virtual_segment_from_base_text(seg_type, part) for part in parts)
    return _VirtualSlot(segments) if segments else None


def _race_entry_count_for_slot_reset(entry):
    if bool(entry.target_selected):
        return 3
    if bool(entry.coach_selected) or bool(getattr(entry, "athlete_selected", False)):
        return 1
    return 0


def _race_distance_m_for_slot_reset(entry):
    distance = entry.race_distance
    if distance.custom_distance_m:
        return distance.custom_distance_m
    match = re.search(r"\d+", distance.distance or "")
    return int(match.group(0)) if match else None


def _virtual_race_slot_for_slot_reset(athlete, day):
    entries = (
        RaceEntry.objects
        .filter(athlete=athlete, race_distance__race__date=day)
        .filter(Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True))
        .select_related("race_distance", "race_distance__race")
        .order_by("race_distance__id")
    )
    segments = []
    for entry in entries:
        count = _race_entry_count_for_slot_reset(entry)
        if count <= 0:
            continue
        distance = entry.race_distance
        race = distance.race
        distance_m = _race_distance_m_for_slot_reset(entry)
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
    return _VirtualSlot(segments) if segments else None


def _fallback_slot_after_flex_reset(athlete, day, slot_index):
    if slot_index == 2:
        race_slot = _virtual_race_slot_for_slot_reset(athlete, day)
        if race_slot:
            return race_slot

    base_planning_slot = _base_planning_slot_for_slot_reset(athlete, day, slot_index)
    if not base_planning_slot:
        return None

    if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_planning_slot.trainer_plan_id:
        trainer_slot = (
            TrainingSlot.objects
            .filter(plan_id=base_planning_slot.trainer_plan_id, athlete__isnull=True, date=day, slot_index=slot_index)
            .prefetch_related("segments")
            .first()
        )
        if trainer_slot and trainer_slot.segments.exists():
            return trainer_slot
        return None

    if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
        return _virtual_slot_from_base_training_for_slot_reset(base_planning_slot.training_text, base_planning_slot.running_zero_zone)

    return None


_CORE_ZONE_RANGE_RE = re.compile(r"^(.*?)(?:\s+|\b)z\s*([0-6])\s*(?:-|>)\s*z\s*([0-6])\s*$", re.IGNORECASE)
_CORE_T_RANGE_RE = re.compile(r"^(.*?)(?:\s+|\b)(?:T\s*)?(TM|THM|T4|8|15|3|5|10|1|6|600|800|1000|1500|3000|5000|10000)(?:\s+z\s*([0-6]))?\s*(?:-|>)\s*(?:T\s*)?(TM|THM|T4|8|15|3|5|10|1|6|600|800|1000|1500|3000|5000|10000)(?:\s+z\s*([0-6]))?\s*$", re.IGNORECASE)


def _format_distance_text(distance_m: int) -> str:
    if int(distance_m) % 1000 == 0:
        return f"{int(distance_m) // 1000}km"
    return f"{int(distance_m)}m"


def _format_duration_text(duration_s: int) -> str:
    if int(duration_s) % 60 == 0:
        return f"{int(duration_s) // 60}'"
    minutes = int(duration_s) // 60
    seconds = int(duration_s) % 60
    return f"{minutes}:{seconds:02d}"


def _build_progressive_split_parse(parsed, zone: int, index: int):
    half_distance = _split_value_evenly(parsed.distance_m, 2, index)
    half_duration = _split_value_evenly(parsed.duration_s, 2, index)

    if parsed.rep_distance_m is not None and parsed.reps is not None:
        total_distance = int(parsed.reps) * int(parsed.rep_distance_m)
        split_distance = _split_value_evenly(total_distance, 2, index)
        return {
            "zone": zone,
            "distance_m": int(split_distance or 0),
            "reps": None,
            "rep_distance_m": None,
            "duration_s": None,
            "t_type": (parsed.t_type or ""),
            "message": f"Recognized: progressive split to Z{zone} → {int(split_distance or 0)}m",
        }

    if half_distance is not None:
        return {
            "zone": zone,
            "distance_m": int(half_distance),
            "reps": None,
            "rep_distance_m": None,
            "duration_s": None,
            "t_type": (parsed.t_type or ""),
            "message": f"Recognized: progressive split to Z{zone} → {int(half_distance)}m",
        }

    if half_duration is not None:
        return {
            "zone": zone,
            "distance_m": None,
            "reps": None,
            "rep_distance_m": None,
            "duration_s": int(half_duration),
            "t_type": (parsed.t_type or ""),
            "message": f"Recognized: progressive split to Z{zone} → {int(half_duration)}s",
        }

    return None



def _build_progressive_split_text(parse_data: dict) -> str:
    reps = parse_data.get("reps")
    rep_distance_m = parse_data.get("rep_distance_m")
    distance_m = parse_data.get("distance_m")
    duration_s = parse_data.get("duration_s")
    zone = parse_data.get("zone")
    t_type = parse_data.get("t_type") or ""

    parts = []

    if reps is not None and rep_distance_m is not None:
        parts.append(f"{int(reps)}*{_format_distance_text(int(rep_distance_m))}")
    elif distance_m is not None:
        parts.append(_format_distance_text(int(distance_m)))
    elif duration_s is not None:
        parts.append(_format_duration_text(int(duration_s)))

    if t_type:
        parts.append(f"T{_display_t_type_label(t_type)}")
    if zone:
        parts.append(f"Z{int(zone)}")

    return " ".join(parts).strip()


def _t_type_progressive_zone(t_type: str, explicit_zone=None):
    if explicit_zone is not None:
        return int(explicit_zone)

    t = _normalize_t_type_label(t_type)
    if t in ("600", "800", "1000", "1500", "T4"):
        return 5
    if t in ("5000", "10000"):
        return 4
    if t == "THM":
        return 3
    if t == "TM":
        return 2
    if t == "3000":
        return 4
    return 4


def _parse_progressive_t_source(prefix: str, t_type: str, explicit_zone=None):
    zone = _t_type_progressive_zone(t_type, explicit_zone)
    if zone is None:
        return None
    t_type = _normalize_t_type_label(t_type)
    return _parse_core_segment_text(f"{prefix} T{_display_t_type_label(t_type)} Z{zone}")


def _build_progressive_t_split_parse(parsed, t_type: str, explicit_zone, index: int):
    zone = _t_type_progressive_zone(t_type, explicit_zone)
    if zone is None:
        return None

    split_parse = _build_progressive_split_parse(parsed, zone, index)
    if not split_parse:
        return None

    split_parse["t_type"] = _normalize_t_type_label(t_type)
    if split_parse.get("distance_m") is not None:
        split_parse["message"] = f"Recognized: progressive split to T{_display_t_type_label(t_type)} / Z{zone} → {int(split_parse['distance_m'])}m"
    elif split_parse.get("duration_s") is not None:
        split_parse["message"] = f"Recognized: progressive split to T{_display_t_type_label(t_type)} / Z{zone} → {int(split_parse['duration_s'])}s"
    else:
        split_parse["message"] = f"Recognized: progressive split to T{_display_t_type_label(t_type)} / Z{zone}"
    return split_parse


def _core_t_range_parts(part: str):
    s = (part or "").strip()
    m = _CORE_T_RANGE_RE.match(s)
    if not m:
        return None

    prefix = (m.group(1) or "").strip()
    t_from = _normalize_t_type_label(m.group(2))
    zone_from = int(m.group(3)) if m.group(3) else None
    t_to = _normalize_t_type_label(m.group(4))
    zone_to = int(m.group(5)) if m.group(5) else None

    if not prefix:
        return None

    source_parse = _parse_progressive_t_source(prefix, t_from, zone_from)
    if not source_parse or not source_parse.ok:
        return None

    first_parse = _build_progressive_t_split_parse(source_parse, t_from, zone_from, 0)
    second_parse = _build_progressive_t_split_parse(source_parse, t_to, zone_to, 1)

    if not first_parse or not second_parse:
        return None

    return {
        "source_text": s,
        "source_parse": source_parse,
        "first_parse": first_parse,
        "second_parse": second_parse,
    }


def _core_zone_range_parts(part: str):
    s = (part or "").strip()
    m = _CORE_ZONE_RANGE_RE.match(s)
    if not m:
        return None

    prefix = (m.group(1) or "").strip()
    zone_from = int(m.group(2))
    zone_to = int(m.group(3))

    if not prefix:
        return None

    source_parse = _parse_core_segment_text(f"{prefix} z{zone_from}")
    if not source_parse.ok:
        return None

    first_parse = _build_progressive_split_parse(source_parse, zone_from, 0)
    second_parse = _build_progressive_split_parse(source_parse, zone_to, 1)

    if not first_parse or not second_parse:
        return None

    return {
        "source_text": s,
        "source_parse": source_parse,
        "first_parse": first_parse,
        "second_parse": second_parse,
    }


def _split_value_evenly(total, pieces, index):
    if total is None:
        return None
    base = int(total) // pieces
    remainder = int(total) % pieces
    return base + (1 if index >= (pieces - remainder) else 0)




def _normalize_t_type_label(value: str) -> str:
    v = str(value or "").strip().upper()
    mapping = {
        "8": "800",
        "6": "600",
        "1": "1000",
        "15": "1500",
        "3": "3000",
        "5": "5000",
        "10": "10000",
    }
    return mapping.get(v, v)


def _display_t_type_label(value: str) -> str:
    v = _normalize_t_type_label(value)
    mapping = {
        "600": "6",
        "800": "8",
        "1000": "1",
        "1500": "15",
        "3000": "3",
        "5000": "5",
        "10000": "10",
    }
    return mapping.get(v, v)


_T_TYPE_RE = re.compile(r"\bT\s*(TM|THM|T4|8|15|3|5|10|1|6|600|800|1000|1500|3000|5000|10000)\b", re.IGNORECASE)
_CORE_REPEATED_SET_RE = re.compile(r"^\s*(\d+)\s*(?:x|\*|×)\s*\(\s*(.+?)\s*\)\s*$", re.IGNORECASE)


def _parse_core_segment_text(text: str):
    s = (text or "").strip()
    if not s:
        return None
    zone_required = _T_TYPE_RE.search(s) is None
    return parse_segment_text(s, zone_required=zone_required)


def _expand_repeated_core_set_parts(text: str):
    """
    Preserve repeated mixed-zone set notation as a single CORE segment.

    Example:
    25*(300m z2-100m z1)
    stays exactly as-is.
    """
    s = (text or "").strip()
    return [s] if s else []


def _bump_stats_version():
    try:
        cache.incr(STATS_VERSION_KEY)
    except Exception:
        # fallback for caches that don't support incr
        try:
            v = cache.get(STATS_VERSION_KEY) or 0
            cache.set(STATS_VERSION_KEY, int(v) + 1, None)
        except Exception:
            pass


def _tb_flag(request, key: str, default: bool = True) -> bool:
    """All training-builder fields are always available."""
    return True



def _deserialize_slot_template_text(text: str) -> dict:
    out = {"WU":"","MOB":"","SPR":"","CORE":"","CORE2":"","ALT":"","CD":"","ORDER":""}
    current_key = None
    for line in (text or "").splitlines():
        key, separator, value = line.partition("=")
        key = key.strip().upper()
        if separator and key in out:
            current_key = key
            out[key] = value.strip()
        elif current_key:
            out[current_key] += "\n" + line
    return out


def _saved_templates_for_user(user_or_request):
    request = user_or_request if hasattr(user_or_request, "user") else None
    user = request.user if request else user_or_request
    if not user or not getattr(user, "is_authenticated", False):
        return SavedTrainingTemplate.objects.none()
    if request and (user.is_staff or user.is_superuser):
        return SavedTrainingTemplate.objects.filter(owner=_active_coach_user(request)).order_by("name", "id")
    return SavedTrainingTemplate.objects.filter(
        Q(owner=user) | Q(owner__shared_with_others__grantee=user)
    ).distinct().order_by("name", "id")


def _standard_strength_programs_for_user(user_or_request):
    request = user_or_request if hasattr(user_or_request, "user") else None
    user = request.user if request else user_or_request
    if not user or not getattr(user, "is_authenticated", False):
        return StandardStrengthProgram.objects.none()
    if request and (user.is_staff or user.is_superuser):
        return (
            StandardStrengthProgram.objects
            .filter(owner=_active_coach_user(request))
            .order_by("sort_order", "name", "id")
        )
    return (
        StandardStrengthProgram.objects
        .filter(Q(owner=user) | Q(owner__shared_with_others__grantee=user))
        .distinct()
        .order_by("sort_order", "name", "id")
    )


def _standard_strength_for_user(user_or_request, program_id):
    request = user_or_request if hasattr(user_or_request, "user") else None
    user = request.user if request else user_or_request
    if not program_id or not str(program_id).isdigit():
        return None
    if request and (user.is_staff or user.is_superuser):
        return (
            StandardStrengthProgram.objects
            .filter(owner=_active_coach_user(request), id=int(program_id))
            .first()
        )
    return (
        StandardStrengthProgram.objects
        .filter(Q(owner=user) | Q(owner__shared_with_others__grantee=user))
        .filter(id=int(program_id))
        .first()
    )


def _serialize_slot_template_text(wu_text, mob_text, sprint_text, core_text, core2_text, alt_text, cd_text, segment_order=None) -> str:
    from core.segment_order import normalize_segment_order
    parts = [
        "ORDER=" + ",".join(normalize_segment_order(segment_order)),
        f"WU={wu_text or ''}",
        f"MOB={mob_text or ''}",
        f"SPR={sprint_text or ''}",
        f"CORE={core_text or ''}",
        f"CORE2={core2_text or ''}",
        f"ALT={alt_text or ''}",
        f"CD={cd_text or ''}",
    ]
    return "\n".join(parts)


# -----------------------------
# Week copy/paste (BASE only)
# -----------------------------
@require_http_methods(["POST"])
def week_copy(request, yyyy, mm, dd):
    selected_plan = _get_selected_plan(request)
    forbid_owner = _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner
    if not selected_plan:
        return HttpResponse("No plan", status=400)

    week_start = _week_start(date_cls(int(yyyy), int(mm), int(dd)))

    payload = {
        "source_plan_id": selected_plan.id,
        "source_week_start": week_start.isoformat(),
        "orders": {},
        "days": {},
    }

    for offset, day in enumerate(_week_days(week_start)):
        offset_key = str(offset)
        payload["days"][offset_key] = {}

        for slot_index in (1, 2):
            base_slot = (
                TrainingSlot.objects.filter(
                    plan=selected_plan,
                    athlete__isnull=True,
                    date=day,
                    slot_index=slot_index,
                )
                .prefetch_related("segments")
                .first()
            )

            if not base_slot:
                payload["days"][offset_key][str(slot_index)] = []
                continue

            segs = []
            for seg in base_slot.segments.order_by("order", "id"):
                segs.append({
                    "type": seg.type,
                    "order": int(seg.order or 0),
                    "text": seg.text or "",
                    "photo_ids": list(getattr(seg, "photo_ids", []) or []),
                    "zone": (seg.zone or ""),
                    "reps": int(seg.reps or 1),
                    "distance_m": int(seg.distance_m) if seg.distance_m is not None else None,
                    "duration_s": int(seg.duration_s) if seg.duration_s is not None else None,
                    "norm_distance_m": int(seg.norm_distance_m) if seg.norm_distance_m is not None else None,
                    "parse_ok": bool(seg.parse_ok),
                    "parse_message": seg.parse_message or "",
                    "special": (getattr(seg, "special", "") or ""),
                    "t_type": (getattr(seg, "t_type", "") or ""),
                })

            payload["days"][offset_key][str(slot_index)] = segs
            payload["orders"][offset_key + ":" + str(slot_index)] = base_slot.segment_order

    request.session["week_clipboard"] = payload
    request.session.modified = True

    resp = HttpResponse("")
    resp["HX-Refresh"] = "true"
    return resp


@require_http_methods(["POST"])
@transaction.atomic
def week_paste(request, yyyy, mm, dd):
    selected_plan = _get_selected_plan(request)
    forbid_owner = _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner
    if not selected_plan:
        return HttpResponse("No plan", status=400)

    clipboard = request.session.get("week_clipboard")
    if not clipboard or not isinstance(clipboard, dict):
        return HttpResponse("No week clipboard", status=400)

    week_start = _week_start(date_cls(int(yyyy), int(mm), int(dd)))
    days_payload = clipboard.get("days") or {}
    if not isinstance(days_payload, dict):
        return HttpResponse("Invalid week clipboard", status=400)

    undo = PasteUndoRecorder(request, PlannerPasteUndo.GENERAL, selected_plan)
    for offset, day in enumerate(_week_days(week_start)):
        offset_key = str(offset)
        day_slots = days_payload.get(offset_key) or {}
        if not isinstance(day_slots, dict):
            day_slots = {}

        for slot_index in (1, 2):
            segs = day_slots.get(str(slot_index), [])
            if not isinstance(segs, list):
                segs = []

            undo.remember(day, slot_index)
            base_slot, _ = TrainingSlot.objects.get_or_create(
                plan=selected_plan,
                athlete=None,
                date=day,
                slot_index=slot_index,
            )

            base_slot.segments.all().delete()
            now = timezone.now()

            for item in segs:
                if not isinstance(item, dict):
                    continue

                seg = base_slot.segments.create(
                    type=item.get("type") or "CORE",
                    text=item.get("text") or "",
                    order=int(item.get("order") or 0),
                )
                seg.photo_ids = copy_photo_ids(request, item.get("photo_ids"))
                seg.watch_alternative_data = item.get("watch_alternative_data") or {}
                seg.zone = (item.get("zone") or "")
                seg.reps = int(item.get("reps") or 1)
                seg.distance_m = item.get("distance_m", None)
                seg.duration_s = item.get("duration_s", None)
                seg.norm_distance_m = item.get("norm_distance_m", None)
                seg.parse_ok = bool(item.get("parse_ok"))
                seg.parse_message = item.get("parse_message") or ""
                seg.special = item.get("special") or ""
                if hasattr(seg, "t_type"):
                    seg.t_type = item.get("t_type") or ""
                seg.parsed_at = now
                seg.save()

            from core.segment_order import apply_segment_order
            apply_segment_order(base_slot, clipboard.get("orders", {}).get(str(offset) + ":" + str(slot_index)))

    undo.finish()
    transaction.on_commit(_bump_stats_version)

    resp = HttpResponse("")
    resp["HX-Refresh"] = "true"
    return resp


@require_http_methods(["POST"])
def week_clipboard_clear(request):
    request.session.pop("week_clipboard", None)
    request.session.modified = True
    resp = HttpResponse("")
    resp["HX-Refresh"] = "true"
    return resp


# -----------------------------
# Slot endpoints
# -----------------------------
def slot_detail(request, slot_id):
    slot = get_object_or_404(TrainingSlot, id=slot_id)
    segments = slot.display_segments

    return HttpResponse(
        "<h3>Training detail</h3>"
        f"<p>{slot.date} – slot {slot.slot_index}</p>"
        f"<p><b>Main:</b> {escape(slot.core_text())}</p>"
        "<hr>"
        + "<br>".join(escape(f"{s.get_type_display()}: {s.text}") for s in segments)
    )


@require_GET
def slot_open(request, y, m, d, slot_index):
    selected_plan = _get_selected_plan(request)
    forbid_owner = _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner

    day = date(int(y), int(m), int(d))
    slot, _ = TrainingSlot.objects.get_or_create(
        date=day,
        slot_index=int(slot_index),
        plan=selected_plan,
        athlete=None,
    )
    return redirect("slot_detail", slot_id=slot.id)


@require_http_methods(["POST"])
def slot_copy(request, yyyy, mm, dd, slot_index):
    selected_plan = _get_selected_plan(request)

    # In Flex Planner the displayed source may belong to a shared trainer
    # plan.  Copying only needs read access to that source; the write happens
    # later through the athlete owner's Flex Planner plan.
    if _is_flex_source(request):
        requested_plan_id = (request.GET.get("plan") or request.POST.get("plan") or "").strip()
        if requested_plan_id.isdigit():
            candidate = TrainingPlan.objects.filter(id=int(requested_plan_id)).first()
            if candidate:
                active_owner = _active_coach_user(request)
                can_read_source = (
                    candidate.owner_id == getattr(request.user, "id", None)
                    or candidate.owner_id == getattr(active_owner, "id", None)
                    or CoachAccess.objects.filter(owner_id=candidate.owner_id, grantee=request.user).exists()
                )
                if can_read_source:
                    selected_plan = candidate

    d = date_cls(int(yyyy), int(mm), int(dd))
    slot_index = int(slot_index)
    athlete = _get_flex_athlete_from_request(request, selected_plan) if _is_flex_source(request) else None
    if not athlete:
        athlete = _get_selected_athlete_from_request(request)
    if not athlete and _is_flex_source(request):
        athlete = _get_flex_athlete_from_request(request, selected_plan)

    write_plan = _flex_edit_plan_for_request(request, selected_plan, athlete)
    forbid_owner = _forbid_if_not_plan_owner(request, write_plan)
    if forbid_owner:
        return forbid_owner

    source_is_base_trainer_plan = (
        _is_flex_source(request)
        and _athlete_uses_trainer_plan_in_base_planning(athlete, selected_plan)
    )
    forbid = None if (
        _is_flex_planner_plan(selected_plan)
        or source_is_base_trainer_plan
    ) else _forbid_if_athlete_not_in_plan(selected_plan, athlete)
    if forbid:
        return forbid

    eff = _get_effective_slot(selected_plan, athlete, d, slot_index, prefetch_segments=True)
    visible_slot = eff["visible_slot"]
    has_fix = eff["has_fix"]
    if _is_flex_source(request) and _is_flex_planner_plan(selected_plan) and not visible_slot:
        visible_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
        has_fix = False

    segments_payload = []
    if visible_slot:
        for seg in visible_slot.segments.order_by("order", "id"):
            segments_payload.append({
                "type": seg.type,
                "order": int(getattr(seg, "order", 0) or 0),
                "text": seg.text or "",
                "photo_ids": list(getattr(seg, "photo_ids", []) or []),
                "zone": (seg.zone or ""),
                "reps": int(seg.reps or 1),
                "distance_m": int(seg.distance_m) if seg.distance_m is not None else None,
                "duration_s": int(seg.duration_s) if seg.duration_s is not None else None,
                "norm_distance_m": int(seg.norm_distance_m) if seg.norm_distance_m is not None else None,
                "parse_ok": bool(getattr(seg, "parse_ok", False)),
                "parse_message": getattr(seg, "parse_message", "") or "",
                "special": (getattr(seg, "special", "") or ""),
                "t_type": (getattr(seg, "t_type", "") or ""),
                "standard_strength_program_id": getattr(seg, "standard_strength_program_id", None),
            })

    request.session["training_clipboard"] = {
        "source_date": d.isoformat(),
        "source_slot_index": slot_index,
        "plan_id": selected_plan.id if selected_plan else None,
        "athlete_id": athlete.id if athlete else None,
        "copied_from_has_fix": bool(has_fix),
        "segments": segments_payload,
        "segment_order": getattr(visible_slot, "segment_order", []),
    }
    request.session.modified = True

    resp = HttpResponse("")
    resp["HX-Trigger"] = "closeModal"
    resp["HX-Refresh"] = "true"
    return resp


@require_http_methods(["POST"])
@transaction.atomic
def slot_paste(request, yyyy, mm, dd, slot_index):
    selected_plan = _get_selected_plan(request)

    clipboard = request.session.get("training_clipboard")
    if not clipboard or not isinstance(clipboard, dict):
        return HttpResponse("No clipboard", status=400)

    segments_payload = clipboard.get("segments") or []
    if not isinstance(segments_payload, list):
        return HttpResponse("Invalid clipboard", status=400)

    d = date_cls(int(yyyy), int(mm), int(dd))
    slot_index = int(slot_index)
    athlete = _get_selected_athlete_from_request(request)
    if not athlete:
        athlete = _get_flex_athlete_from_request(request, selected_plan)

    # Manual Flex edits already route to the owner's Flex Planner plan. Keep
    # drag/copy consistent so a paste creates an athlete override there too,
    # even when the visible source/target cell came from a trainer plan.
    selected_plan = _flex_edit_plan_for_request(request, selected_plan, athlete)

    forbid_owner = _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner

    forbid = None if _is_flex_planner_plan(selected_plan) else _forbid_if_athlete_not_in_plan(selected_plan, athlete)
    if forbid:
        return forbid

    scope = PlannerPasteUndo.INDIVIDUAL if _is_flex_source(request) else PlannerPasteUndo.GENERAL
    if _is_athlete_year_source(request):
        scope = ""
    undo = PasteUndoRecorder(request, scope, selected_plan, athlete)
    undo.remember(d, slot_index)

    if athlete:
        slot, _ = TrainingSlot.objects.get_or_create(date=d, slot_index=slot_index, plan=selected_plan, athlete=athlete)
        is_override = True
    else:
        slot, _ = TrainingSlot.objects.get_or_create(date=d, slot_index=slot_index, plan=selected_plan, athlete=None)
        is_override = False

    slot.segments.all().delete()
    watch_origin = (request.POST.get("watch_origin") or "").strip().lower()
    watch_loads = []
    if watch_origin in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        try:
            decoded_loads = json.loads(request.POST.get("watch_loads") or "[]")
            if isinstance(decoded_loads, list):
                watch_loads = [item for item in decoded_loads if isinstance(item, dict)]
        except (TypeError, ValueError):
            watch_loads = []
    slot.source = watch_origin if watch_origin in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"} else "planned"
    slot.watch_loads = watch_loads
    slot.save(update_fields=["source", "watch_loads", "updated_at"])

    now = timezone.now()

    for item in segments_payload:
        if not isinstance(item, dict):
            continue

        seg = slot.segments.create(
            type=item.get("type") or "CORE",
            text=item.get("text") or "",
            order=int(item.get("order") or 0),
        )
        seg.photo_ids = copy_photo_ids(request, item.get("photo_ids"))
        seg.zone = (item.get("zone") or "")
        seg.reps = int(item.get("reps") or 1)
        seg.distance_m = item.get("distance_m", None)
        seg.duration_s = item.get("duration_s", None)
        seg.norm_distance_m = item.get("norm_distance_m", None)
        seg.parse_ok = bool(item.get("parse_ok"))
        seg.parse_message = item.get("parse_message") or ""
        seg.special = item.get("special") or ""
        if hasattr(seg, "t_type"):
            seg.t_type = item.get("t_type") or ""
        strength_id = item.get("standard_strength_program_id")
        if strength_id:
            seg.standard_strength_program = _standard_strength_for_user(request, strength_id)
        seg.parsed_at = now
        seg.save()

    from core.segment_order import apply_segment_order
    apply_segment_order(slot, clipboard.get("segment_order"))
    save_processed_main_reps(slot)

    undo.finish()
    transaction.on_commit(_bump_stats_version)

    cell_template = "core/partials/trainer_planning_cell.html" if _is_trainer_planning_plan(selected_plan) else "core/partials/calendar_cell.html"
    cell_context = {"day": d, "slot": slot, "slot_index": slot_index, "oob": True, "selected_plan": selected_plan}
    if not _is_trainer_planning_plan(selected_plan):
        cell_context.update({"selected_athlete": athlete, "is_override": is_override})
    cell_html = render_to_string(cell_template, cell_context, request=request)
    resp = HttpResponse(cell_html)
    resp["HX-Refresh"] = "true"
    return resp


def _week_segment_payload(slot):
    if not slot:
        return []
    return [{
        "type": seg.type,
        "order": int(getattr(seg, "order", 0) or 0),
        "text": seg.text or "",
        "photo_ids": list(getattr(seg, "photo_ids", []) or []),
        "watch_alternative_data": getattr(seg,"watch_alternative_data",{}) or {},
        "zone": seg.zone or "",
        "reps": int(seg.reps or 1),
        "distance_m": int(seg.distance_m) if seg.distance_m is not None else None,
        "duration_s": int(seg.duration_s) if seg.duration_s is not None else None,
        "norm_distance_m": int(seg.norm_distance_m) if seg.norm_distance_m is not None else None,
        "parse_ok": bool(getattr(seg, "parse_ok", False)),
        "parse_message": getattr(seg, "parse_message", "") or "",
        "special": getattr(seg, "special", "") or "",
        "t_type": getattr(seg, "t_type", "") or "",
        "standard_strength_program_id": getattr(seg, "standard_strength_program_id", None),
    } for seg in slot.segments.order_by("order", "id")]


def _watch_version_payload(slot):
    return {"segments": _week_segment_payload(slot), "segment_order": slot.segment_order, "source": slot.source,
            "watch_loads": slot.watch_loads, "watch_main_reps": slot.watch_main_reps}


@require_http_methods(["POST"])
def flex_week_copy(request):
    """Store one displayed athlete week for later paste in Flex Planner."""
    athlete = _get_flex_athlete_from_request(request, None)
    if not athlete:
        return HttpResponse("Athlete required", status=400)
    payload_raw = request.POST.get("payload") or ""
    try:
        payload = json.loads(payload_raw)
    except (TypeError, ValueError):
        return HttpResponse("Invalid week clipboard", status=400)
    if not isinstance(payload, dict) or not isinstance(payload.get("days"), list):
        return HttpResponse("Invalid week clipboard", status=400)
    from core.segment_order import normalize_segment_order
    try:
        for day in payload["days"]:
            if isinstance(day, dict):
                for item in day.values():
                    if isinstance(item, dict):
                        normalize_segment_order(item.get("segment_order"))
    except ValueError:
        return HttpResponse("Invalid training segment order", status=400)
    request.session["flex_week_clipboard"] = {
        "athlete_id": athlete.id,
        "source_week_start": request.POST.get("source_week_start") or "",
        "days": payload["days"],
    }
    request.session.modified = True
    return HttpResponse("")


@require_http_methods(["POST"])
@transaction.atomic
def flex_week_paste(request):
    clipboard = request.session.get("flex_week_clipboard")
    if not isinstance(clipboard, dict) or not isinstance(clipboard.get("days"), list):
        return HttpResponse("No week clipboard", status=400)
    athlete = _get_flex_athlete_from_request(request, None)
    if not athlete:
        return HttpResponse("Athlete required", status=400)
    try:
        target_start = date_cls.fromisoformat(request.POST.get("target_week_start") or "")
    except ValueError:
        return HttpResponse("Invalid target week", status=400)

    write_plan = _flex_edit_plan_for_request(request, None, athlete)
    forbid = _forbid_if_not_plan_owner(request, write_plan)
    if forbid:
        return forbid
    undo = PasteUndoRecorder(request, PlannerPasteUndo.INDIVIDUAL, write_plan, athlete)
    days = clipboard["days"]
    now = timezone.now()
    for offset, day_data in enumerate(days[:7]):
        if not isinstance(day_data, dict):
            continue
        day = target_start + timedelta(days=offset)
        for slot_index in (1, 2):
            item = day_data.get(str(slot_index), day_data.get(slot_index))
            if not isinstance(item, dict) or item.get("skip"):
                continue
            undo.remember(day, slot_index)
            slot, _ = TrainingSlot.objects.get_or_create(
                date=day, slot_index=slot_index, plan=write_plan, athlete=athlete
            )
            slot.segments.all().delete()
            slot.source = "planned"
            slot.watch_loads = []
            slot.save(update_fields=["source", "watch_loads", "updated_at"])
            for segment in item.get("segments") or []:
                if not isinstance(segment, dict):
                    continue
                seg = slot.segments.create(
                    type=segment.get("type") or "CORE",
                    text=segment.get("text") or "",
                    order=int(segment.get("order") or 0),
                )
                seg.photo_ids = copy_photo_ids(request, segment.get("photo_ids"))
                seg.watch_alternative_data = segment.get("watch_alternative_data") or {}
                seg.zone = segment.get("zone") or ""
                seg.reps = int(segment.get("reps") or 1)
                seg.distance_m = segment.get("distance_m")
                seg.duration_s = segment.get("duration_s")
                seg.norm_distance_m = segment.get("norm_distance_m")
                seg.parse_ok = bool(segment.get("parse_ok"))
                seg.parse_message = segment.get("parse_message") or ""
                seg.special = segment.get("special") or ""
                if hasattr(seg, "t_type"):
                    seg.t_type = segment.get("t_type") or ""
                strength_id = segment.get("standard_strength_program_id")
                if strength_id:
                    seg.standard_strength_program = _standard_strength_for_user(request, strength_id)
                seg.parsed_at = now
                seg.save()
            from core.segment_order import apply_segment_order
            apply_segment_order(slot, item.get("segment_order"))
            save_processed_main_reps(slot)
    undo.finish()
    transaction.on_commit(_bump_stats_version)
    request.session.pop("flex_week_clipboard", None)
    request.session.modified = True
    return HttpResponse("", headers={"HX-Refresh": "true"})


@login_required
@require_http_methods(["POST"])
@transaction.atomic
def planner_paste_undo(request, token):
    get_user_model().objects.select_for_update().get(pk=request.user.pk)
    undo = PlannerPasteUndo.objects.select_for_update().filter(user=request.user, token=token).first()
    if undo is None:
        return HttpResponse("No recent paste to undo. Reload the page.", status=409)
    if not can_undo_paste(request, undo.scope, undo.plan, undo.athlete):
        return HttpResponse("Forbidden", status=403)
    if not restore_paste(undo):
        return HttpResponse("The destination has changed since the paste. Undo is no longer safe.", status=409)
    transaction.on_commit(_bump_stats_version)
    return HttpResponse("", headers={"HX-Refresh": "true"})


@require_http_methods(["POST"])
def slot_clipboard_clear(request):
    request.session.pop("training_clipboard", None)
    request.session.modified = True
    resp = HttpResponse("")
    resp["HX-Trigger"] = "closeModal"
    resp["HX-Refresh"] = "true"
    return resp


@require_http_methods(["POST"])
def slot_reset_override(request, yyyy, mm, dd, slot_index):
    selected_plan = _get_selected_plan(request)
    forbid_owner = _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner

    athlete = _get_selected_athlete_from_request(request)
    if not athlete:
        athlete = _get_flex_athlete_from_request(request, selected_plan)
    if not athlete:
        return HttpResponse("No athlete", status=400)

    # Flex cells may point at the underlying trainer plan in their URL, while
    # the personal override is stored in the owner's Flex Planner plan. Reset
    # must therefore resolve the same edit plan as slot_modal before deleting.
    if _is_flex_source(request):
        selected_plan = _flex_edit_plan_for_request(request, selected_plan, athlete)

    forbid = None if _is_flex_planner_plan(selected_plan) else _forbid_if_athlete_not_in_plan(selected_plan, athlete)
    if forbid:
        return forbid

    d = date_cls(int(yyyy), int(mm), int(dd))
    slot_index = int(slot_index)

    TrainingSlot.objects.filter(plan=selected_plan, athlete=athlete, date=d, slot_index=slot_index).delete()
    _bump_stats_version()

    fallback_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index) if _is_flex_planner_plan(selected_plan) else (
        TrainingSlot.objects.filter(
            plan=selected_plan, athlete__isnull=True, date=d, slot_index=slot_index
        ).prefetch_related("segments").first()
    )

    cell_html = render_to_string(
        "core/partials/calendar_cell.html",
        {
            "day": d,
            "slot": fallback_slot,
            "slot_index": slot_index,
            "oob": True,
            "selected_plan": selected_plan,
            "selected_athlete": athlete,
            "is_override": False,
            "cell_source": "flex" if _is_flex_planner_plan(selected_plan) else "",
        },
        request=request,
    )
    resp = HttpResponse(cell_html)
    resp["HX-Trigger"] = "closeModal"
    resp["HX-Refresh"] = "true"
    return resp


# -----------------------------
# Slot modal (training builder)
# -----------------------------
@require_http_methods(["GET", "POST"])
@transaction.atomic
def slot_modal(request, yyyy, mm, dd, slot_index):
    selected_plan = _get_selected_plan(request)
    is_athlete_year_calendar = (request.GET.get("source") == "athlete_year") or (request.POST.get("source") == "athlete_year")
    is_coach_user = _is_ayc_coach_user(request.user) if is_athlete_year_calendar else _is_coach_user(request.user)
    own_athlete = _athlete_for_user(request.user) if is_athlete_year_calendar and not is_coach_user else None
    requested_plan_id = (request.GET.get("plan") or request.POST.get("plan") or "").strip()
    if requested_plan_id.isdigit() and (_is_flex_source(request) or is_athlete_year_calendar):
        requested_plan = _filter_owned(TrainingPlan.objects.all(), request).filter(id=int(requested_plan_id)).first()
        if not requested_plan:
            candidate_plan = TrainingPlan.objects.filter(id=int(requested_plan_id)).first()
            if candidate_plan and _can_edit_coach_owner(request, candidate_plan.owner_id):
                requested_plan = candidate_plan
            elif candidate_plan and own_athlete and own_athlete.id in candidate_plan.targeted_athlete_ids():
                requested_plan = candidate_plan
        if requested_plan:
            selected_plan = requested_plan

    forbid_owner = None if (
        is_athlete_year_calendar and not is_coach_user
    ) else _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner

    athlete = None
    if _is_flex_source(request) or is_athlete_year_calendar:
        athlete_id = (request.GET.get("athlete") or request.POST.get("athlete") or "").strip()
        if athlete_id.isdigit():
            athlete = _filter_owned(Athlete.objects.all(), request).filter(id=int(athlete_id)).first()

    if own_athlete:
        athlete = own_athlete
    elif not athlete:
        athlete = _get_selected_athlete_from_request(request)
    if not athlete and not is_coach_user:
        username = (request.user.username or "").strip()
        inferred_name = username.replace("_", " ")
        athlete = Athlete.objects.filter(name__iexact=inferred_name).first()

    if not athlete:
        athlete = _get_flex_athlete_from_request(request, selected_plan)

    automatic_watch_match = False
    if request.method == "POST" and request.POST.get("watch_origin","").strip().lower() in {"watch_e", "watch_f"}:
        from django.core import signing
        from core.views.garmin_e import preview_digest
        if not athlete:
            return HttpResponse("Athlete not found.",status=403)
        signed_origin = request.POST.get("watch_origin", "").strip().lower()
        if signed_origin == "watch_f" and slot_index not in (1, 2):
            return HttpResponse("Reload the Diary and choose Use AM or Use PM again.", status=400)
        try:
            fields = {"wu":request.POST.get("wu_text",""),"main":request.POST.get("core_text",""),
                      "cd":request.POST.get("cd_text","")}
            if request.POST.get("sprint_text"):
                fields["sprint"] = request.POST["sprint_text"]
            alternative = request.POST.get("alt_text","")
            strength = request.POST.get("watch_strength_text", "")
            if strength and not alternative and not any(fields.values()):
                fields = {"strength": strength}
            elif strength:
                raise ValueError
            elif alternative and not any(fields.values()):
                fields = {"alt":alternative}
            elif alternative:
                raise ValueError
            loads = json.loads(request.POST.get("watch_loads","[]"))
            expected = [request.user.pk,athlete.pk,date_cls(int(yyyy),int(mm),int(dd)).isoformat(),
                        preview_digest(fields,loads)]
            verified = signing.loads(request.POST.get("watch_validation",""),salt="garmin-f-save" if signed_origin == "watch_f" else "garmin-e-save",max_age=3600)
            if verified != expected:
                raise ValueError
            automatic_watch_match = signed_origin == "watch_f" and any(load.get("f_auto_slot") for load in loads)
            if automatic_watch_match and (
                not athlete.garmin_model_f_auto_match
                or not all(load.get("f_auto_slot") == slot_index for load in loads)
            ):
                return HttpResponse("Automatic matching is unavailable for this daypart.", status=403)
        except (signing.BadSignature,ValueError,TypeError):
            return HttpResponse("Reopen the Garmin preview and review the measured proposal before saving.",status=400)

    if athlete and requested_plan_id.isdigit() and not selected_plan:
        requested_plan = _filter_owned(TrainingPlan.objects.all(), request).filter(id=int(requested_plan_id)).first()
        if requested_plan and (athlete.id in requested_plan.targeted_athlete_ids() or _is_flex_planner_plan(requested_plan)):
            selected_plan = requested_plan

    if not selected_plan and athlete:
        for plan in TrainingPlan.objects.order_by("name"):
            if athlete.id in plan.targeted_athlete_ids():
                selected_plan = plan
                break

    display_plan = selected_plan
    selected_plan = _flex_edit_plan_for_request(request, selected_plan, athlete)
    forbid_owner = None if (
        is_athlete_year_calendar and not is_coach_user
    ) else _forbid_if_not_plan_owner(request, selected_plan)
    if forbid_owner:
        return forbid_owner

    forbid = None if _is_flex_planner_plan(selected_plan) else _forbid_if_athlete_not_in_plan(selected_plan, athlete)
    if forbid:
        return forbid

    d = date_cls(int(yyyy), int(mm), int(dd))
    slot_index = int(slot_index)

    coach_can_edit_training = bool(
        is_coach_user
        and athlete
        and _can_edit_coach_owner(request, getattr(athlete, "owner_id", None))
    )
    athlete_year_can_edit_training = (
        coach_can_edit_training
        if is_athlete_year_calendar and is_coach_user
        else (
            d <= date_cls.today() or bool(getattr(athlete, "extended_edit_rights", False))
            if is_athlete_year_calendar
            else True
        )
    )

    # Athletes may only change today's or earlier training in the AYC. Keep
    # this server-side guard even when a client calls the endpoint directly.
    if is_athlete_year_calendar and not athlete_year_can_edit_training and request.method == "POST":
        return HttpResponse("Future training can only be edited by a coach.", status=403)

    preserve_watch_fields = (request.POST.get('watch_origin') or '').strip().lower() in {'watch_a','watch_b','watch_c','watch_d','watch_e','watch_f'}
    strength_only = (request.POST.get('watch_origin') or '').strip().lower() in {'watch_e', 'watch_f'} and bool(request.POST.get("watch_strength_text"))
    alternative_only = preserve_watch_fields and request.POST.get('watch_fields') == 'alternative'
    alternative_replace = preserve_watch_fields and request.POST.get('watch_fields') == 'alternative_replace'
    running_add = preserve_watch_fields and request.POST.get('watch_fields') == 'running_add'
    if (alternative_only or alternative_replace) and not (request.POST.get('alt_text') or '').strip():
        return HttpResponse('Alternative training required.', status=400)
    sprint_only_add = bool(
        running_add and request.POST.get("watch_origin", "").strip().lower() == "watch_f"
        and (request.POST.get("sprint_text") or "").strip()
        and not (request.POST.get("core_text") or "").strip()
    )
    if running_add and not (request.POST.get('core_text') or '').strip() and not sprint_only_add:
        return HttpResponse('Main or Sprint training required.', status=400)
    # Add AM/PM appends a new Alternative segment. Use AM/PM keeps the
    # replacement semantics for the complete running/Alternative part.
    watch_sprint = request.POST.get('watch_origin') in {'watch_e', 'watch_f'} and bool(request.POST.get('sprint_text', '').strip())
    watch_replaced_types = set() if alternative_only or strength_only else {'WU', 'CORE', 'CD'}
    if watch_sprint:
        watch_replaced_types.add('SPR')
    if sprint_only_add:
        watch_replaced_types.discard('CORE')
    if not running_add and not alternative_only and not strength_only:
        watch_replaced_types.add('ALT')
    # Trainingsbuilder toggles (uit session)
    tb_show_wu = _tb_flag(request, "tb_show_wu", True)
    tb_show_mob = _tb_flag(request, "tb_show_mob", True)
    tb_show_sprint = _tb_flag(request, "tb_show_sprint", True)
    tb_show_core2 = _tb_flag(request, "tb_show_core2", True)
    tb_show_cd = _tb_flag(request, "tb_show_cd", True)
    if request.POST.get("watch_origin", "").strip().lower() == "watch_f":
        tb_show_wu = tb_show_cd = True

    eff = _get_effective_slot(selected_plan, athlete, d, slot_index, prefetch_segments=True)
    visible_slot = eff["visible_slot"]
    has_fix = eff["has_fix"]
    # An empty personal override has no visible segments, but must still
    # expose the action that removes the override and restores the plan.
    has_athlete_override = bool(eff.get("override_slot"))
    if request.method == "GET" and _is_flex_source(request) and _is_flex_planner_plan(selected_plan) and not visible_slot:
        base_planning_slot = _base_planning_slot_for_slot_reset(athlete, d, slot_index) if athlete else None
        if base_planning_slot:
            # The Flex cell already resolves the current Base Planning mode.
            # Prefer that same source over a plan id carried by the cell URL;
            # an athlete may have a trainer-plan assignment even when this
            # specific daypart is an individual Base Planning workout or rest.
            visible_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
            has_fix = False
        elif display_plan and display_plan.id != selected_plan.id:
            source_eff = _get_effective_slot(display_plan, athlete, d, slot_index, prefetch_segments=True)
            visible_slot = source_eff["visible_slot"]
            has_fix = source_eff["has_fix"]
        if not visible_slot and not base_planning_slot:
            visible_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
            has_fix = False
    elif (
        is_athlete_year_calendar
        and _is_flex_planner_plan(selected_plan)
        and not has_athlete_override
    ):
        # AYC cells can represent an individual Base Planning workout while
        # carrying the Flex plan ID for edits. Do not let a shared Flex slot
        # replace that displayed workout in the modal. Keep a personal Flex
        # override authoritative; otherwise use the cell's exact prefill, then
        # resolve Base Planning for direct-loaded modal URLs without prefill.
        prefill_slot = _virtual_slot_from_modal_prefill(request) if request.method == "GET" else None
        if prefill_slot:
            visible_slot = prefill_slot
            fallback_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
            visible_slot.segment_order = getattr(fallback_slot, "segment_order", [])
            has_fix = False
        else:
            visible_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
            has_fix = False
    elif is_athlete_year_calendar and (not visible_slot or not visible_slot.segments.exists()):
        prefill_slot = _virtual_slot_from_modal_prefill(request)
        if prefill_slot:
            visible_slot = prefill_slot

    # Without the explicit extension, an athlete can only adjust a training
    # that is already present. Empty AM/PM slots remain coach-only.
    if (
        is_athlete_year_calendar
        and not is_coach_user
        and not getattr(athlete, "extended_edit_rights", False)
        and (not visible_slot or not visible_slot.segments.exists())
    ):
        return HttpResponse("Only existing training can be edited.", status=403)

    from core.segment_order import normalize_segment_order, apply_segment_order
    athlete_can_reorder = bool(
        is_athlete_year_calendar and not is_coach_user and athlete_year_can_edit_training
        and athlete and athlete.diary_segment_reordering_enabled
    )
    existing_segment_order = getattr(visible_slot, "segment_order", None)
    submitted_segment_order = None
    if not preserve_watch_fields and (is_coach_user or athlete_can_reorder):
        submitted_segment_order = request.POST.get("segment_order")
    try:
        form_segment_order = normalize_segment_order(submitted_segment_order or existing_segment_order)
    except ValueError as error:
        return HttpResponse(str(error), status=400)
    segment_order_value = ','.join(form_segment_order)
    adjust_main_pace = is_coach_user and not is_athlete_year_calendar and (
        _is_flex_source(request) or _is_trainer_planning_plan(selected_plan)
    )
    pace_adjustments = getattr(visible_slot, "main_pace_adjustments", {})
    pace_ranges = _main_pace_ranges(
        [athlete] if athlete else _main_pace_athletes(selected_plan, d, slot_index)
    ) if adjust_main_pace and (request.method == "GET" or "main_pace_adjustments" in request.POST) else {}
    if adjust_main_pace and "main_pace_adjustments" in request.POST:
        try:
            values = json.loads(request.POST["main_pace_adjustments"])
            if not isinstance(values, dict) or any(
                zone not in "0123456" or len(zone) != 1 or type(value) is not int or abs(value) > 900
                or (zone in pace_ranges and pace_ranges[zone][0] + value <= 0)
                for zone, value in values.items()
            ):
                raise ValueError
            pace_adjustments = {zone: value for zone, value in values.items() if value}
        except ValueError:
            return HttpResponse("Invalid Main pace adjustment.", status=400)
    main_pace_context = {
        "main_pace_ranges": pace_ranges,
        "adjust_main_pace": adjust_main_pace,
        "main_pace_adjustments_json": json.dumps(pace_adjustments),
    }

    visible_mob = visible_slot.segments.filter(type="MOB").first() if visible_slot else None
    mob_photos = getattr(visible_mob, "photo_items", [])
    visible_strength = visible_slot.segments.filter(type="CORE2").first() if visible_slot else None
    strength_photos = getattr(visible_strength, "photo_items", [])
    if request.method == "GET":
        wu_seg = visible_slot.segments.filter(type="WU").order_by("order", "id").first() if visible_slot else None
        mob_seg = visible_slot.segments.filter(type="MOB").order_by("order", "id").first() if visible_slot else None
        sprint_segs = visible_slot.segments.filter(type="SPR").order_by("order", "id") if visible_slot else []
        core_segs = list(visible_slot.segments.filter(type="CORE").order_by("order", "id")) if visible_slot else []
        core_text = " // ".join(seg.text for seg in core_segs if seg.text)
        if getattr(visible_slot, "source", "") in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
            core_text = normalize_watch_main_text(core_text)
        core2_seg = visible_slot.segments.filter(type="CORE2").order_by("order", "id").first() if visible_slot else None
        alt_segs = list(visible_slot.segments.filter(type="ALT").order_by("order", "id")) if visible_slot else []
        cd_seg = visible_slot.segments.filter(type="CD").order_by("order", "id").first() if visible_slot else None

        return render(
            request,
            "core/partials/slot_modal.html",
            {
                "day": d,
                "segment_order_value": segment_order_value,
                **main_pace_context,
                "slot_index": slot_index,

                "tb_show_wu": tb_show_wu,
                "tb_show_mob": tb_show_mob,
                "tb_show_sprint": tb_show_sprint,
                "tb_show_core2": tb_show_core2,
                "tb_show_cd": tb_show_cd,

                "wu_text": (wu_seg.text if (wu_seg and tb_show_wu) else ""),
                "mob_text": (mob_seg.text if (mob_seg and tb_show_mob) else ""),
                "mob_photos": mob_photos, "strength_photos": strength_photos,
                "standard_strength_programs": _standard_strength_programs_for_user(request),
                "selected_standard_strength_id": str(getattr(mob_seg, "standard_strength_program_id", "") or ""),
                "sprint_text": (" // ".join(seg.text for seg in sprint_segs if seg.text) if tb_show_sprint else ""),
                "core_text": core_text,
                "core2_text": (core2_seg.text if (core2_seg and tb_show_core2) else ""),
                "alt_text": (" // ".join(seg.text for seg in alt_segs if seg.text) if alt_segs else ""),
                "cd_text": (cd_seg.text if (cd_seg and tb_show_cd) else ""),

                "wu_feedback": "", "wu_ok": None,
                "sprint_feedback": "", "sprint_ok": None,
                "core_feedback": "", "core_ok": None,
                "core2_feedback": "", "core2_ok": None,
                "alt_feedback": "", "alt_ok": None,
                "cd_feedback": "", "cd_ok": None,

                "selected_plan": selected_plan,
                "selected_athlete": athlete,
                "is_override": bool(has_fix),
                "is_watch_slot": bool(
                    visible_slot
                    and str(getattr(visible_slot, "source", "") or "")
                    in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}
                ),
                "has_athlete_override": has_athlete_override,
                "is_flex_source": _is_flex_source(request),
                "reset_plan_id": (
                    requested_plan_id
                    if _is_flex_source(request) and requested_plan_id.isdigit()
                    else (selected_plan.id if selected_plan else "")
                ),
                "is_athlete_year_calendar": is_athlete_year_calendar,
                "athlete_year_can_edit_training": athlete_year_can_edit_training,
                "ayc_can_reorder_segments": is_athlete_year_calendar and (
                    athlete_can_reorder or (is_coach_user and athlete_year_can_edit_training)
                ),
                "saved_templates": _saved_templates_for_user(request),
                "selected_template_id": "",
                "template_name": "",
            },
        )

    action = (request.POST.get("action") or "").strip().lower()

    if action in {"restore_watch_plan", "select_watch_version"}:
        if not athlete:
            return HttpResponse("Athlete required", status=400)
        version = "plan" if action == "restore_watch_plan" else request.POST.get("version")
        if version not in {"plan", "watch"}:
            return HttpResponse("Invalid version", status=400)
        restore_slot = TrainingSlot.objects.select_for_update().filter(
            plan=selected_plan, athlete=athlete, date=d, slot_index=slot_index).first()
        if not restore_slot or not isinstance(restore_slot.watch_plan_snapshot, dict):
            return HttpResponse("No saved original plan", status=409)
        is_watch = restore_slot.source in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}
        if (version == "watch") == is_watch:
            return HttpResponse(status=204)
        if is_watch:
            restore_slot.watch_training_snapshot = _watch_version_payload(restore_slot)
            snapshot = restore_slot.watch_plan_snapshot
        else:
            snapshot = restore_slot.watch_training_snapshot
            if not isinstance(snapshot, dict):
                return HttpResponse("No saved Watch training", status=409)
            restore_slot.watch_plan_snapshot = {"segments": _week_segment_payload(restore_slot), "segment_order":restore_slot.segment_order}
        restore_slot.segments.all().delete()
        for item in snapshot.get("segments", []):
            restore_slot.segments.create(**item)
        restore_slot.segment_order = snapshot.get("segment_order", [])
        restore_slot.source = snapshot.get("source", "planned")
        restore_slot.watch_loads = snapshot.get("watch_loads", [])
        restore_slot.watch_main_reps = snapshot.get("watch_main_reps", [])
        restore_slot.save(update_fields=["segment_order", "source", "watch_loads", "watch_main_reps", "watch_plan_snapshot", "watch_training_snapshot", "updated_at"])
        _bump_stats_version()
        return HttpResponse(status=204)

    # Fallback for direct-loaded slot modals where HTMX is not present.
    # Resolve the owner's Flex plan before removing the personal override.
    if action == "reset_to_plan" and athlete:
        reset_plan = selected_plan
        if _is_flex_source(request):
            reset_plan = _flex_edit_plan_for_request(request, selected_plan, athlete)
        TrainingSlot.objects.filter(
            plan=reset_plan,
            athlete=athlete,
            date=d,
            slot_index=slot_index,
        ).delete()
        _bump_stats_version()
        if _is_flex_source(request):
            resp = HttpResponse("Reset to plan")
            resp["HX-Refresh"] = "true"
            return resp

    # Delete action
    if action == "delete" and athlete:
        keep_empty_override = _is_flex_source(request) or is_athlete_year_calendar
        if visible_slot and getattr(visible_slot, "athlete_id", None):
            visible_slot.delete()
        elif visible_slot:
            empty_override, _ = TrainingSlot.objects.get_or_create(
                date=d,
                slot_index=slot_index,
                plan=selected_plan,
                athlete=athlete,
            )
            empty_override.segments.all().delete()
        elif _is_flex_source(request) or is_athlete_year_calendar:
            empty_override, _ = TrainingSlot.objects.get_or_create(
                date=d,
                slot_index=slot_index,
                plan=selected_plan,
                athlete=athlete,
            )
            empty_override.segments.all().delete()
        else:
            TrainingSlot.objects.filter(
                date=d,
                slot_index=slot_index,
                plan=selected_plan,
                athlete=athlete,
            ).delete()

        if keep_empty_override:
            empty_override, _ = TrainingSlot.objects.get_or_create(
                date=d,
                slot_index=slot_index,
                plan=selected_plan,
                athlete=athlete,
            )
            empty_override.segments.all().delete()

        _bump_stats_version()

        if _is_flex_source(request):
            resp = HttpResponse("")
            resp["HX-Refresh"] = "true"
            return resp

        cell_html = render_to_string(
            "core/partials/calendar_cell.html",
            {"day": d,
                "segment_order_value": segment_order_value, "slot": None, "slot_index": slot_index, "oob": True, "selected_plan": selected_plan, "selected_athlete": athlete, "is_override": True},
            request=request,
        )
        resp = HttpResponse(cell_html)
        resp["HX-Trigger"] = "closeModal"
        return resp

    if action == "delete" and not athlete:
        if visible_slot:
            visible_slot.delete()
        _bump_stats_version()
        cell_template = "core/partials/trainer_planning_cell.html" if _is_trainer_planning_plan(selected_plan) else "core/partials/calendar_cell.html"
        cell_context = {"day": d,
                "segment_order_value": segment_order_value, "slot": None, "slot_index": slot_index, "oob": True, "selected_plan": selected_plan}
        if not _is_trainer_planning_plan(selected_plan):
            cell_context.update({"selected_athlete": None, "is_override": False})
        cell_html = render_to_string(cell_template, cell_context, request=request)
        resp = HttpResponse(cell_html)
        resp["HX-Trigger"] = "closeModal"
        return resp

    kept_photo_ids = list(getattr(visible_mob, "photo_ids", []) or [])
    removed = set(request.POST.getlist("remove_mob_photo"))
    kept_photo_ids = [key for key in kept_photo_ids if key not in removed]
    strength_photo_ids = [key for key in getattr(visible_strength, "photo_ids", []) or []
                          if key not in request.POST.getlist("remove_strength_photo")]
    prepared_photos, prepared_strength_photos = [], []
    if action not in {"save_template", "load_template"} and not preserve_watch_fields:
        uploads = request.FILES.getlist("mob_photos") if tb_show_mob else []
        strength_uploads = request.FILES.getlist("strength_photos") if tb_show_core2 else []
        try:
            if len(kept_photo_ids) + len(strength_photo_ids) + len(uploads) + len(strength_uploads) > 5:
                raise ValueError("You can attach up to 5 photos per training.")
            prepared_photos = [prepare_photo(upload) for upload in uploads]
            prepared_strength_photos = [prepare_photo(upload) for upload in strength_uploads]
        except ValueError as error:
            target = "#strengthPhotoError" if strength_uploads else "#mobPhotoError"
            return HttpResponse(escape(str(error)), headers={"HX-Retarget":target, "HX-Reswap":"innerHTML"})

    # POST: maak slot (base/override)
    original_watch_plan = None
    protected_watch_segments = []
    append_running = False
    watch_preserve_source = visible_slot
    if (request.POST.get("watch_origin") or "").strip().lower() in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        original_slot = visible_slot
        if not has_athlete_override and athlete and _is_flex_planner_plan(selected_plan):
            base_slot = _base_planning_slot_for_slot_reset(athlete, d, slot_index)
            if base_slot:
                original_slot = _fallback_slot_after_flex_reset(athlete, d, slot_index)
            elif not original_slot:
                original_slot = _get_effective_slot(display_plan, athlete, d, slot_index, prefetch_segments=True)["visible_slot"] if display_plan else None
        watch_preserve_source = original_slot
        if automatic_watch_match:
            from core.views.calendar import _slot_modal_prefill_texts, _slot_has_race
            planned = _slot_modal_prefill_texts(original_slot)
            if (not original_slot or getattr(original_slot, "source", "planned") != "planned"
                    or getattr(original_slot, "watch_training_snapshot", None)
                    or _slot_has_race(original_slot) or planned["alt_text"] or planned["sprint_text"]
                    or planned["core_text"] != request.POST.get("core_text", "")):
                return HttpResponse("The planned training has changed.", status=409)
        append_running = bool(running_add and getattr(original_slot, "watch_loads", None)
                              and any(segment.type == "CORE" for segment in original_slot.segments.all()))
        if append_running:
            watch_replaced_types.intersection_update({'SPR'})
        form_segment_order = normalize_segment_order(getattr(original_slot,'segment_order',None))
        if original_slot:
            protected_watch_segments = [
                {field.attname:getattr(segment,field.attname) for field in TrainingSegment._meta.concrete_fields
                 if field.attname not in {'id','slot_id'} and hasattr(segment,field.attname)}
                for segment in original_slot.segments.all()
                if segment.type not in watch_replaced_types
            ]
        if not alternative_only and str(getattr(original_slot, "source", "planned")) not in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
            original_watch_plan = {"segments": _week_segment_payload(original_slot), "segment_order":getattr(original_slot, "segment_order", [])}
    if athlete:
        slot, _ = TrainingSlot.objects.get_or_create(date=d, slot_index=slot_index, plan=selected_plan, athlete=athlete)
        if automatic_watch_match:
            slot = TrainingSlot.objects.select_for_update().get(pk=slot.pk)
            if slot.source != "planned" or slot.watch_training_snapshot:
                return HttpResponse("A recording is already linked to this daypart.", status=409)
        is_override = True
    else:
        slot, _ = TrainingSlot.objects.get_or_create(date=d, slot_index=slot_index, plan=selected_plan, athlete=None)
        is_override = False

    if preserve_watch_fields and watch_preserve_source and getattr(watch_preserve_source,'pk',None) != slot.pk:
        # The visible training can be inherited from a shared/base plan. Copy
        # its non-watch fields into the personal override without reparsing.
        slot.segments.exclude(type__in=watch_replaced_types).delete()
        for payload in protected_watch_segments:
            slot.segments.create(**payload)
        if alternative_only or append_running or strength_only:
            # Preserve measured running data and version history when inheriting
            # a complete workout into a personal override.
            for field in ('source', 'watch_loads', 'watch_main_reps', 'watch_plan_snapshot', 'watch_training_snapshot', 'running_zero_zone'):
                if hasattr(watch_preserve_source, field):
                    setattr(slot, field, getattr(watch_preserve_source, field))
            slot.save()

    # existing segments
    wu_seg = slot.segments.filter(type="WU").order_by("order", "id").first()
    mob_seg = slot.segments.filter(type="MOB").order_by("order", "id").first()
    sprint_segs = list(slot.segments.filter(type="SPR").order_by("order", "id"))
    core_seg = slot.segments.filter(type="CORE").order_by("order", "id").first()
    core2_seg = slot.segments.filter(type="CORE2").order_by("order", "id").first()
    if strength_only:
        from core.strength import clear_strength_metrics
        strength_text = request.POST["watch_strength_text"]
        segment = core2_seg or TrainingSegment(slot=slot, type="CORE2", order=2)
        if request.POST.get("watch_fields") == "strength_add" and segment.text:
            strength_text = "\n".join(dict.fromkeys([*segment.text.splitlines(), strength_text]))
        segment.text = strength_text
        clear_strength_metrics(segment)
        segment.parsed_at = timezone.now()
        segment.save()
        apply_segment_order(slot, form_segment_order)
        if slot.source == "planned":
            slot.source = request.POST["watch_origin"].strip().lower()
            if slot.watch_plan_snapshot is None:
                slot.watch_plan_snapshot = original_watch_plan
        slot.watch_training_snapshot = _watch_version_payload(slot)
        slot.save(update_fields=["source", "watch_plan_snapshot", "watch_training_snapshot", "updated_at"])
        _bump_stats_version()
        return HttpResponse(status=204)
    alt_segs = list(slot.segments.filter(type="ALT").order_by("order", "id"))
    cd_seg = slot.segments.filter(type="CD").order_by("order", "id").first()

    watch_origin = (request.POST.get("watch_origin") or "").strip().lower()

    # input texts (respect toggles)
    wu_text = (request.POST.get("wu_text") or "").strip() if tb_show_wu else ""
    mob_text = (request.POST.get("mob_text") or "").strip() if tb_show_mob else ""
    selected_standard_strength = _standard_strength_for_user(request, request.POST.get("standard_strength_id")) if tb_show_mob else None
    selected_standard_strength_id = str(selected_standard_strength.id) if selected_standard_strength else ""
    sprint_text = (request.POST.get("sprint_text") or "").strip() if tb_show_sprint or watch_sprint else ""
    core_text = (request.POST.get("core_text") or "").strip()
    core2_text = (request.POST.get("core2_text") or "").strip() if tb_show_core2 else ""
    alt_text = (request.POST.get("alt_text") or "").strip()
    if running_add:
        alt_text = ""
    cd_text = (request.POST.get("cd_text") or "").strip() if tb_show_cd else ""
    if append_running:
        wu_text = cd_text = ""
    if preserve_watch_fields:
        mob_text = core2_text = ''
        if not watch_sprint:
            sprint_text = ''
        selected_standard_strength = None
        if watch_origin != "watch_f":
            core_text = normalize_watch_main_text(core_text)
    if alternative_only or alternative_replace:
        wu_text = core_text = cd_text = ''
    if core_text and not preserve_watch_fields:
        wu_text, cd_text = apply_auto_wucd_texts(athlete, selected_plan, core_text, wu_text, cd_text)

    if action == "save_template":
        template_name = (request.POST.get("template_name") or "").strip()

        if not template_name:
            return render(
                request,
                "core/partials/slot_modal.html",
                {
                    "day": d,
                    **main_pace_context,
                    "segment_order_value": segment_order_value,
                    "slot_index": slot_index,

                    "tb_show_wu": tb_show_wu,
                    "tb_show_mob": tb_show_mob,
                    "tb_show_sprint": tb_show_sprint,
                    "tb_show_core2": tb_show_core2,
                    "tb_show_cd": tb_show_cd,

                    "wu_text": wu_text,
                    "mob_text": mob_text, "mob_photos": mob_photos, "strength_photos": strength_photos,
                    "standard_strength_programs": _standard_strength_programs_for_user(request),
                    "selected_standard_strength_id": selected_standard_strength_id,
                    "sprint_text": sprint_text,
                    "core_text": core_text,
                    "core2_text": core2_text,
                    "alt_text": alt_text,
                    "cd_text": cd_text,

                    "template_error": "Name is required.",
                    "saved_templates": _saved_templates_for_user(request),
                    "selected_template_id": "",
                    "template_name": template_name,

                    "wu_feedback": "", "wu_ok": None,
                    "sprint_feedback": "", "sprint_ok": None,
                    "core_feedback": "", "core_ok": None,
                    "core2_feedback": "", "core2_ok": None,
                    "alt_feedback": "", "alt_ok": None,
                    "cd_feedback": "", "cd_ok": None,

                    "selected_plan": selected_plan,
                    "selected_athlete": athlete,
                    "is_override": is_override,
                },
            )

        SavedTrainingTemplate.objects.create(
            owner=_active_coach_user(request) if (request.user.is_staff or request.user.is_superuser) else request.user,
            name=template_name,
            text=_serialize_slot_template_text(
                wu_text=wu_text,
                mob_text=mob_text,
                sprint_text=sprint_text,
                core_text=core_text,
                core2_text=core2_text,
                alt_text=alt_text,
                cd_text=cd_text,
                segment_order=form_segment_order,
            ),
        )

        return render(
            request,
            "core/partials/slot_modal.html",
            {
                "day": d,
                "segment_order_value": segment_order_value,
                **main_pace_context,
                "slot_index": slot_index,

                "tb_show_wu": tb_show_wu,
                "tb_show_mob": tb_show_mob,
                "tb_show_sprint": tb_show_sprint,
                "tb_show_core2": tb_show_core2,
                "tb_show_cd": tb_show_cd,

                "wu_text": wu_text,
                "mob_text": mob_text, "mob_photos": mob_photos, "strength_photos": strength_photos,
                "standard_strength_programs": _standard_strength_programs_for_user(request),
                "selected_standard_strength_id": selected_standard_strength_id,
                "sprint_text": sprint_text,
                "core_text": core_text,
                "core2_text": core2_text,
                "alt_text": alt_text,
                "cd_text": cd_text,

                "template_saved_notice": "Saved training stored.",
                "saved_templates": _saved_templates_for_user(request),
                "selected_template_id": "",
                "template_name": "",

                "wu_feedback": "", "wu_ok": None,
                "sprint_feedback": "", "sprint_ok": None,
                "core_feedback": "", "core_ok": None,
                "core2_feedback": "", "core2_ok": None,
                "alt_feedback": "", "alt_ok": None,
                "cd_feedback": "", "cd_ok": None,

                "selected_plan": selected_plan,
                "selected_athlete": athlete,
                "is_override": is_override,
                "saved_templates": _saved_templates_for_user(request),
                "selected_template_id": "",
                "template_name": "",
            },
        )

    
    if action == "load_template":
        template_id = request.POST.get("template_id")
        if not template_id:
            return HttpResponse("No template", status=400)

        tpl = SavedTrainingTemplate.objects.filter(
            Q(owner=_active_coach_user(request))
        ).filter(id=template_id).first()

        if not tpl:
            return HttpResponse("Not allowed", status=403)

        data = _deserialize_slot_template_text(tpl.text)
        segment_order_value = ",".join(normalize_segment_order(data.get("ORDER")))
        # A standard supplies training text. Pace offsets belong to this slot.

        return render(
            request,
            "core/partials/slot_modal.html",
            {
                "day": d,
                "segment_order_value": segment_order_value,
                **main_pace_context,
                "slot_index": slot_index,

                "tb_show_wu": tb_show_wu,
                "tb_show_mob": tb_show_mob,
                "tb_show_sprint": tb_show_sprint,
                "tb_show_core2": tb_show_core2,
                "tb_show_cd": tb_show_cd,

                "wu_text": data.get("WU",""),
                "mob_text": data.get("MOB",""),
                "standard_strength_programs": _standard_strength_programs_for_user(request),
                "selected_standard_strength_id": "",
                "sprint_text": data.get("SPR",""),
                "core_text": data.get("CORE",""),
                "core2_text": data.get("CORE2",""),
                "alt_text": data.get("ALT",""),
                "cd_text": data.get("CD",""),

                "selected_plan": selected_plan,
                "selected_athlete": athlete,
                "is_override": is_override,
            },
        )

    # Require training content beyond the warm-up and cooldown.
    has_mob_content = bool(mob_text or selected_standard_strength or kept_photo_ids or prepared_photos)

    has_strength_content = bool(core2_text or strength_photo_ids or prepared_strength_photos)
    if not (core_text or sprint_text or has_strength_content or has_mob_content or alt_text):
        return render(
            request,
            "core/partials/slot_modal.html",
            {
                "day": d,
                "segment_order_value": segment_order_value,
                **main_pace_context,
                "slot_index": slot_index,

                "tb_show_wu": tb_show_wu,
                "tb_show_mob": tb_show_mob,
                "tb_show_sprint": tb_show_sprint,
                "tb_show_core2": tb_show_core2,
                "tb_show_cd": tb_show_cd,

                "wu_text": wu_text,
                "mob_text": mob_text, "mob_photos": mob_photos, "strength_photos": strength_photos,
                "standard_strength_programs": _standard_strength_programs_for_user(request),
                "selected_standard_strength_id": selected_standard_strength_id,
                "sprint_text": sprint_text,
                "core_text": core_text,
                "core2_text": core2_text,
                "alt_text": alt_text,
                "cd_text": cd_text,

                "core_error": "Fill in Main, Sprint, Strength, Mob/Tech, or Alternative.",
                "saved_templates": _saved_templates_for_user(request),
                "selected_template_id": (request.POST.get("template_id") or "").strip(),
                "template_name": (request.POST.get("template_name") or "").strip(),

                "wu_feedback": "", "wu_ok": None,
                "sprint_feedback": "", "sprint_ok": None,
                "core_feedback": "", "core_ok": None,
                "core2_feedback": "", "core2_ok": None,
                "alt_feedback": "", "alt_ok": None,
                "cd_feedback": "", "cd_ok": None,

                "selected_plan": selected_plan,
                "selected_athlete": athlete,
                "is_override": is_override,
            },
        )

    # Parse running fields only; Strength remains unrestricted text.
    wu_parse = parse_segment_text(wu_text, zone_required=False) if wu_text else None
    sprint_parts = [sprint_text] if watch_sprint else split_main_segments(sprint_text, split_hyphens=False)
    sprint_parses = [parse_segment_text(_ensure_zone_in_text(part, "6")) for part in sprint_parts]
    sprint_parse = next((parsed for parsed in sprint_parses if not parsed.ok), None)
    if core_text:
        core_parse = None
        for core_part in split_main_segments(core_text):
            for expanded_core_part in _expand_repeated_core_set_parts(core_part):
                core_parse = _parse_core_segment_text(expanded_core_part)
                if core_parse is not None and not core_parse.ok:
                    break
            if core_parse is not None and not core_parse.ok:
                break
    else:
        core_parse = None
    core2_parse = None  # Strength is free text; no zone or running parser.
    alt_parts = split_alternative_segments(alt_text)
    # Activity names such as "Strength training" must not invoke the running
    # parser's special Strength shortcut and discard Alternative minutes/zone.
    from core.alternative import parse_alternative_text
    alt_parses = [parse_alternative_text(
        re.sub(r"^.*?(?=\d+' Z[1-5]$)", '', part) if alternative_only or alternative_replace else part
        ) for part in alt_parts]
    alt_parse = next((parsed for parsed in alt_parses if not parsed.ok), alt_parses[-1] if alt_parses else None)
    cd_parse = parse_segment_text(cd_text, zone_required=False) if cd_text else None

    parse_block = False
    if core_parse is not None and not core_parse.ok:
        parse_block = True
    if wu_parse is not None and not wu_parse.ok:
        parse_block = True
    if sprint_parse is not None and not sprint_parse.ok:
        parse_block = True
    if core2_parse is not None and not core2_parse.ok:
        parse_block = True
    if alt_parse is not None and not alt_parse.ok:
        parse_block = True
    if cd_parse is not None and not cd_parse.ok:
        parse_block = True

    if parse_block:
        if preserve_watch_fields:
            messages = [
                parsed.message for parsed in (wu_parse, core_parse, alt_parse, cd_parse)
                if parsed is not None and not parsed.ok and parsed.message
            ]
            return HttpResponse(
                messages[0] if messages else "The checked Watch proposal could not be saved.",
                status=400,
            )
        return render(
            request,
            "core/partials/slot_modal.html",
            {
                "day": d,
                "segment_order_value": segment_order_value,
                **main_pace_context,
                "slot_index": slot_index,

                "tb_show_wu": tb_show_wu,
                "tb_show_mob": tb_show_mob,
                "tb_show_sprint": tb_show_sprint,
                "tb_show_core2": tb_show_core2,
                "tb_show_cd": tb_show_cd,

                "wu_text": wu_text,
                "mob_text": mob_text, "mob_photos": mob_photos, "strength_photos": strength_photos,
                "standard_strength_programs": _standard_strength_programs_for_user(request),
                "selected_standard_strength_id": selected_standard_strength_id,
                "sprint_text": sprint_text,
                "core_text": core_text,
                "core2_text": core2_text,
                "alt_text": alt_text,
                "cd_text": cd_text,

                "wu_feedback": (wu_parse.message if wu_parse else ""),
                "wu_ok": (wu_parse.ok if wu_parse else None),
                "sprint_feedback": sprint_parse.message if sprint_parse else " · ".join(parsed.message for parsed in sprint_parses),
                "sprint_ok": not sprint_parse if sprint_parses else None,
                "core_feedback": (core_parse.message if core_parse else ""),
                "core_ok": (core_parse.ok if core_parse else None),
                "core2_feedback": (core2_parse.message if core2_parse else ""),
                "core2_ok": (core2_parse.ok if core2_parse else None),
                "alt_feedback": (alt_parse.message if alt_parse else ""),
                "alt_ok": (alt_parse.ok if alt_parse else None),
                "cd_feedback": (cd_parse.message if cd_parse else ""),
                "cd_ok": (cd_parse.ok if cd_parse else None),

                "selected_plan": selected_plan,
                "selected_athlete": athlete,
                "is_override": is_override,
            },
        )

    now = timezone.now()
    if not alternative_only and not strength_only:
        old_running = (wu_seg.text if wu_seg else "", " // ".join(seg.text for seg in sprint_segs),
                       slot.core_text(), cd_seg.text if cd_seg else "")
        if old_running != (wu_text, sprint_text, core_text, cd_text) and not slot.running_zero_zone:
            slot.running_zero_zone = True
            slot.save(update_fields=["running_zero_zone"])

    if original_watch_plan is not None and slot.watch_plan_snapshot is None:
        slot.watch_plan_snapshot = original_watch_plan
        slot.save(update_fields=["watch_plan_snapshot"])

    watch_loads = []
    if watch_origin in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        try:
            decoded_loads = json.loads(request.POST.get("watch_loads") or "[]")
            if isinstance(decoded_loads, list):
                watch_loads = [item for item in decoded_loads if isinstance(item, dict)]
        except (TypeError, ValueError):
            watch_loads = []
    elif str(getattr(visible_slot, "source", "") or "") in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        # A normal edit of an imported workout does not post watch_origin or
        # watch_loads. Keep the measured laps authoritative; newly added
        # segment types (for example a manual CD) are added from their parsed
        # text by the load calculators instead of replacing the recording.
        watch_origin = visible_slot.source
        existing_loads = getattr(visible_slot, "watch_loads", [])
        watch_loads = list(existing_loads) if isinstance(existing_loads, list) else []
    if not alternative_only:
        new_recording = request.POST.get("watch_origin") in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}
        if new_recording and watch_origin in {"watch_a", "watch_b", "watch_c", "watch_d"}:
            for load in watch_loads:
                if load.get("zone_source") == "user":
                    continue
                if load.get("segment") == "RECOVERY" or (load.get("segment") == "CORE" and load.get("work_rep") is False):
                    load["zone"] = "0"
        if append_running:
            from core.garmin_e_combine import append_watch_loads
            watch_loads = append_watch_loads(
                [load for load in watch_preserve_source.watch_loads
                 if not watch_sprint or (load.get("segment") != "SPR" and load.get("recording_role") != "sprint")],
                [load for load in watch_loads if load.get("segment", "CORE") not in {"WU", "CD"}],
            )
        if new_recording:
            slot.running_zero_zone = True
        slot.source = watch_origin if watch_origin in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"} else "planned"
        slot.watch_loads = watch_loads
        slot.save(update_fields=["source", "watch_loads", "running_zero_zone", "updated_at"])

    # Save WU
    if not alternative_only and wu_text:
        if wu_seg:
            wu_seg.text = wu_text
            wu_seg.order = 0
        else:
            wu_seg = slot.segments.create(type="WU", text=wu_text, order=0)
        _apply_parse_to_segment(wu_seg, wu_parse)
        if not re.search(r"\bz\s*[0-6]\b", wu_text, re.I):
            wu_seg.zone = str(wu_parse.zone) if wu_parse and re.search(r"\bz\s*[0-6]\b", wu_text, re.I) else ("0" if slot.running_zero_zone else "1")
        wu_seg.parsed_at = now
        wu_seg.save()
    else:
        if wu_seg and not alternative_only and not append_running:
            wu_seg.delete()

    if not preserve_watch_fields:
        # Save MOB; binaries are stored once, copies keep private references.
        if has_mob_content:
            if mob_seg:
                mob_seg.order = 1
                _apply_mob_only(mob_seg, mob_text)
                mob_seg.standard_strength_program = selected_standard_strength
                mob_seg.save()
            else:
                mob_seg = slot.segments.create(type="MOB", text=mob_text, order=1)
                _apply_mob_only(mob_seg, mob_text)
                mob_seg.standard_strength_program = selected_standard_strength
                mob_seg.save()
        else:
            if mob_seg:
                mob_seg.delete()

        if mob_seg and has_mob_content:
            for prepared in prepared_photos:
                photo = TrainingPhoto.objects.create(owner=selected_plan.owner, **prepared)
                kept_photo_ids.append(str(photo.pk))
            mob_seg.photo_ids = kept_photo_ids
            mob_seg.save(update_fields=["photo_ids"])

    if not preserve_watch_fields or watch_sprint:
        for index, (part, parsed) in enumerate(zip(sprint_parts, sprint_parses)):
            segment = sprint_segs[index] if index < len(sprint_segs) else TrainingSegment(slot=slot, type="SPR")
            segment.text = part
            segment.order = 2
            _apply_parse_to_segment(segment, parsed)
            segment.zone = "6"
            segment.norm_distance_m = None if segment.duration_s is not None else _compute_norm_distance_m(segment)
            segment.parsed_at = now
            segment.save()
        for segment in sprint_segs[len(sprint_parts):]:
            segment.delete()

    # Save CORE
    next_followup_order = 3
    if not alternative_only and core_text:
        parts = []
        for core_part in split_main_segments(core_text):
            parts.extend([core_part] if watch_origin == "watch_f" else _expand_repeated_core_set_parts(core_part))

        if append_running:
            order = max((seg.order for seg in slot.segments.filter(type="CORE")), default=2) + 1
        else:
            slot.segments.filter(type="CORE").delete()
            order = 3

        for part in parts:
            zone_range_parts = None if watch_origin == "watch_f" else _core_zone_range_parts(part)
            t_range_parts = None if zone_range_parts or watch_origin == "watch_f" else _core_t_range_parts(part)
            range_parts = zone_range_parts or t_range_parts

            if range_parts:
                source_parse = range_parts["source_parse"]

                seg = slot.segments.create(
                    type="CORE",
                    text=range_parts["source_text"],
                    order=order,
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

            seg = slot.segments.create(
                type="CORE",
                text=part,
                order=order,
            )

            part_parse = _parse_core_segment_text(part)
            if not part_parse or not part_parse.ok:
                order += 1
                continue

            _apply_parse_to_segment(seg, part_parse)
            seg.parsed_at = now
            seg.save()
            order += 1
        next_followup_order = order
    elif not alternative_only and not sprint_only_add:
        slot.segments.filter(type="CORE").delete()

    # Save ALT as separate blocks so // keeps Z1-Z3 minutes independent.
    if not running_add and not alternative_only:
        slot.segments.filter(type="ALT").delete()
    for index, (alt_part, parsed) in enumerate(zip(alt_parts, alt_parses)):
        alt_seg = slot.segments.create(
            type="ALT",
            text=alt_part,
            order=next_followup_order + 2 + index,
        )
        alt_seg.reps = 1
        alt_seg.distance_m = None
        alt_seg.norm_distance_m = None
        alt_seg.special = ""
        alt_seg.zone = str(parsed.zone) if parsed.zone is not None else ""
        alt_seg.duration_s = int(parsed.duration_s) if parsed.duration_s else None
        if watch_origin in {"watch_e", "watch_f"}:
            measured = next((load.get("alt_laps") for load in watch_loads
                if load.get("segment")=="ALT" and load.get("alt_text")==alt_part),None)
            if measured:
                alt_seg.watch_alternative_data = {"text":alt_part,"laps":measured}
                alt_seg.duration_s = round(sum(float(lap["seconds"]) for lap in measured))
        alt_seg.parse_ok = bool(parsed.ok)
        alt_seg.parse_message = parsed.message or ""
        alt_seg.parsed_at = now
        alt_seg.save()



    if not preserve_watch_fields:
        # Save Strength, including photo-only sessions.
        if has_strength_content:
            if core2_seg:
                core2_seg.text = core2_text
                core2_seg.order = next_followup_order
            else:
                core2_seg = slot.segments.create(type="CORE2", text=core2_text, order=next_followup_order)
            from core.strength import clear_strength_metrics
            clear_strength_metrics(core2_seg)
            for prepared in prepared_strength_photos:
                photo = TrainingPhoto.objects.create(owner=selected_plan.owner, **prepared)
                strength_photo_ids.append(str(photo.pk))
            core2_seg.photo_ids = strength_photo_ids
            core2_seg.parsed_at = now
            core2_seg.save()
        else:
            if core2_seg:
                core2_seg.delete()

    # Save CD
    if not alternative_only and cd_text:
        if cd_seg:
            cd_seg.text = cd_text
            cd_seg.order = next_followup_order + 1
        else:
            cd_seg = slot.segments.create(type="CD", text=cd_text, order=next_followup_order + 1)
        _apply_parse_to_segment(cd_seg, cd_parse)
        if not re.search(r"\bz\s*[0-6]\b", cd_text, re.I):
            cd_seg.zone = str(cd_parse.zone) if cd_parse and re.search(r"\bz\s*[0-6]\b", cd_text, re.I) else ("0" if slot.running_zero_zone else "1")
        cd_seg.parsed_at = now
        cd_seg.save()
    else:
        if cd_seg and not alternative_only and not append_running:
            cd_seg.delete()

    # Race Calendar entries are virtual and would otherwise replace the
    # complete saved AYC slot on the next page load. Mark the measured Main as
    # the linked race so its WU/CD and watch data remain the visible override.
    if is_athlete_year_calendar and slot_index == 2:
        race_slot = _virtual_race_slot_for_slot_reset(athlete, d) if athlete else None
        race_marker = race_slot.segments.filter(type="CORE").first() if race_slot else None
        saved_race_main = slot.segments.filter(type="CORE").order_by("order", "id").first()
        if race_marker and saved_race_main:
            saved_race_main.special = race_marker.special
            saved_race_main.save(update_fields=["special"])

    if not preserve_watch_fields and (adjust_main_pace or pace_adjustments or slot.main_pace_adjustments):
        from .calendar import _segment_zone_labels
        zones = {zone for segment in slot.segments.filter(type="CORE") for zone in _segment_zone_labels(segment)}
        slot.main_pace_adjustments = {zone: value for zone, value in pace_adjustments.items() if zone in zones}
        slot.save(update_fields=["main_pace_adjustments"])
    apply_segment_order(slot, form_segment_order)
    if not alternative_only:
        save_processed_main_reps(slot)
        sync_athlete_auto_wucd_overrides(slot, selected_plan, core_text)
    if slot.source in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        slot.watch_training_snapshot = _watch_version_payload(slot)
        slot.save(update_fields=["watch_training_snapshot"])
    _bump_stats_version()

    if automatic_watch_match:
        return HttpResponse(status=204)
    if _is_flex_source(request):
        resp = HttpResponse("")
        resp["HX-Trigger"] = "closeModal"
        resp["HX-Refresh"] = "true"
        return resp

    cell_template = "core/partials/trainer_planning_cell.html" if _is_trainer_planning_plan(selected_plan) else "core/partials/calendar_cell.html"
    if _is_trainer_planning_plan(selected_plan):
        from django.db.models import prefetch_related_objects
        prefetch_related_objects([slot], "segments")
        _annotate_group_main_paces(slot, selected_plan)
    cell_context = {"day": d,
                "segment_order_value": segment_order_value, "slot": slot, "slot_index": slot_index, "oob": True, "selected_plan": selected_plan}
    if not _is_trainer_planning_plan(selected_plan):
        cell_context.update({"selected_athlete": athlete, "is_override": is_override})
    cell_html = render_to_string(cell_template, cell_context, request=request)
    resp = HttpResponse(cell_html)
    resp["HX-Trigger"] = "closeModal"
    return resp

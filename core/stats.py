from collections import defaultdict
from datetime import date as date_cls
import hashlib
import re
from types import SimpleNamespace

from django.core.cache import cache

from core.zones import ensure_full_zone_dict, DEFAULT_ZONE_SPEED_MPS
from core.models import TrainingSlot, AthleteDayCheck, CoachSettings
from core.parser import implicit_timed_set_seconds, parse_segment_text
from core.training_text import split_main_segments
from core.views.common import _week_days


STATS_CACHE_TTL_S = 300  # 5 min; version bump houdt het toch actueel
STATS_VERSION_KEY = "mila:stats:version"
STATS_SCHEMA_VERSION = "v27"


def active_pause_distance_m(text, reps, speed_mps, pause_mode):
    if pause_mode not in (CoachSettings.PAUSE_MODE_ALWAYS_STATIC, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP):
        return 0.0


    text = str(text or "")
    matches = re.finditer(
        r"\b(ap|p)\s*=?\s*(\d+(?:[.,]\d+)?)\s*(m|min|mins|minute|minutes|sec|secs|second|seconds|s|'|\")?(?![A-Za-z])",
        text, re.I,
    )
    match = next((candidate for candidate in matches if candidate.group(1).lower() == "ap"
                  or pause_mode == CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP), None)
    if not match:
        return 0.0

    value = float(match.group(2).replace(",", "."))
    unit = (match.group(3) or "").lower()
    if unit == "m":
        meters_per_pause = value
    elif unit in {"min", "mins", "minute", "minutes", "'"}:
        meters_per_pause = value * 60 * float(speed_mps or 0)
    elif unit in {"sec", "secs", "second", "seconds", "s", '"'}:
        meters_per_pause = value * float(speed_mps or 0)
    else:
        seconds = value * 60 if value <= 10 else value
        meters_per_pause = seconds * float(speed_mps or 0)

    nested = re.search(r"\b(\d+)\s*(?:x|\*|×)\s*\(\s*(\d+)\s*(?:x|\*|×)", text, re.I)
    if nested:
        set_count, reps_per_set = int(nested.group(1)), int(nested.group(2))
        pause_count = set_count * max(0, reps_per_set - 1)
    else:
        # Older saved segments can have stale repetition metadata (often the
        # default of 1). The workout notation is authoritative when it
        # explicitly contains a repeat count; keep the stored value as a
        # fallback for legacy text that does not parse as a repeated block.
        explicit_reps = re.match(r"^\s*\d+\s*(?:x|\*|×)\s*(?:\(|\d)", text, re.I)
        parsed = parse_segment_text(text, zone_required=False) if explicit_reps else None
        text_reps = getattr(parsed, "reps", None) if parsed and parsed.ok else None
        try:
            effective_reps = int(text_reps) if text_reps is not None else int(reps or 1)
            pause_count = max(0, effective_reps - 1)
        except (TypeError, ValueError):
            pause_count = 0
    return meters_per_pause * pause_count


def _watch_loads_for_slot(slot):
    from core.watch_processing import is_walking_load
    if str(getattr(slot, "source", "") or "") not in {"watch_a", "watch_b", "watch_c", "watch_d", "watch_e", "watch_f"}:
        return []
    raw_loads = getattr(slot, "watch_loads", None)
    if not isinstance(raw_loads, list):
        return []
    loads = []
    for raw in raw_loads:
        if not isinstance(raw, dict):
            continue
        if str(raw.get("segment") or "CORE").upper() == "IGNORE":
            continue
        try:
            meters = float(raw.get("meters") or 0)
            seconds = float(raw.get("seconds") or 0)
        except (TypeError, ValueError):
            continue
        zone = str(raw.get("zone") or "")
        if meters <= 0 or seconds <= 0 or zone not in {"0", "1", "2", "3", "4", "5", "6"}:
            continue
        loads.append({
            "walking": is_walking_load(meters, seconds),
            "zone": zone,
            "meters": meters,
            "seconds": seconds,
            "t_key": str(raw.get("t_key") or ""),
            "race": bool(raw.get("race")),
        })
    return loads


def _stats_version() -> int:
    v = cache.get(STATS_VERSION_KEY)
    try:
        return int(v or 0)
    except Exception:
        return 0


def _sig(s: str) -> str:
    return hashlib.md5((s or "").encode("utf-8")).hexdigest()


def _athlete_zones_sig(athlete) -> str:
    try:
        z = athlete.get_zone_speed_mps() or {}
    except Exception:
        z = {}

    pr_items = []
    for t in ("600", "800", "1000", "1500", "3000", "5000", "10000"):
        pr_items.append((t, getattr(athlete, f"pr_{t}_s", None)))
    pr_items.append(("TM", getattr(athlete, "pr_tm_s", None)))
    pr_items.append(("THM", getattr(athlete, "pr_thm_s", None)))
    pr_items.append(("T4", getattr(athlete, "pr_400_s", None)))

    items = sorted((str(k), str(v)) for k, v in z.items())
    return _sig(repr(items) + "|" + repr(pr_items))


def _group_sig(athletes) -> str:
    parts = []
    for a in athletes or []:
        parts.append(f"{a.id}:{_athlete_zones_sig(a)}")
    return _sig("|".join(parts))


def _empty_zone_bucket(speeds: dict):
    return {z: {"distance_m": 0, "duration_s": 0} for z in speeds.keys()}


def _empty_alt_bucket():
    # Alternative load is duration-only; Z7 contains Strength minutes.
    return {z: {"duration_s": 0} for z in ("1", "2", "3", "4", "5", "6", "7")}


def _empty_t_bucket():
    return {
        "600": {"distance_m": 0, "duration_s": 0},
        "800": {"distance_m": 0, "duration_s": 0},
        "1000": {"distance_m": 0, "duration_s": 0},
        "1500": {"distance_m": 0, "duration_s": 0},
        "3000": {"distance_m": 0, "duration_s": 0},
        "5000": {"distance_m": 0, "duration_s": 0},
        "10000": {"distance_m": 0, "duration_s": 0},
        "TM": {"distance_m": 0, "duration_s": 0},
        "THM": {"distance_m": 0, "duration_s": 0},
        "T4": {"distance_m": 0, "duration_s": 0},
    }


def _t_speed_mps(athlete, t_type: str):
    if not athlete or not t_type:
        return None

    field_map = {
        "600": "pr_600_s",
        "800": "pr_800_s",
        "1000": "pr_1000_s",
        "1500": "pr_1500_s",
        "3000": "pr_3000_s",
        "5000": "pr_5000_s",
        "10000": "pr_10000_s",
        "TM": "pr_tm_s",
        "THM": "pr_thm_s",
        "T4": "pr_400_s",
    }

    distance_map = {
        "600": 600.0,
        "800": 800.0,
        "1000": 1000.0,
        "1500": 1500.0,
        "3000": 3000.0,
        "5000": 5000.0,
        "10000": 10000.0,
        "TM": 42195.0,
        "THM": 21097.5,
        "T4": 400.0,
    }

    field = field_map.get(t_type)
    distance_m = distance_map.get(t_type)
    if not field or not distance_m:
        return None

    pr_s = getattr(athlete, field, None)
    if not pr_s:
        return None

    try:
        return float(distance_m) / float(pr_s)
    except Exception:
        return None


def _norm_m_base(seg, speed_mps: float) -> int:
    duration = implicit_timed_set_seconds(getattr(seg, "text", ""))
    if duration and speed_mps:
        return int(round(duration * float(speed_mps)))

    nm = int(seg.norm_distance_m or 0)
    if nm > 0:
        return nm

    if seg.distance_m:
        return int(seg.reps or 1) * int(seg.distance_m)

    if seg.duration_s and speed_mps:
        return int(round(int(seg.duration_s) * float(speed_mps)))

    return 0


def _norm_m_athlete(seg, speed_mps: float) -> int:
    duration = implicit_timed_set_seconds(getattr(seg, "text", ""))
    if duration and speed_mps:
        return int(round(duration * float(speed_mps)))

    if seg.distance_m:
        return int(seg.reps or 1) * int(seg.distance_m)

    if seg.duration_s and speed_mps:
        return int(round(int(seg.duration_s) * float(speed_mps)))

    nm = int(seg.norm_distance_m or 0)
    if nm > 0:
        return nm

    return 0


def _dur_s(seg, nm: int, speed_mps: float) -> int:
    duration = implicit_timed_set_seconds(getattr(seg, "text", "")) or seg.duration_s
    if duration:
        return int(duration)

    if nm > 0 and speed_mps > 0:
        return int(round(float(nm) / float(speed_mps)))

    return 0




_COMPOUND_SET_RE = re.compile(r"\b(\d+)\s*[x*×]\s*\(\s*([^()]+)(?:\)|$)", re.IGNORECASE)
_COMPOUND_DISTANCE_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", re.IGNORECASE)
_COMPOUND_ZONE_RE = re.compile(r"\bZ\s*([0-6])\b", re.IGNORECASE)
_COMPOUND_T_RE = re.compile(r"\b(T\s*(?:600|800|1000|1500|3000|5000|10000|6|8|1|15|3|5|10|4)|TM|THM)\b", re.IGNORECASE)


_PROGRESSIVE_ZONE_RE = re.compile(
    r"\bZ\s*([0-6])\s*(?:>|-)\s*Z?\s*([0-6])\b",
    re.IGNORECASE,
)
_PROGRESSIVE_T_RE = re.compile(
    r"\b(T\s*(?:600|800|1000|1500|3000|5000|10000|15|10|8|6|5|4|3|1)|TM|THM)\s*(?:>|-)\s*(T\s*(?:600|800|1000|1500|3000|5000|10000|15|10|8|6|5|4|3|1)|TM|THM)\b",
    re.IGNORECASE,
)


def _progressive_t_types(seg):
    text = (getattr(seg, "text", "") or "").strip()
    match = _PROGRESSIVE_T_RE.search(text)
    if not match:
        return None

    t1 = _normalize_compound_t_type(match.group(1))
    t2 = _normalize_compound_t_type(match.group(2))
    if not t1 or not t2 or t1 == t2:
        return None

    return tuple(_progressive_t_range(t1, t2))


def _progressive_zone_range(start_zone, end_zone):
    try:
        start = int(start_zone)
        end = int(end_zone)
    except (TypeError, ValueError):
        return []
    if start == end or start < 1 or start > 6 or end < 1 or end > 6:
        return []
    step = 1 if end > start else -1
    return [str(zone) for zone in range(start, end + step, step)]


def _progressive_t_range(start_t, end_t):
    order = ["TM", "THM", "10000", "5000", "3000", "1500", "1000", "800", "600", "T4"]
    start = _normalize_compound_t_type(start_t)
    end = _normalize_compound_t_type(end_t)
    if not start or not end or start == end or start not in order or end not in order:
        return []
    start_index = order.index(start)
    end_index = order.index(end)
    step = 1 if end_index > start_index else -1
    return order[start_index:end_index + step:step]


def _split_int_total(total, pieces):
    pieces = int(pieces or 0)
    if pieces <= 0:
        return []
    total = int(total or 0)
    base = total // pieces
    remainder = total % pieces
    return [base + (1 if index >= pieces - remainder else 0) for index in range(pieces)]


def _default_zone_for_t_type(t_type: str):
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
    return mapping.get(str(t_type or "").strip().upper())


def _progressive_zone_loads(seg, speeds: dict, total_nm: int, total_duration_s: int, total_speed_mps: float = None):
    """
    Herkent progressive zones zoals 4*1000m z2>z3.
    The segment remains one saved CORE line; only stats splits it 50/50.
    """
    text = (getattr(seg, "text", "") or "").strip()
    match = _PROGRESSIVE_ZONE_RE.search(text)
    if not match:
        return None

    zones = _progressive_zone_range(match.group(1), match.group(2))
    if not zones or any(zone not in speeds for zone in zones):
        return None

    total_nm = int(total_nm or 0)
    total_duration_s = int(total_duration_s or 0)

    if total_nm <= 0 and total_duration_s <= 0:
        return None

    if total_duration_s > 0 and total_nm <= 0:
        loads = []
        for z, dur in zip(zones, _split_int_total(total_duration_s, len(zones))):
            speed = float(total_speed_mps or speeds[z])
            loads.append({
                "zone": z,
                "distance_m": int(round(float(dur) * speed)),
                "duration_s": int(dur),
        })
        return loads

    loads = []
    for z, nm in zip(zones, _split_int_total(total_nm, len(zones))):
        speed = float(speeds[z])
        loads.append({
            "zone": z,
            "distance_m": int(nm),
            "duration_s": _dur_s(seg, int(nm), speed),
        })

    return loads or None


def _normalize_compound_t_type(value: str):
    v = str(value or "").strip().upper().replace(" ", "")
    mapping = {
        "8": "800",
        "15": "1500",
        "1": "1000",
        "3": "3000",
        "5": "5000",
        "10": "10000",
        "T6": "600",
        "T8": "800",
        "T1": "1000",
        "T15": "1500",
        "T3": "3000",
        "T5": "5000",
        "T10": "10000",
        "T600": "600",
        "T800": "800",
        "T1000": "1000",
        "T1500": "1500",
        "T3000": "3000",
        "T5000": "5000",
        "T10000": "10000",
        "TM": "TM",
        "THM": "THM",
        "T4": "T4",
    }
    return mapping.get(v, v if v in ("600", "800", "1000", "1500", "3000", "5000", "10000") else "")


def _compound_distance_to_m(value: str, unit: str) -> int:
    v = float(str(value).replace(",", "."))
    u = str(unit or "").lower()
    if u in ("k", "km"):
        v *= 1000.0
    return int(round(v))


def _compound_rep_loads(seg, default_zone: str, speeds: dict):
    """
    Herkent compound reps zoals: 25*(300m z2-100m z1).
    Returns separate load rows without changing the saved segment or UI text.
    """
    text = (getattr(seg, "text", "") or "").strip()
    match = _COMPOUND_SET_RE.search(text)
    if not match:
        return None

    try:
        outer_reps = int(match.group(1))
    except Exception:
        return None

    inner = match.group(2) or ""
    parts = [p.strip() for p in re.split(r"\s*[-+]\s*", inner) if p.strip()]
    if len(parts) < 2:
        return None

    default_t = (getattr(seg, "t_type", "") or "").strip()
    loads = []

    for part in parts:
        dm = _COMPOUND_DISTANCE_RE.search(part)
        if not dm:
            return None

        dist_m = _compound_distance_to_m(dm.group(1), dm.group(2))

        tm = _COMPOUND_T_RE.search(part)
        part_t = _normalize_compound_t_type(tm.group(1)) if tm else default_t

        nm = int(outer_reps * dist_m)
        progressive_match = _PROGRESSIVE_ZONE_RE.search(part)
        if progressive_match:
            part_zones = _progressive_zone_range(
                progressive_match.group(1),
                progressive_match.group(2),
            )
            if not part_zones or any(part_zone not in speeds for part_zone in part_zones):
                return None
            for part_zone, zone_nm in zip(part_zones, _split_int_total(nm, len(part_zones))):
                speed = float(speeds[part_zone])
                loads.append({
                    "zone": part_zone,
                    "t_type": part_t,
                    "distance_m": zone_nm,
                    "duration_s": _dur_s(seg, zone_nm, speed),
                })
            continue

        zm = _COMPOUND_ZONE_RE.search(part)
        part_zone = str(zm.group(1)) if zm else str(default_zone or "")
        if not part_zone or part_zone not in speeds:
            return None
        speed = float(speeds[part_zone])
        loads.append({
            "zone": part_zone,
            "t_type": part_t,
            "distance_m": nm,
            "duration_s": _dur_s(seg, nm, speed),
        })

    return loads or None


_SIMPLE_REPS_DISTANCE_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(?:x|\*|×)\s*(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", re.IGNORECASE)
_SIMPLE_DISTANCE_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", re.IGNORECASE)
_SIMPLE_MIN_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(?:'|min\b)", re.IGNORECASE)
_SIMPLE_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")


def _text_duration_s(text: str) -> int:
    set_match = re.search(r"\b(\d+)\s*(?:x|\*|Ã—)\s*\(([^)]+)\)", text or "", re.IGNORECASE)
    if set_match:
        try:
            reps = int(set_match.group(1))
        except Exception:
            reps = 0
        total_s = 0
        parts = [part.strip() for part in re.split(r"\s*-\s*", set_match.group(2) or "") if part.strip()]
        all_duration = bool(parts)
        for part in parts:
            seconds = _text_duration_s(part)
            if seconds <= 0:
                all_duration = False
                break
            total_s += seconds
        if reps > 0 and all_duration and total_s > 0:
            return reps * total_s

    tm = _SIMPLE_TIME_RE.search(text or "")
    if tm:
        a = int(tm.group(1))
        b = int(tm.group(2))
        c = tm.group(3)
        if c is not None:
            return (a * 3600) + (b * 60) + int(c)
        return (a * 60) + b

    ss = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:\"|sec\b|s\b)", text or "", re.IGNORECASE)
    if ss:
        try:
            return int(round(float(ss.group(1).replace(",", "."))))
        except Exception:
            return 0

    mm = _SIMPLE_MIN_RE.search(text or "")
    if mm:
        try:
            return int(round(float(mm.group(1).replace(",", ".")) * 60.0))
        except Exception:
            return 0

    return 0


def _alt_zone_durations(seg):
    from core.alternative import segment_zone_durations
    return segment_zone_durations(seg,_text_duration_s)


def _text_fallback_loads(seg, default_zone: str, speeds: dict, t_speed_func=None):
    """
    Fallback for athlete overrides saved as text segments.
    The parser structure stays untouched; stats only interprets the text for totals.
    """
    text = (getattr(seg, "text", "") or "").strip()
    if not text:
        return None

    default_t = (getattr(seg, "t_type", "") or "").strip()
    chunks = []
    for line in re.split(r"[\n/]+", text):
        line = line.strip()
        if line:
            chunks.append(line)

    loads = []
    for chunk in chunks or [text]:
        zm = _COMPOUND_ZONE_RE.search(chunk)
        zone = str(zm.group(1)) if zm else str(default_zone or "")
        if not zone or zone not in speeds:
            continue

        tm = _COMPOUND_T_RE.search(chunk)
        t_type = _normalize_compound_t_type(tm.group(1)) if tm else default_t

        reps_match = _SIMPLE_REPS_DISTANCE_RE.search(chunk)
        single_match = _SIMPLE_DISTANCE_RE.search(chunk)
        duration_s = _text_duration_s(chunk)

        if reps_match:
            try:
                reps = float(reps_match.group(1).replace(",", "."))
                dist_m = _compound_distance_to_m(reps_match.group(2), reps_match.group(3))
                nm = int(round(reps * dist_m))
            except Exception:
                nm = 0
        elif single_match:
            nm = _compound_distance_to_m(single_match.group(1), single_match.group(2))
        elif duration_s:
            reps_match2 = re.search(r"(\d+)\s*(?:x|\*|×)", chunk)
            reps2 = int(reps_match2.group(1)) if reps_match2 else 1
            total_duration = duration_s * reps2
            t_speed = t_speed_func(t_type) if (t_type and t_speed_func) else None
            speed = float(t_speed) if t_speed else float(speeds[zone])
            nm = int(round(total_duration * speed))
            duration_s = total_duration
        else:
            nm = 0

        if nm <= 0:
            continue

        speed_for_duration = float(speeds[zone])
        dur = int(duration_s) if duration_s else int(round(float(nm) / speed_for_duration))

        loads.append({
            "zone": zone,
            "t_type": t_type,
            "distance_m": nm,
            "duration_s": dur,
        })

    return loads or None

def _apply_progressive_zone_split(seg, zones, speeds, nm, dur, t_totals=None, t="", zone=None):
    progressive_loads = _progressive_zone_loads(seg, speeds, nm, dur, None)
    progressive_t = _progressive_t_types(seg)

    if not progressive_loads:
        if not progressive_t:
            return False

        text = (getattr(seg, "text", "") or "").strip()
        has_explicit_zone = bool(_COMPOUND_ZONE_RE.search(text))

        zones_for_t = [str(zone or getattr(seg, "zone", "") or "") for _ in progressive_t]
        if not has_explicit_zone:
            zones_for_t = [
                _default_zone_for_t_type(t_type) or zones_for_t[index]
                for index, t_type in enumerate(progressive_t)
            ]

        if any((not z or z not in speeds) for z in zones_for_t):
            return False

        progressive_loads = [
            {
                "zone": load_zone,
                "t_type": load_t,
                "distance_m": load_nm,
                "duration_s": load_dur,
            }
            for load_t, load_zone, load_nm, load_dur in zip(
                progressive_t,
                zones_for_t,
                _split_int_total(nm, len(progressive_t)),
                _split_int_total(dur, len(progressive_t)),
            )
        ]

    split_count = len(progressive_loads)

    for i, load in enumerate(progressive_loads):
        load_zone = str(load["zone"])
        load_nm = int(load["distance_m"])
        load_dur = int(load["duration_s"])

        if t_totals is not None:
            if progressive_t:
                t_key = (load.get("t_type") or "").strip()
                if not t_key:
                    t_key = progressive_t[0] if i < split_count / 2 else progressive_t[1]
                if t_key in t_totals:
                    t_totals[t_key]["distance_m"] += load_nm
                    t_totals[t_key]["duration_s"] += load_dur
            elif t in t_totals:
                t_totals[t]["distance_m"] += load_nm
                t_totals[t]["duration_s"] += load_dur

        zones[load_zone]["distance_m"] += load_nm
        zones[load_zone]["duration_s"] += load_dur

    return True


def _fetch_week_slots(plan, week_start: date_cls, athlete_ids=None):
    days = _week_days(week_start)

    base_qs = (
        TrainingSlot.objects.filter(
            plan=plan,
            athlete__isnull=True,
            date__in=days,
            slot_index__in=(1, 2),
        )
        .prefetch_related("segments")
    )
    base_map = {}
    for s in base_qs:
        base_map[(s.date, s.slot_index)] = s

    override_map = {}
    if athlete_ids:
        ov_qs = (
            TrainingSlot.objects.filter(
                plan=plan,
                athlete_id__in=list(athlete_ids),
                date__in=days,
                slot_index__in=(1, 2),
            )
            .prefetch_related("segments")
        )
        for s in ov_qs:
            override_map[(s.athlete_id, s.date, s.slot_index)] = s

    return base_map, override_map


def base_week_stats(plan, week_start: date_cls, pause_mode=None):
    if not plan:
        return {"zones": {}, "race": {}, "alt_zones": _empty_alt_bucket(), "t_totals": _empty_t_bucket()}

    v = _stats_version()
    cache_key = f"mila:stats:base:{STATS_SCHEMA_VERSION}:{plan.id}:{week_start.isoformat()}:{pause_mode or 'static'}:v{v}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    speeds = ensure_full_zone_dict(dict(DEFAULT_ZONE_SPEED_MPS))
    zones = _empty_zone_bucket(speeds)
    alt_zones = _empty_alt_bucket()
    race = {"distance_m": 0, "duration_s": 0}
    t_totals = _empty_t_bucket()

    base_map, _ = _fetch_week_slots(plan, week_start, athlete_ids=None)
    days = _week_days(week_start)

    for day in days:
        for slot_index in (1, 2):
            slot = base_map.get((day, slot_index))
            if not slot:
                continue

            for seg in slot.segments.all():
                if seg.type == "CORE2":
                    from core.strength import strength_duration_s
                    alt_zones["7"]["duration_s"] += strength_duration_s(seg.text)
                    continue
                if seg.type == "MOB":
                    continue

                special = (getattr(seg, "special", "") or "").strip()
                if special == "STRENGTH":
                    continue

                is_race = special in ("RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING")
                z_raw = (seg.zone or "").strip()
                zone = str(z_raw) if z_raw else ("4" if is_race else "")

                if seg.type == "ALT":
                    for alt_zone, alt_duration_s in _alt_zone_durations(seg):
                        alt_zones[alt_zone]["duration_s"] += alt_duration_s
                    continue

                pause_zone = "0" if getattr(slot, "running_zero_zone", False) else "1"
                pause_m = active_pause_distance_m(
                    getattr(seg, "text", ""), getattr(seg, "reps", 1), speeds.get(pause_zone), pause_mode
                )
                if pause_m > 0:
                    zones[pause_zone]["distance_m"] += int(round(pause_m))
                    z1_speed = float(speeds.get(pause_zone) or 0)
                    zones[pause_zone]["duration_s"] += int(round(pause_m / z1_speed)) if z1_speed > 0 else 0

                if str(getattr(seg, "type", "")).upper() == "CORE":
                    main_parts = split_main_segments(getattr(seg, "text", ""))
                    if len(main_parts) > 1:
                        for main_part in main_parts:
                            part_zone_match = _COMPOUND_ZONE_RE.search(main_part)
                            part_zone = str(part_zone_match.group(1)) if part_zone_match else zone
                            part_segment = SimpleNamespace(text=main_part, t_type="")
                            part_loads = _text_fallback_loads(
                                part_segment,
                                part_zone,
                                speeds,
                                lambda tt: _t_speed_mps(athlete, tt),
                            ) or []
                            for load in part_loads:
                                load_zone = load["zone"]
                                load_nm = int(load["distance_m"])
                                load_dur = int(load["duration_s"])
                                load_t = (load.get("t_type") or "").strip()
                                if load_t in t_totals:
                                    t_totals[load_t]["distance_m"] += load_nm
                                    t_totals[load_t]["duration_s"] += load_dur
                                if is_race:
                                    race["distance_m"] += load_nm
                                    race["duration_s"] += load_dur
                                else:
                                    zones[load_zone]["distance_m"] += load_nm
                                    zones[load_zone]["duration_s"] += load_dur
                        continue

                if not zone or zone not in speeds:
                    continue

                compound_loads = _compound_rep_loads(seg, zone, speeds)
                if compound_loads:
                    for load in compound_loads:
                        load_zone = load["zone"]
                        nm = int(load["distance_m"])
                        dur = int(load["duration_s"])
                        t = (load.get("t_type") or "").strip()

                        if t in t_totals:
                            t_totals[t]["distance_m"] += int(nm)
                            t_totals[t]["duration_s"] += int(dur)

                        if is_race:
                            race["distance_m"] += int(nm)
                            race["duration_s"] += int(dur)
                        else:
                            zones[load_zone]["distance_m"] += int(nm)
                            zones[load_zone]["duration_s"] += int(dur)
                    continue

                speed = float(speeds[zone])
                nm = _norm_m_base(seg, speed)
                if nm <= 0:
                    continue

                dur = _dur_s(seg, nm, speed)

                t = (getattr(seg, "t_type", "") or "").strip()
                if _apply_progressive_zone_split(seg, zones, speeds, nm, dur, t_totals, t, zone):
                    continue

                if t in t_totals:
                    t_totals[t]["distance_m"] += int(nm)
                    t_totals[t]["duration_s"] += int(dur)

                if is_race:
                    race["distance_m"] += int(nm)
                    race["duration_s"] += int(dur)
                else:
                    zones[zone]["distance_m"] += int(nm)
                    zones[zone]["duration_s"] += int(dur)

    out = {"zones": zones, "race": race, "alt_zones": alt_zones, "t_totals": t_totals}
    cache.set(cache_key, out, STATS_CACHE_TTL_S)
    return out


def athlete_week_stats(plan, athlete, week_start: date_cls, pause_mode=None):
    if not plan or not athlete:
        return {"zones": {}, "race": {}, "alt_zones": _empty_alt_bucket(), "t_totals": _empty_t_bucket()}

    v = _stats_version()
    zones_sig = _athlete_zones_sig(athlete)
    cache_key = f"mila:stats:athlete:{STATS_SCHEMA_VERSION}:{plan.id}:{athlete.id}:{week_start.isoformat()}:{zones_sig}:{pause_mode or 'static'}:v{v}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    speeds = ensure_full_zone_dict(athlete.get_zone_speed_mps())
    zones = _empty_zone_bucket(speeds)
    alt_zones = _empty_alt_bucket()
    race = {"distance_m": 0, "duration_s": 0}
    t_totals = _empty_t_bucket()

    base_map, override_map = _fetch_week_slots(plan, week_start, athlete_ids=[athlete.id])
    days = _week_days(week_start)

    def add_actual_watch_loads(slot):
        measured_loads = _watch_loads_for_slot(slot)
        if not measured_loads:
            return False
        # The Diary load helper keeps measured laps for covered segment types
        # and supplements only manually added types, such as a CD added after
        # a Garmin import. Stats must use that same combined source.
        from core.views.calendar import _ayc_slot_loads_for_totals
        loads = _ayc_slot_loads_for_totals(slot, athlete, pause_mode)
        for load in loads:
            if load.get("kind") == "alt":
                zone = str(load.get("zone") or "")
                if zone in alt_zones:
                    alt_zones[zone]["duration_s"] += float(load.get("seconds") or 0)
                continue
            if load.get("walking"):
                continue
            zone = str(load.get("zone") or "")
            meters = float(load.get("meters") or 0)
            seconds = float(load.get("seconds") or 0)
            t_key = str(load.get("t_key") or "")
            if load.get("race"):
                race["distance_m"] += meters
                race["duration_s"] += seconds
            elif zone in zones:
                zones[zone]["distance_m"] += meters
                zones[zone]["duration_s"] += seconds
            if t_key in t_totals:
                t_totals[t_key]["distance_m"] += meters
                t_totals[t_key]["duration_s"] += seconds
        return True

    for day in days:
        for slot_index in (1, 2):
            check = AthleteDayCheck.objects.filter(
                athlete=athlete,
                date=day,
                slot_index=slot_index
            ).first()

            if check and check.status == AthleteDayCheck.STATUS_NOT_DONE:
                continue

            slot = override_map.get((athlete.id, day, slot_index)) or base_map.get((day, slot_index))
            if not slot:
                continue

            if add_actual_watch_loads(slot):
                continue

            for seg in slot.segments.all():
                if seg.type == "CORE2":
                    from core.strength import strength_duration_s
                    alt_zones["7"]["duration_s"] += strength_duration_s(seg.text)
                    continue
                if seg.type == "MOB":
                    continue

                special = (getattr(seg, "special", "") or "").strip()
                if special == "STRENGTH":
                    continue

                is_race = special in ("RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING")
                z_raw = (seg.zone or "").strip()
                zone = str(z_raw) if z_raw else ("4" if is_race else "")

                if seg.type == "ALT":
                    for alt_zone, alt_duration_s in _alt_zone_durations(seg):
                        alt_zones[alt_zone]["duration_s"] += alt_duration_s
                    continue

                pause_zone = "0" if getattr(slot, "running_zero_zone", False) else "1"
                pause_m = active_pause_distance_m(
                    getattr(seg, "text", ""), getattr(seg, "reps", 1), speeds.get(pause_zone), pause_mode
                )
                if pause_m > 0:
                    zones[pause_zone]["distance_m"] += int(round(pause_m))
                    z1_speed = float(speeds.get(pause_zone) or 0)
                    zones[pause_zone]["duration_s"] += int(round(pause_m / z1_speed)) if z1_speed > 0 else 0

                if str(getattr(seg, "type", "")).upper() == "CORE":
                    main_parts = split_main_segments(getattr(seg, "text", ""))
                    if len(main_parts) > 1:
                        for main_part in main_parts:
                            part_zone_match = _COMPOUND_ZONE_RE.search(main_part)
                            part_zone = str(part_zone_match.group(1)) if part_zone_match else zone
                            part_segment = SimpleNamespace(text=main_part, t_type="")
                            part_loads = _text_fallback_loads(
                                part_segment,
                                part_zone,
                                speeds,
                                lambda tt: _t_speed_mps(athlete, tt),
                            ) or []
                            for load in part_loads:
                                load_zone = load["zone"]
                                load_nm = int(load["distance_m"])
                                load_dur = int(load["duration_s"])
                                load_t = (load.get("t_type") or "").strip()
                                if load_t in t_totals:
                                    t_totals[load_t]["distance_m"] += load_nm
                                    t_totals[load_t]["duration_s"] += load_dur
                                if is_race:
                                    race["distance_m"] += load_nm
                                    race["duration_s"] += load_dur
                                else:
                                    zones[load_zone]["distance_m"] += load_nm
                                    zones[load_zone]["duration_s"] += load_dur
                        continue

                if not zone or zone not in speeds:
                    continue

                compound_loads = _compound_rep_loads(seg, zone, speeds)
                if compound_loads:
                    for load in compound_loads:
                        load_zone = load["zone"]
                        nm = int(load["distance_m"])
                        dur = int(load["duration_s"])
                        t = (load.get("t_type") or "").strip()

                        if t in t_totals:
                            t_totals[t]["distance_m"] += int(nm)
                            t_totals[t]["duration_s"] += int(dur)

                        if is_race:
                            race["distance_m"] += int(nm)
                            race["duration_s"] += int(dur)
                        else:
                            zones[load_zone]["distance_m"] += int(nm)
                            zones[load_zone]["duration_s"] += int(dur)
                    continue

                t = (getattr(seg, "t_type", "") or "").strip()
                t_speed = _t_speed_mps(athlete, t) if seg.duration_s else None
                speed = float(t_speed) if t_speed else float(speeds[zone])
                nm = _norm_m_athlete(seg, speed)
                if nm <= 0:
                    fallback_loads = _text_fallback_loads(seg, zone, speeds, lambda tt: _t_speed_mps(athlete, tt))
                    if fallback_loads:
                        for load in fallback_loads:
                            load_zone = load["zone"]
                            load_nm = int(load["distance_m"])
                            load_dur = int(load["duration_s"])
                            load_t = (load.get("t_type") or "").strip()

                            if load_t in t_totals:
                                t_totals[load_t]["distance_m"] += int(load_nm)
                                t_totals[load_t]["duration_s"] += int(load_dur)

                            if is_race:
                                race["distance_m"] += int(load_nm)
                                race["duration_s"] += int(load_dur)
                            else:
                                zones[load_zone]["distance_m"] += int(load_nm)
                                zones[load_zone]["duration_s"] += int(load_dur)
                        continue

                    continue

                dur = _dur_s(seg, nm, speed)

                t = (getattr(seg, "t_type", "") or "").strip()
                if _apply_progressive_zone_split(seg, zones, speeds, nm, dur, t_totals, t, zone):
                    continue

                if t in t_totals:
                    t_totals[t]["distance_m"] += int(nm)
                    t_totals[t]["duration_s"] += int(dur)

                if is_race:
                    race["distance_m"] += int(nm)
                    race["duration_s"] += int(dur)
                else:
                    zones[zone]["distance_m"] += int(nm)
                    zones[zone]["duration_s"] += int(dur)

    out = {"zones": zones, "race": race, "alt_zones": alt_zones, "t_totals": t_totals}
    cache.set(cache_key, out, STATS_CACHE_TTL_S)
    return out


def group_week_stats(plan, athletes, week_start: date_cls, pause_mode=None):
    athletes = list(athletes or [])
    if not plan or not athletes:
        return {"zones": {}, "race": {}, "alt_zones": _empty_alt_bucket(), "t_totals": _empty_t_bucket()}

    v = _stats_version()
    gsig = _group_sig(athletes)
    cache_key = f"mila:stats:group:{STATS_SCHEMA_VERSION}:{plan.id}:{week_start.isoformat()}:{gsig}:{pause_mode or 'static'}:v{v}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    zone_speed_sums = defaultdict(float)
    zone_speed_counts = defaultdict(int)
    for a in athletes:
        speeds = ensure_full_zone_dict(a.get_zone_speed_mps())
        for z in ("0", "1", "2", "3", "4", "5", "6"):
            try:
                zone_speed_sums[z] += float(speeds[z])
                zone_speed_counts[z] += 1
            except Exception:
                pass

    avg_zone_speeds = {}
    for z in ("0", "1", "2", "3", "4", "5", "6"):
        if zone_speed_counts[z] > 0:
            avg_zone_speeds[z] = zone_speed_sums[z] / zone_speed_counts[z]
        else:
            avg_zone_speeds[z] = float(ensure_full_zone_dict(DEFAULT_ZONE_SPEED_MPS)[z])

    zones = _empty_zone_bucket(avg_zone_speeds)
    alt_zones = _empty_alt_bucket()
    race = {"distance_m": 0, "duration_s": 0}
    t_totals = _empty_t_bucket()

    def _avg_t_speed(t_type: str):
        vals = []
        for a in athletes:
            s = _t_speed_mps(a, t_type)
            if s:
                vals.append(float(s))
        if vals:
            return sum(vals) / float(len(vals))
        return None

    base_map, _ = _fetch_week_slots(plan, week_start, athlete_ids=None)
    days = _week_days(week_start)

    for day in days:
        for slot_index in (1, 2):
            slot = base_map.get((day, slot_index))
            if not slot:
                continue

            for seg in slot.segments.all():
                if seg.type == "CORE2":
                    from core.strength import strength_duration_s
                    alt_zones["7"]["duration_s"] += strength_duration_s(seg.text)
                    continue
                if seg.type == "MOB":
                    continue

                special = (getattr(seg, "special", "") or "").strip()
                if special == "STRENGTH":
                    continue

                is_race = special in ("RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING")
                z_raw = (seg.zone or "").strip()
                zone = str(z_raw) if z_raw else ("4" if is_race else "")

                if seg.type == "ALT":
                    for alt_zone, alt_duration_s in _alt_zone_durations(seg):
                        alt_zones[alt_zone]["duration_s"] += alt_duration_s
                    continue

                pause_zone = "0" if getattr(slot, "running_zero_zone", False) else "1"
                pause_m = active_pause_distance_m(
                    getattr(seg, "text", ""), getattr(seg, "reps", 1), avg_zone_speeds.get(pause_zone), pause_mode
                )
                if pause_m > 0:
                    zones[pause_zone]["distance_m"] += int(round(pause_m))
                    z1_speed = float(avg_zone_speeds.get(pause_zone) or 0)
                    zones[pause_zone]["duration_s"] += int(round(pause_m / z1_speed)) if z1_speed > 0 else 0

                if not zone or zone not in avg_zone_speeds:
                    continue

                compound_loads = _compound_rep_loads(seg, zone, avg_zone_speeds)
                if compound_loads:
                    for load in compound_loads:
                        load_zone = load["zone"]
                        nm = int(load["distance_m"])
                        dur = int(load["duration_s"])
                        t = (load.get("t_type") or "").strip()

                        if t in t_totals:
                            t_totals[t]["distance_m"] += int(nm)
                            t_totals[t]["duration_s"] += int(dur)

                        if is_race:
                            race["distance_m"] += int(nm)
                            race["duration_s"] += int(dur)
                        else:
                            zones[load_zone]["distance_m"] += int(nm)
                            zones[load_zone]["duration_s"] += int(dur)
                    continue

                t = (getattr(seg, "t_type", "") or "").strip()
                t_speed = _avg_t_speed(t) if seg.duration_s else None
                speed = float(t_speed) if t_speed else float(avg_zone_speeds[zone])

                nm = _norm_m_athlete(seg, speed)
                if nm <= 0:
                    continue

                dur = _dur_s(seg, nm, speed)

                if _apply_progressive_zone_split(seg, zones, avg_zone_speeds, nm, dur, t_totals, t, zone):
                    continue

                if t in t_totals:
                    t_totals[t]["distance_m"] += int(nm)
                    t_totals[t]["duration_s"] += int(dur)

                if is_race:
                    race["distance_m"] += int(nm)
                    race["duration_s"] += int(dur)
                else:
                    zones[zone]["distance_m"] += int(nm)
                    zones[zone]["duration_s"] += int(dur)

    out = {"zones": zones, "race": race, "alt_zones": alt_zones, "t_totals": t_totals}
    cache.set(cache_key, out, STATS_CACHE_TTL_S)
    return out

# core/parser.py
import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class ParseResult:
    ok: bool
    zone: Optional[int] = None          # 1..6
    distance_m: Optional[int] = None    # total distance in meters
    duration_s: Optional[int] = None    # totale duur in seconden
    reps: Optional[int] = None          # bij interval
    rep_distance_m: Optional[int] = None
    special: Optional[str] = None       # RACE / IMPORTANT_RACE / STRENGTH
    t_type: Optional[str] = None        # 800 / 1500 / 3000 / 5000 / 10000
    message: str = ""
    raw: str = ""


# --- Special keywords (no zone needed) ---
_RACE_BANG_RE = re.compile(r"\brace\s*!", re.IGNORECASE)
_RACE_RE = re.compile(r"\brace\b", re.IGNORECASE)
_STRENGTH_RE = re.compile(r"\bstrength\b", re.IGNORECASE)

# --- T labels ---
_T_RE = re.compile(r"\b(?:TM|THM|T4|T\s*(10|5|3|15|1|8|6|600|800|1000|1500|3000|5000|10000))\b", re.IGNORECASE)

# --- Zone & reguliere parsing ---
_ZONE_RE = re.compile(r"Z\s*([1-6])\b", re.IGNORECASE)
_PROGRESSIVE_ZONE_RE = re.compile(
    r"\bZ\s*([1-6])\s*>\s*Z?\s*([1-6])\b",
    re.IGNORECASE,
)

_DURATION_APOS_RE = re.compile(r"(\d+)\s*['’‘´`′]", re.IGNORECASE)
_DURATION_MINWORD_RE = re.compile(r"(\d+)\s*min\b", re.IGNORECASE)
_DURATION_SECONDS_RE = re.compile(r"(\d+)\s*(?:\"|sec\b|s\b)", re.IGNORECASE)
_DURATION_M_RE = re.compile(r"(\d+)\s*m\b", re.IGNORECASE)
_DURATION_HMS_RE = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")

_DISTANCE_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(km|k|m)\b", re.IGNORECASE)

_DUR_REP_SECONDS_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*(\d+)\s*(?:\"|sec\b|s\b)",
    re.IGNORECASE,
)

_NESTED_DUR_REP_SECONDS_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*\(?\s*(\d+)\s*(?:x|\*|×)\s*(\d+)\s*(?:\"|sec\b|s\b)\s*\)?(?=\s|$)",
    re.IGNORECASE,
)

_REP_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*(\d+(?:[.,]\d+)?)\s*(m|km|k)\b",
    re.IGNORECASE,
)

_DUR_REP_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*(\d+)\s*(?:['’‘´`′]|min\b|m\b)",
    re.IGNORECASE,
)

_NESTED_REP_DISTANCE_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*\(?\s*(\d+)\s*(?:x|\*|×)\s*(\d+(?:[.,]\d+)?)\s*(m|km|k)\s*\)?(?=\s|$)",
    re.IGNORECASE,
)

_NESTED_DUR_REP_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*\(?\s*(\d+)\s*(?:x|\*|×)\s*(\d+)\s*(?:['’‘´`′]|min\b|m\b)\s*\)?(?=\s|$)",
    re.IGNORECASE,
)

_SET_RE = re.compile(
    r"\b(\d+)\s*(?:x|\*|×)\s*\(\s*([^)]+?)\s*\)",
    re.IGNORECASE,
)

_SET_DISTANCE_TOKEN_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(km|k|m)\s*$", re.IGNORECASE)
_SET_MINUTES_TOKEN_RE = re.compile(r"^\s*(\d+)\s*['’‘´`′]\s*$", re.IGNORECASE)
_SET_MINWORD_TOKEN_RE = re.compile(r"^\s*(\d+)\s*min\s*$", re.IGNORECASE)
_SET_SECONDS_TOKEN_RE = re.compile(r"^\s*(\d+)\s*(?:\"|sec|s)\s*$", re.IGNORECASE)
_SET_HMS_TOKEN_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$")

# Decimal durations such as 1.5 min are supported in all planner inputs.
_DECIMAL_NUMBER = r"\d+(?:[.,]\d+)?"
_DURATION_APOS_RE = re.compile(rf"({_DECIMAL_NUMBER})\s*['’‘´`′]", re.IGNORECASE)
_DURATION_MINWORD_RE = re.compile(rf"({_DECIMAL_NUMBER})\s*min\b", re.IGNORECASE)
_DURATION_SECONDS_RE = re.compile(rf"({_DECIMAL_NUMBER})\s*(?:\"|sec\b|s\b)", re.IGNORECASE)
_DUR_REP_SECONDS_RE = re.compile(rf"\b(\d+)\s*(?:x|\*|×|Ã—)\s*({_DECIMAL_NUMBER})\s*(?:\"|sec\b|s\b)", re.IGNORECASE)
_NESTED_DUR_REP_SECONDS_RE = re.compile(rf"\b(\d+)\s*(?:x|\*|×|Ã—)\s*\(?\s*(\d+)\s*(?:x|\*|×|Ã—)\s*({_DECIMAL_NUMBER})\s*(?:\"|sec\b|s\b)\s*\)?(?=\s|$)", re.IGNORECASE)
_DUR_REP_RE = re.compile(rf"\b(\d+)\s*(?:x|\*|×|Ã—)\s*({_DECIMAL_NUMBER})\s*(?:['’‘´`′]|min\b|m\b)", re.IGNORECASE)
_NESTED_DUR_REP_RE = re.compile(rf"\b(\d+)\s*(?:x|\*|×|Ã—)\s*\(?\s*(\d+)\s*(?:x|\*|×|Ã—)\s*({_DECIMAL_NUMBER})\s*(?:['’‘´`′]|min\b|m\b)\s*\)?(?=\s|$)", re.IGNORECASE)
_SET_MINUTES_TOKEN_RE = re.compile(rf"^\s*({_DECIMAL_NUMBER})\s*['’‘´`′]\s*$", re.IGNORECASE)
_SET_MINWORD_TOKEN_RE = re.compile(rf"^\s*({_DECIMAL_NUMBER})\s*min\s*$", re.IGNORECASE)
_SET_SECONDS_TOKEN_RE = re.compile(rf"^\s*({_DECIMAL_NUMBER})\s*(?:\"|sec|s)\s*$", re.IGNORECASE)


def _normalize_t_type(raw_t: Optional[str]) -> Optional[str]:
    mapping = {
        "TM": "TM",
        "THM": "THM",
        "T4": "T4",
        "T10": "10000",
        "T5": "5000",
        "T3": "3000",
        "T15": "1500",
        "T1": "1000",
        "T8": "800",
        "T6": "600",
        "10": "10000",
        "5": "5000",
        "3": "3000",
        "15": "1500",
        "1": "1000",
        "8": "800",
        "6": "600",
        "10000": "10000",
        "5000": "5000",
        "3000": "3000",
        "1500": "1500",
        "1000": "1000",
        "800": "800",
        "600": "600",
    }
    return mapping.get(str(raw_t or "").strip().upper()) or None


def _display_t_type(t_type: Optional[str]) -> str:
    mapping = {
        "TM": "M",
        "THM": "HM",
        "T4": "4",
        "10000": "10",
        "5000": "5",
        "3000": "3",
        "1500": "15",
        "1000": "1",
        "800": "8",
        "600": "6",
    }
    return mapping.get(str(t_type or "").strip().upper(), str(t_type or "").strip())


def _resolve_zone_and_t(s: str, zone_required: bool, raw: str):
    tm = _T_RE.search(s)
    if tm:
        token = tm.group(0).upper().replace(" ", "")
    else:
        token = None
    t_type = _normalize_t_type(token)

    zm = _ZONE_RE.search(s)
    explicit_zone = int(zm.group(1)) if zm else None

    if t_type:
        if explicit_zone is not None:
            return explicit_zone, t_type, None

        if t_type == "TM":
            return 2, t_type, None

        if t_type == "THM":
            return 3, t_type, None

        if t_type == "T4":
            return 5, t_type, None

        if t_type in ("600", "800", "1000", "1500"):
            return 5, t_type, None

        if t_type in ("5000", "10000"):
            return 4, t_type, None

        if t_type == "3000":
            return 4, t_type, None

    if explicit_zone is not None:
        return explicit_zone, t_type, None

    if zone_required:
        return None, t_type, ParseResult(
            ok=False,
            message="No zone found (expected e.g. Z2).",
            raw=raw,
        )

    return None, t_type, None


def _clean_set_token(token: str) -> str:
    cleaned = _PROGRESSIVE_ZONE_RE.sub("", token or "")
    cleaned = _ZONE_RE.sub("", cleaned)
    cleaned = _T_RE.sub("", cleaned)
    return re.sub(
        r"\s+\b(?:sp|ap|pp|p)\s*\d+(?:[.,]\d+)?\s*(?:min|sec|s|['′\"″])?(?=\s|$)",
        "", cleaned, flags=re.IGNORECASE,
    ).strip()


def _duration_token_seconds(token: str) -> Optional[int]:
    s = (token or "").strip()
    if not s:
        return None

    tm = _SET_HMS_TOKEN_RE.match(s)
    if tm:
        a = int(tm.group(1))
        b = int(tm.group(2))
        c = tm.group(3)
        return (a * 3600) + (b * 60) + int(c) if c is not None else (a * 60) + b

    sm = _SET_SECONDS_TOKEN_RE.match(s)
    if sm:
        return int(round(float(sm.group(1).replace(",", "."))))

    mm = _SET_MINUTES_TOKEN_RE.match(s) or _SET_MINWORD_TOKEN_RE.match(s)
    if mm:
        minutes = float(mm.group(1).replace(",", "."))
        if minutes > 300:
            return None
        return int(round(minutes * 60))

    return None


def implicit_timed_set_seconds(text: str) -> Optional[int]:
    """Read a parenthesized duration sequence as one set."""
    match = re.match(r"^\s*\(([^()]+)\)", text or "")
    if not match:
        return None
    parts = re.split(r"\s*-\s*", match[1])
    if len(parts) < 2:
        return None
    durations = [_duration_token_seconds(_clean_set_token(part)) for part in parts]
    return sum(durations) if all(durations) else None


def parse_segment_text(text: str, zone_required: bool = True) -> ParseResult:
    """
    Parses segment text.
    - Default (zone_required=True): expects Z1..Z6 or a T-label with a default zone.
    - zone_required=False: accepts text without a zone.
    """
    raw = text
    s = (text or "").strip()
    if not s:
        return ParseResult(ok=False, message="Empty text.", raw=raw)

    # -------------------------------------------------
    # 0) SPECIALS (Race / Race! / Strength) -> no zone required
    # -------------------------------------------------
    if _STRENGTH_RE.search(s):
        return ParseResult(
            ok=True,
            zone=None,
            distance_m=None,
            duration_s=None,
            reps=None,
            rep_distance_m=None,
            special="STRENGTH",
            t_type=None,
            message="Recognized: Strength (no zone/distance parsing needed).",
            raw=raw,
        )

    if _RACE_BANG_RE.search(s):
        am = _DISTANCE_RE.search(s)
        if not am:
            return ParseResult(
                ok=False,
                zone=None,
                special="IMPORTANT_RACE",
                t_type=None,
                message="Recognized: Race!, but no distance found (e.g. 5km or 5000m).",
                raw=raw,
            )
        value = float(am.group(1).replace(",", "."))
        unit = am.group(2).lower()
        total_m = int(round(_to_meters(value, unit)))

        zone = None
        t_type = None
        tm = _T_RE.search(s)
        if tm:
            token = tm.group(0).upper().replace(" ", "")
            t_type = _normalize_t_type(token)
            if t_type == "TM":
                zone = 2
            elif t_type == "THM":
                zone = 3
            elif t_type in ("5000", "10000"):
                zone = 4
            elif t_type in ("600", "800", "1000", "1500", "3000", "T4"):
                zone = 5

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=total_m,
            duration_s=None,
            reps=1,
            rep_distance_m=None,
            special="IMPORTANT_RACE",
            t_type=t_type,
            message=f"Recognized: Race! → {total_m}m",
            raw=raw,
        )

    if _RACE_RE.search(s):
        am = _DISTANCE_RE.search(s)
        if not am:
            return ParseResult(
                ok=False,
                zone=None,
                special="RACE",
                t_type=None,
                message="Recognized: Race, but no distance found (e.g. 5km or 5000m).",
                raw=raw,
            )
        value = float(am.group(1).replace(",", "."))
        unit = am.group(2).lower()
        total_m = int(round(_to_meters(value, unit)))

        zone = None
        t_type = None
        tm = _T_RE.search(s)
        if tm:
            token = tm.group(0).upper().replace(" ", "")
            t_type = _normalize_t_type(token)
            if t_type == "TM":
                zone = 2
            elif t_type == "THM":
                zone = 3
            elif t_type in ("5000", "10000"):
                zone = 4
            elif t_type in ("600", "800", "1000", "1500", "3000", "T4"):
                zone = 5

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=total_m,
            duration_s=None,
            reps=1,
            rep_distance_m=None,
            special="RACE",
            t_type=t_type,
            message=f"Recognized: Race → {total_m}m",
            raw=raw,
        )

    # -------------------------------------------------
    # 1) Zone / T parsing
    # -------------------------------------------------
    zone, t_type, zone_error = _resolve_zone_and_t(s, zone_required=zone_required, raw=raw)
    if zone_error:
        return zone_error

    # -------------------------------------------------
    # 1a) nested reps
    # -------------------------------------------------
    nd = _NESTED_REP_DISTANCE_RE.search(s)
    if nd:
        outer = int(nd.group(1))
        inner = int(nd.group(2))
        rep_value = float(nd.group(3).replace(",", "."))
        unit = nd.group(4).lower()

        rep_m = float(_to_meters(rep_value, unit))
        total_reps = outer * inner
        total_m = int(round(total_reps * rep_m))

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=total_m,
            duration_s=None,
            reps=total_reps,
            rep_distance_m=int(round(rep_m)),
            special=None,
            t_type=t_type,
            message=f"Recognized: {outer}×({inner}×{int(round(rep_m))}m) in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_m}m",
            raw=raw,
        )

    ndr_seconds = _NESTED_DUR_REP_SECONDS_RE.search(s)
    if ndr_seconds:
        outer = int(ndr_seconds.group(1))
        inner = int(ndr_seconds.group(2))
        seconds = float(ndr_seconds.group(3).replace(",", "."))
        total_reps = outer * inner
        total_s = int(round(total_reps * seconds))

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=None,
            duration_s=total_s,
            reps=total_reps,
            rep_distance_m=None,
            special=None,
            t_type=t_type,
            message=f"Recognized: {outer}×({inner}×{seconds}s) in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
            raw=raw,
        )

    ndr = _NESTED_DUR_REP_RE.search(s)
    if ndr:
        outer = int(ndr.group(1))
        inner = int(ndr.group(2))
        minutes = float(ndr.group(3).replace(",", "."))

        if minutes > 300:
            return ParseResult(
                ok=False,
                zone=zone,
                special=None,
                t_type=t_type,
                message="Value looks like meters (too large for minutes). For minutes, use e.g. 30' or 30 min.",
                raw=raw,
            )

        total_reps = outer * inner
        total_s = int(round(total_reps * minutes * 60))

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=None,
            duration_s=total_s,
            reps=total_reps,
            rep_distance_m=None,
            special=None,
            t_type=t_type,
            message=f"Recognized: {outer}×({inner}×{minutes} min) in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
            raw=raw,
        )

    # -------------------------------------------------
    # 1b) set-notatie
    # -------------------------------------------------
    implicit_seconds = implicit_timed_set_seconds(s)
    if implicit_seconds:
        return ParseResult(
            ok=True, zone=zone, duration_s=implicit_seconds, reps=1,
            t_type=t_type, raw=raw, message=f"Recognized: 1 set in Z{zone} → {implicit_seconds}s",
        )

    sm = _SET_RE.search(s)
    if sm:
        reps = int(sm.group(1))
        inner = sm.group(2) or ""
        # Checked Watch previews use ``//`` to separate consecutive work
        # atoms inside a compact set. Treat it like the existing hyphen
        # separator; it is presentation syntax, not a recovery marker here.
        parts = [p.strip() for p in re.split(r"\s*(?://+|-)\s*", inner) if p.strip()]

        if not parts:
            return ParseResult(
                ok=False,
                zone=zone,
                t_type=t_type,
                message="Set notation found, but no items inside the parentheses.",
                raw=raw,
            )

        dist_tokens = []
        all_dist = True
        for p in parts:
            tm = _SET_DISTANCE_TOKEN_RE.match(_clean_set_token(p))
            if not tm:
                all_dist = False
                break
            v = float(tm.group(1).replace(",", "."))
            u = tm.group(2).lower()
            dist_tokens.append(_to_meters(v, u))

        if all_dist:
            rep_m = int(round(sum(dist_tokens)))
            total_m = int(round(reps * rep_m))
            return ParseResult(
                ok=True,
                zone=zone,
                distance_m=total_m,
                duration_s=None,
                reps=reps,
                rep_distance_m=rep_m,
                special=None,
                t_type=t_type,
                message=f"Recognized: {reps}×({inner}) in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_m}m",
                raw=raw,
            )

        duration_seconds_list = []
        all_duration = True
        for p in parts:
            p_clean = _clean_set_token(p)
            seconds = _duration_token_seconds(p_clean)
            if seconds is None:
                all_duration = False
                break
            duration_seconds_list.append(seconds)

        if all_duration:
            rep_s = sum(duration_seconds_list)
            total_s = reps * rep_s
            return ParseResult(
                ok=True,
                zone=zone,
                distance_m=None,
                duration_s=total_s,
                reps=reps,
                rep_distance_m=None,
                special=None,
                t_type=t_type,
                message=f"Recognized: {reps}×({inner}) in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
                raw=raw,
            )

        return ParseResult(
            ok=False,
            zone=zone,
            t_type=t_type,
            message="Set notation found, but items inside () were not recognized as distance (m/km) or time (minutes with ' or 'min').",
            raw=raw,
        )

    # -------------------------------------------------
    # 2) Reps distance
    # -------------------------------------------------
    rm = _REP_RE.search(s)
    if rm:
        reps = int(rm.group(1))
        rep_value = float(rm.group(2).replace(",", "."))
        unit = rm.group(3).lower()

        rep_m = _to_meters(rep_value, unit)
        total_m = int(round(reps * rep_m))

        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=total_m,
            duration_s=None,
            reps=reps,
            rep_distance_m=int(round(rep_m)),
            special=None,
            t_type=t_type,
            message=f"Recognized: {reps}×{int(round(rep_m))}m in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_m}m",
            raw=raw,
        )

    # -------------------------------------------------
    # 3) Reps-duur
    # -------------------------------------------------
    drm_seconds = _DUR_REP_SECONDS_RE.search(s)
    if drm_seconds:
        reps = int(drm_seconds.group(1))
        seconds = float(drm_seconds.group(2).replace(",", "."))
        total_s = int(round(reps * seconds))
        return ParseResult(
            ok=True,
            zone=zone,
            duration_s=total_s,
            distance_m=None,
            reps=reps,
            rep_distance_m=None,
            special=None,
            t_type=t_type,
            message=f"Recognized: {reps}×{seconds}s in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
            raw=raw,
        )

    drm = _DUR_REP_RE.search(s)
    if drm:
        reps = int(drm.group(1))
        minutes = float(drm.group(2).replace(",", "."))

        if minutes <= 300:
            total_s = int(round(reps * minutes * 60))
            return ParseResult(
                ok=True,
                zone=zone,
                duration_s=total_s,
                distance_m=None,
                reps=reps,
                rep_distance_m=None,
                special=None,
                t_type=t_type,
                message=f"Recognized: {reps}×{minutes} min in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
                raw=raw,
            )

    # -------------------------------------------------
    # 4) Distance without reps
    # -------------------------------------------------
    am = _DISTANCE_RE.search(s)
    if am:
        value = float(am.group(1).replace(",", "."))
        unit = am.group(2).lower()
        total_m = int(round(_to_meters(value, unit)))
        return ParseResult(
            ok=True,
            zone=zone,
            distance_m=total_m,
            duration_s=None,
            reps=1,
            rep_distance_m=total_m,
            special=None,
            t_type=t_type,
            message=f"Recognized: {value:g}{unit} in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_m}m",
            raw=raw,
        )

    # -------------------------------------------------
    # 5) Duration in minutes
    # -------------------------------------------------
    ds = _DURATION_SECONDS_RE.search(s)
    if ds:
        seconds = int(round(float(ds.group(1).replace(",", "."))))
        return ParseResult(
            ok=True,
            zone=zone,
            duration_s=seconds,
            distance_m=None,
            reps=None,
            rep_distance_m=None,
            special=None,
            t_type=t_type,
            message=f"Recognized: {seconds}s in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {seconds}s",
            raw=raw,
        )

    dm = _DURATION_APOS_RE.search(s) or _DURATION_MINWORD_RE.search(s) or _DURATION_M_RE.search(s)
    if dm:
        minutes = float(dm.group(1).replace(",", "."))

        if minutes > 300:
            return ParseResult(
                ok=False,
                zone=zone,
                special=None,
                t_type=t_type,
                message="Value looks like meters (too large for minutes). For minutes, use e.g. 30' or 30 min.",
                raw=raw,
            )

        total_s = int(round(minutes * 60))
        return ParseResult(
            ok=True,
            zone=zone,
            duration_s=total_s,
            distance_m=None,
            reps=None,
            rep_distance_m=None,
            special=None,
            t_type=t_type,
            message=f"Recognized: {minutes} min in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
            raw=raw,
        )

    # -------------------------------------------------
    # 6) Duration as hh:mm:ss or mm:ss
    # -------------------------------------------------
    tm = _DURATION_HMS_RE.search(s)
    if tm:
        a = int(tm.group(1))
        b = int(tm.group(2))
        c = tm.group(3)
        if c is None:
            total_s = a * 60 + b
            return ParseResult(
                ok=True,
                zone=zone,
                duration_s=total_s,
                distance_m=None,
                reps=None,
                rep_distance_m=None,
                special=None,
                t_type=t_type,
                message=f"Recognized: {a:02d}:{b:02d} in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
                raw=raw,
            )
        else:
            h = a
            m = b
            sec = int(c)
            total_s = h * 3600 + m * 60 + sec
            return ParseResult(
                ok=True,
                zone=zone,
                duration_s=total_s,
                distance_m=None,
                reps=None,
                rep_distance_m=None,
                special=None,
                t_type=t_type,
                message=f"Recognized: {h:02d}:{m:02d}:{sec:02d} in {('T' + _display_t_type(t_type) + ' / ') if t_type else ''}Z{zone} → {total_s}s",
                raw=raw,
            )

    return ParseResult(
        ok=False,
        zone=zone,
        special=None,
        t_type=t_type,
        message="Zone/T found, but no duration/distance recognized yet.",
        raw=raw,
    )


def _to_meters(value: float, unit: str) -> float:
    unit = unit.lower()
    if unit == "m":
        return value
    if unit in ("k", "km"):
        return value * 1000.0
    return value

"""Alternative duration belongs equally to all zones in a progression."""
import re
import math
from core.training_text import split_main_segments


def whole_alternative_minutes(seconds):
    return max(1, math.floor(seconds / 60 + 0.5))


def display_measured_alternative(text, measured):
    """Round older continuous watch labels in the diary."""
    laps = measured.get("laps") or []
    if measured.get("text") != text or len(laps) != 1:
        return text
    seconds = laps[0].get("seconds")
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 60:
        return text
    match = re.fullmatch(r"([^\d+/'\";]+) (\d+(?:\.\d+)?)s (Z[1-6])", text)
    if not match or match[2] != f"{seconds:g}":
        return text
    return f"{match[1]} {whole_alternative_minutes(seconds)}' {match[3]}"


def expand_time_notation(text, *, allow_progression=False):
    """Bounded Alternative time/zone grammar, including repeated mixed sets."""
    value = str(text or "").strip()
    start = re.search(r"\d|\(",value)
    if not start:
        return None
    value = value[start.start():]
    position = 0
    def whitespace():
        nonlocal position
        while position<len(value) and value[position].isspace():
            position += 1
    def term(depth):
        nonlocal position
        if depth>4:
            raise ValueError
        whitespace()
        prefix = re.match(r"[A-Za-z][A-Za-z _-]*?(?=\d|\()",value[position:])
        if prefix:
            position += prefix.end()
        repeated = re.match(r"(\d+)\s*[×x*]\s*",value[position:])
        if repeated:
            count = int(repeated[1])
            if not 1<=count<=60:
                raise ValueError
            position += repeated.end()
            result = term(depth+1)*count
        elif position<len(value) and value[position]=="(":
            position += 1
            result = sequence(depth+1)
            whitespace()
            if position>=len(value) or value[position]!=")":
                raise ValueError
            position += 1
        else:
            minutes = re.match(r"(\d+(?:[.,]\d+)?)\s*['′’](?:\s*(\d{1,2})(?:[\"″])?)?",value[position:])
            seconds = re.match(r"(\d+(?:[.,]\d+)?)\s*(?:s\b|sec\b|[\"″])",value[position:],re.I)
            if minutes:
                duration = float(minutes[1].replace(",", "."))*60+int(minutes[2] or 0)
                position += minutes.end()
            elif seconds:
                duration = float(seconds[1].replace(",", "."))
                position += seconds.end()
            else:
                raise ValueError
            whitespace()
            zone = re.match(r"Z([1-6])\b",value[position:],re.I)
            if not zone or not 0<duration<=86400:
                raise ValueError
            position += zone.end()
            first = int(zone[1])
            progression = re.match(r"\s*>\s*Z([1-6])\b", value[position:], re.I) if allow_progression else None
            last = int(progression[1]) if progression else first
            if progression:
                position += progression.end()
            step = 1 if first <= last else -1
            zones = range(first, last + step, step)
            result = [(str(label), duration / len(zones)) for label in zones]
        if len(result)>200:
            raise ValueError
        return result
    def sequence(depth):
        nonlocal position
        result = term(depth)
        while True:
            whitespace()
            separator = re.match(r"//|[+\-]",value[position:])
            if not separator:
                break
            position += separator.end()
            result += term(depth)
            if len(result)>200:
                raise ValueError
        return result
    try:
        result = sequence(0)
        whitespace()
        return result if position==len(value) else None
    except (ValueError,IndexError,OverflowError):
        return None


def _compact_pause_loads(text, *, include_recovery=True):
    compact_sequence = re.search(
        r"\b(\d+)\s*[×x*]\s*(?:\(([^)]+)\)|([^()]+?))\s*Z([1-6])"
        r"(?:\s*>\s*Z?([1-6]))?\s+p\s*(\d+(?:[.,]\d+)?)\s*(?:(['′’])(\d{1,2})?[\"″]?|([\"″]|s|sec))?\s*$",
        text or "", re.IGNORECASE,
    )
    if compact_sequence:
        reps = int(compact_sequence.group(1))
        atoms = re.split(r"\s*(?://+|-)\s*", (compact_sequence[2] or compact_sequence[3]).strip())
        seconds = []
        for atom in atoms:
            minute = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*['′’]", atom)
            second = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:s|sec|[\"″])", atom, re.IGNORECASE)
            if minute:
                seconds.append(float(minute.group(1).replace(",", ".")) * 60)
            elif second:
                seconds.append(float(second.group(1).replace(",", ".")))
            else:
                seconds = []
                break
        pause = float(compact_sequence[6].replace(",", "."))
        if compact_sequence[7]:
            pause = pause * 60 + int(compact_sequence[8] or 0)
        elif not compact_sequence[9] and pause <= 10:
            pause *= 60
        if 1 <= reps <= 60 and seconds and all(0 < value <= 86400 for value in seconds) and 0 < pause <= 86400:
            start, end = int(compact_sequence[4]), int(compact_sequence[5] or compact_sequence[4])
            step = 1 if end >= start else -1
            zones = range(start, end + step, step)
            loads = [(str(zone), reps * sum(seconds) / len(zones)) for zone in zones]
            pauses = reps * len(seconds) - 1
            return loads + ([("1", pauses * pause)] if include_recovery and pauses else [])
    return []


def compact_alternative_work_zone(text):
    work = _compact_pause_loads(text, include_recovery=False)
    return work[0][0] if len(work) == 1 else ""


def _expand_standard_alternative(text):
    work = text.split(" ; ", 1)[0].strip()
    match = re.fullmatch(
        r"(?:Cycling|XT|Elliptical)\s+\((.+)\)(?:\s+sp\s*(\d+)(['s])?)?", work, re.I,
    )
    if not match:
        return None
    loads = expand_time_notation(match[1], allow_progression=True) or _compact_pause_loads(match[1])
    if not loads:
        return None
    totals = {}
    for zone, seconds in loads:
        totals[zone] = totals.get(zone, 0) + seconds
    if match[2]:
        value = int(match[2])
        pause_seconds = value * 60 if match[3] == "'" or (not match[3] and value <= 10) else value
        if 0 < pause_seconds <= 86400:
            totals["1"] = totals.get("1", 0) + pause_seconds
    return list(totals.items())


def parse_alternative_text(text):
    from core.parser import ParseResult, parse_segment_text
    if re.search(r"\bz\s*0\b", text, re.I):
        return ParseResult(ok=False, message="Alternative zones start at Z1.", raw=text)
    zoned_text = text if re.search(r"\bz\s*[1-6]\b", text, re.I) else f"{text} Z1"
    expanded = _expand_standard_alternative(zoned_text) or expand_time_notation(zoned_text) or _compact_pause_loads(zoned_text)
    if expanded:
        zones = {zone for zone,_ in expanded}
        return ParseResult(ok=True,duration_s=round(sum(seconds for _,seconds in expanded)),
            zone=int(next(iter(zones))) if len(zones)==1 else None,raw=text)
    return parse_segment_text(zoned_text, zone_required=False)


def segment_zone_durations(seg, duration_for_text):
    from core.strength import is_pilates

    measured = getattr(seg,"watch_alternative_data",None) or {}
    if isinstance(measured,dict) and measured.get("text")==getattr(seg,"text",""):
        laps = measured.get("laps") or []
        if isinstance(laps,list) and laps:
            try:
                if is_pilates(getattr(seg, "text", "")):
                    seconds = sum(float(lap["seconds"]) for lap in laps)
                    if math.isfinite(seconds) and seconds > 0:
                        return [("7", seconds)]
                values = [(str(lap["zone"]),float(lap["seconds"])) for lap in laps]
                if all(zone in set("123456") and math.isfinite(seconds) and seconds>0 for zone,seconds in values):
                    return values
            except (TypeError,KeyError,ValueError,OverflowError):
                pass
    return zone_durations(getattr(seg,"text",""),getattr(seg,"zone",""),
                          float(getattr(seg,"duration_s",None) or 0),duration_for_text)


def watch_alternative_blocks(slot):
    """Keep lap order and infer roles only for a matching compact interval block."""
    blocks = []
    if not slot:
        return blocks
    for segment in slot.display_segments:
        measured = getattr(segment, "watch_alternative_data", None)
        if segment.type != "ALT" or not isinstance(measured, dict) or measured.get("text") != segment.text:
            continue
        laps = measured.get("laps")
        if not isinstance(laps, list) or not laps or any(
            not isinstance(lap, dict) or not isinstance(lap.get("seconds"), (int, float))
            or not math.isfinite(lap["seconds"]) or lap["seconds"] <= 0 for lap in laps
        ):
            continue
        text = segment.text
        pair = re.search(r"\b(\d+)\s*[×x*]\s*\(([^()]*)\)\s*$", text)
        atoms = expand_time_notation(text) if pair else None
        rows = [dict(lap) for lap in laps]
        if (atoms and len(atoms) == len(rows) == 2 * int(pair[1])
                and all(lap.get("role") in (None, "Work" if index % 2 == 0 else "Recovery")
                        for index, lap in enumerate(rows))
                and all(abs(lap["seconds"] - target) <= max(2, target * .06)
                        for lap, (_, target) in zip(rows[:-1], atoms[:-1]))
                and abs(rows[-1]["seconds"] - atoms[-1][1]) <= max(2, sum(lap["seconds"] for lap in rows) * .01)):
            for index, lap in enumerate(rows):
                lap.update(role="Work" if index % 2 == 0 else "Recovery", rep=index // 2 + 1)
        blocks.append(dict(label=text, laps=rows))
    for index, block in enumerate(blocks):
        stored_roles = {lap.get("role") for lap in block["laps"]}
        if stored_roles in ({"Warm-up"}, {"Cooldown"}):
            block["role"] = next(iter(stored_roles))
            continue
        explicit = re.search(r"\b(warm[ -]?up|cool[ -]?down|WU|CD)\b", block["label"], re.I)
        if explicit:
            block["role"] = "Warm-up" if explicit[1].lower().startswith("w") else "Cooldown"
        elif index == 0 and len(blocks) > 1 and blocks[1]["laps"][0].get("rep") and len(block["laps"]) == 1:
            lap = block["laps"][0]
            pace = expand_time_notation(block["label"])
            sport = re.split(r"\d", block["label"], maxsplit=1)[0].strip().lower()
            next_sport = re.split(r"\d", blocks[1]["label"], maxsplit=1)[0].strip().lower()
            if pace and len(pace) == 1 and pace[0][0] == "1" and sport == next_sport and lap["seconds"] >= 120:
                block["role"] = "Warm-up"
    return blocks


def split_alternative_segments(text):
    """Accept Main's top-level plus notation alongside existing double slashes."""
    return split_main_segments(text, split_hyphens=False)


def zone_durations(text, fallback_zone, stored_seconds, duration_for_text):
    from core.strength import is_pilates, strength_duration_s

    parts = split_alternative_segments(text)
    if any(is_pilates(part) for part in parts):
        output = []
        for part in parts:
            if is_pilates(part):
                seconds = strength_duration_s(part) or duration_for_text(part) or (stored_seconds if len(parts) == 1 else 0)
                if seconds > 0:
                    output.append(("7", seconds))
            else:
                output.extend(zone_durations(part, fallback_zone, 0, duration_for_text))
        return output
    if expand_time_notation(text) and not any(_expand_standard_alternative(part) for part in parts):
        output = []
        for part in parts:
            grouped = []
            for zone,seconds in expand_time_notation(part) or []:
                if grouped and grouped[-1][0]==zone:
                    grouped[-1] = (zone,grouped[-1][1]+seconds)
                else:
                    grouped.append((zone,seconds))
            output.extend(grouped)
        return output
    output = []
    for part in parts or ['']:
        if standard := _expand_standard_alternative(part):
            output.extend(standard)
            continue
        if compact := _compact_pause_loads(part):
            output.extend(compact)
            continue
        match = re.search(r'\bz\s*([1-6])\s*(?:>|-)\s*z?\s*([1-6])\b', part, re.I)
        if match:
            start, end = map(int, match.groups())
            step = 1 if end >= start else -1
            zones = [str(z) for z in range(start, end+step, step)]
        else:
            match = re.search(r'\bz\s*([1-6])\b', part, re.I)
            zones = [match.group(1)] if match else ["1"]
            if not match:
                defaulted = expand_time_notation(f"{part} Z1")
                if defaulted:
                    output.extend(defaulted)
                    continue
        repeated = re.search(r"\b(\d+)\s*(?:x|\*|×)\s*(\d+(?:[.,]\d+)?\s*(?:'|min\b|\"|sec\b|s\b))", part, re.I)
        seconds = (int(repeated.group(1))*duration_for_text(repeated.group(2))
                   if repeated else duration_for_text(part))
        seconds = seconds or (stored_seconds if len(parts) <= 1 else 0)
        if seconds > 0 and all(z in {'1','2','3','4','5','6'} for z in zones):
            output.extend((zone, seconds/len(zones)) for zone in zones)
    return output

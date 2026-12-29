"""Garmin C structure with athlete-configured, measured end-of-rep HR zones."""
from copy import deepcopy
import math
import re
from types import SimpleNamespace
from core.watch_hr import tail_hr


def hr_zone(athlete, value, *, running=False):
    if isinstance(value, bool):
        return None
    try:
        hr = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(hr) or hr <= 0:
        return None
    configured = getattr(athlete, 'zone_hr_bpm', {}) or {}
    # The lap table displays whole beats. Classify that same value for running
    # so fractional end-HR measurements cannot fall between adjacent zones.
    if running:
        hr = math.floor(hr + .5)
    previous, ranges = 0, []
    for zone in range(1, 6):
        text = str(configured.get(str(zone), configured.get(f'Z{zone}', ''))).strip().lower()
        interval = re.fullmatch(r'(\d+)\s*[-–]\s*(\d+)', text)
        ceiling = re.fullmatch(r'(?:max\s*|<=\s*|≤\s*)?(\d+)', text)
        if interval:
            low, high = map(int, interval.groups())
        elif ceiling and previous is not None:
            low, high = previous + 1, int(ceiling.group(1))
        else:
            previous = None  # A missing limit must not supply a later ceiling lower bound.
            continue
        if low <= 0 or high < low:
            previous = None
            continue
        if running and zone == 1:
            # The stored Z1 may be a ceiling or an explicit split range.
            # Z0 starts at the slow end and Z1 begins one beat above its limit.
            raw_limit = str(configured.get("0") or configured.get("Z0") or "").strip().lower()
            limit = re.fullmatch(r"(?:max\s*|<=\s*|≤\s*)?(\d+)", raw_limit)
            z0_range = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", raw_limit)
            if limit:
                z0 = int(limit[1])
            elif z0_range and int(z0_range[1]) <= int(z0_range[2]):
                z0 = int(z0_range[2])
            else:
                z0 = max(1, high - 10) if not raw_limit else None
            if z0 is not None and 0 < z0 < high:
                ranges.append((1, z0, "0"))
                low = z0 + 1
        ranges.append((low, high, str(zone)))
        previous = high
    matches = [zone for low, high, zone in ranges if low <= hr <= high]
    return matches[0] if len(matches) == 1 else None


def rep_hr_zone(athlete, meters, seconds, hr):
    return hr_zone(athlete, hr, running=True) if meters >= 400 or seconds >= 50 else None


def _replace_zone(text, zones):
    from core.watch_ai_structure import representative_zones
    zones = [label[1:] for label in representative_zones('Z'+str(zone) for zone in zones)]
    if not zones:
        return text
    label = 'Z' + zones[0] + ('>Z' + zones[-1] if len(zones) > 1 else '')
    return re.sub(r'\bz[0-5](?:\s*>\s*z?[0-5])?\b', label, text, flags=re.I)


def apply_garmin_d(results, athlete):
    from core.watch_processing import processed_main_reps
    from core.training_text import split_main_segments
    from core.views.calendar import _virtual_segment_from_text
    results = deepcopy(results)
    for session in results:
        for part in session.get('parts') or []:
            # HR Zx describes each displayed lap's measured HR, regardless of
            # whether the training matcher recognized it as a work repetition.
            for rows_key in ('manual', 'auto'):
                for row in part.get(rows_key) or []:
                    row.setdefault('pace_z_pace', row.get('z_pace'))
                    zone = hr_zone(athlete, row.get('hr_tail'), running=True)
                    row['hr_zone'] = 'Z' + zone if zone else None
            original = deepcopy(part.get('watch_loads') or [])
            if not original:
                continue
            loads = part['watch_loads']
            for load in loads:
                load['pace_zone'] = load.get('zone', '')
            fields = dict(part.get('training_fields') or {})
            main = str(fields.get('main') or '')
            for text in split_main_segments(main):
                segment = _virtual_segment_from_text('CORE', text)
                slot = SimpleNamespace(source='watch_c', watch_loads=original,
                                       segments=SimpleNamespace(all=lambda: [segment]))
                if not re.search(r'\bz[0-5]\b', text, re.I):
                    continue
                reps = processed_main_reps(slot)
                zones = []
                consumed = set()
                for rep in reps:
                    m, s = rep['measured_distance_m'], rep['measured_seconds']
                    zone = rep_hr_zone(athlete, m, s, rep.get('hr_tail'))
                    if not zone:
                        from core.views.polar_raw import lap_zone_paces
                        pace_zone = lap_zone_paces(m, s * 1000, athlete)[0]
                        zones.append(pace_zone[1:] if pace_zone in {'Z0','Z1','Z2','Z3','Z4','Z5'} else None)
                        continue
                    zones.append(zone)
                    # Assign the full reconstructed rep (e.g. 1000+1000+rest)
                    # its end-HR zone. Recoveries retain their own measured data.
                    found = False
                    for start in range(len(original)):
                        if start in consumed or original[start].get('segment') != 'CORE':
                            continue
                        meters = seconds = 0
                        for end in range(start, len(original)):
                            if end in consumed or original[end].get('segment') != 'CORE':
                                break
                            meters += float(original[end].get('meters') or 0)
                            seconds += float(original[end].get('seconds') or 0)
                            if abs(meters - m) < .01 and abs(seconds - s) < .01:
                                for index in range(start, end + 1):
                                    loads[index]['zone'] = zone
                                    consumed.add(index)
                                found = True
                                break
                            if meters > m + .01 or seconds > s + .01:
                                break
                        if found:
                            break
                main = main.replace(text, _replace_zone(text, zones), 1)
            fields['main'] = main
            for key, kind in (('wu','WU'), ('cd','CD')):
                block = [load for load in original if load.get('segment') == kind]
                if fields.get(key) and block:
                    zone = rep_hr_zone(athlete, sum(float(l['meters']) for l in block),
                                       sum(float(l['seconds']) for l in block), tail_hr(block))
                    if zone:
                        fields[key] = _replace_zone(fields[key], [zone])
                        for index, load in enumerate(original):
                            if load.get('segment') == kind:
                                loads[index]['zone'] = zone
            part['training_fields'] = fields
            if fields.get('main'):
                part['description'] = f"WU: {fields.get('wu') or 'none'} · Main: {main} · CD: {fields.get('cd') or 'none'}"
            for row, load in zip(part.get('manual') or [], loads):
                if str(load.get('zone')) in {'0','1','2','3','4','5'}:
                    row['z_pace'] = 'Z' + str(load['zone'])
            if part.get('training_alternatives'):
                converted = []
                for alternative in part['training_alternatives']:
                    candidate = {**alternative, 'watch_loads': deepcopy(alternative.get('watch_loads') or original)}
                    converted.append({**apply_garmin_d([{'parts':[candidate]}], athlete)[0]['parts'][0], 'label': alternative['label']})
                part['training_alternatives'] = converted
            part['analysis_note'] = 'D: End HR (last 10%, minimum 15s; Avg HR for reps under 15s) takes precedence at 400 m or 50 s; otherwise pace zones apply. Reconstructed reps use the end window of the complete rep. Missing HR or configured limits keeps the pace zone.'
    return results

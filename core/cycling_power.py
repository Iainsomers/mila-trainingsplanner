"""Normalize cycling measurements. Missing power is distinct from coasting at 0 W."""
from bisect import bisect_left
from datetime import datetime
import math
import re


def watts(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if 0 <= value < 65535 else None


def cycling(label):
    return bool(re.search(r'\b(cycling|biking|bike|bicycle|ebike|mtb|spinning|handcycling|velodrome)\b',
                          str(label).replace('_', ' '), re.I))


def power_fields(source, samples=()):
    result = {}
    if isinstance(source.get('statistics'), dict):
        source = {**source['statistics'], **source}
    for key, aliases, aggregate in (
        ('avg_power', ('avg_power', 'averagePowerInWatts', 'avgPowerInWatts', 'powerAvg', 'avgPower', 'averagePower'),
         lambda values: sum(values) / len(values)),
        ('max_power', ('max_power', 'maxPowerInWatts', 'powerMax', 'maxPower'), max),
    ):
        for name in aliases:
            value = watts(source.get(name))
            if value is not None:
                result[key] = value
                break
        if key not in result and samples:
            result[key] = aggregate(samples)
    return result


def timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value.timestamp() if isinstance(value, datetime) else None


def timed_power(laps, points, summaries=None):
    """Use half-open lap windows so the sample on a boundary counts only once."""
    points = sorted((t, w) for t, w in points if t is not None and w is not None)
    times = [t for t, _ in points]
    for lap in laps:
        start = timestamp(lap.get('start_time'))
        duration = lap.get('clock_time') or lap.get('elapsed_time')
        if start is None or not duration:
            continue
        lo, hi = bisect_left(times, start), bisect_left(times, start + duration)
        lap.update(power_fields((summaries or {}).get(start, lap), [w for _, w in points[lo:hi]]))


def garmin_power(data, item):
    from core.garmin_details import number
    metrics = data['activity_metrics']
    if not cycling(metrics.get('sport')):
        return data
    summaries = {number(row.get('startTimeInSeconds')): row for row in item.get('laps') or []
                 if isinstance(row, dict)}
    points = [(number(row.get('startTimeInSeconds')), watts(row.get('powerInWatts')))
              for row in item.get('samples') or [] if isinstance(row, dict)]
    timed_power(data['laps'], points, summaries)
    metrics.update(power_fields(item.get('summary') or {}))
    if not data['laps'] and not summaries:
        metrics.update(power_fields(metrics, [w for _, w in points if w is not None]))
    return data


def polar_power(exercise, laps, totals_only):
    streams = exercise.get('samples') or {}
    streams = streams.get('samples') if isinstance(streams, dict) else streams
    stream = next((s for s in streams or [] if isinstance(s, dict) and
                   str(s.get('type', s.get('sample_type', s.get('sample-type')))).upper()
                   in ('POWER', 'CYCLING_POWER', 'POWER_IN_WATTS', '4')), {})
    values = stream.get('values', stream.get('data', []))
    if isinstance(values, str):
        values = values.split(',')
    if not isinstance(values, list):
        values = []
    try:
        interval = float(stream['intervalMillis']) if 'intervalMillis' in stream else float(
            stream.get('recording_rate', stream.get('recording-rate', 0))) * 1000
    except (ValueError, TypeError):
        interval = 0
    elapsed = 0
    for lap in laps:
        end = elapsed + round(lap['seconds'] * 1000)
        samples = []
        if interval >= 1 and math.isfinite(interval):
            samples = [w for v in values[math.ceil(elapsed/interval):math.ceil(end/interval)]
                       if (w := watts(v)) is not None]
        lap.update(power_fields(exercise if totals_only else lap, samples))
        elapsed = end


def power_zone(value, ftp):
    if value is None or not ftp:
        return None
    return str(1 + sum(value * 100 > ftp * limit for limit in (55, 75, 90, 105, 120)))


def prepare_ride(part, athlete):
    from core.garmin_d import hr_zone
    laps = part.get('alternative_laps')
    if not laps or not cycling(part.get('alternative_label')):
        return
    ftp = athlete.cycling_ftp
    avg = watts(part.get('avg_power'))
    if len(laps) == 1:
        for key in ('avg_power', 'max_power'):
            if watts(part.get(key)) is not None:
                laps[0].setdefault(key, part[key])
    for lap in laps:
        rate = lap.get('end_hr') or lap.get('average_hr')
        lap['cycling_hr_zone'] = (hr_zone(athlete, round(rate) + athlete.alternative_hr_correction)
                                  if rate and 0 < rate < 300 else None)
        lap['power_zone'] = power_zone(watts(lap.get('avg_power')), ftp)
    complete = all(watts(lap.get('avg_power')) is not None for lap in laps)
    if avg is None and complete:
        durations = [lap.get('power_seconds') or lap['seconds'] for lap in laps]
        avg = sum(lap['avg_power'] * d for lap, d in zip(laps, durations)) / sum(durations)
    part['cycling'] = dict(ftp=ftp, average=avg, power_ready=bool(ftp and complete),
                           hr_ready=all(lap['cycling_hr_zone'] for lap in laps))


def ride_proposal(part, basis):
    from core.alternative import whole_alternative_minutes
    from core.garmin_e import alternative_measured_load
    ride = part.get('cycling')
    if not ride or basis not in ('hr', 'power') or not ride[basis + '_ready']:
        raise ValueError('Check FTP, HR zones and measurements for each lap.')
    key = 'power_zone' if basis == 'power' else 'cycling_hr_zone'
    laps = part['alternative_laps']
    entries = [dict(ids=[i], role='Work', zone=lap[key]) for i, lap in enumerate(laps, 1)]
    zones = [lap[key] for lap in laps]
    label = 'Z' + min(zones)
    if min(zones) != max(zones):
        label += '>Z' + max(zones)
    minutes = whole_alternative_minutes(sum(lap['seconds'] for lap in laps))
    text = f"Cycling {minutes}' {label}"
    load = alternative_measured_load(part, entries, text)
    for lap in load['alt_laps']:
        lap['zone_source'] = basis
        if basis == 'power':
            lap['ftp'] = ride['ftp']
    return {'alt': text}, [load]

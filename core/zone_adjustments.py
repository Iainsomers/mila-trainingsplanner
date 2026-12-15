from datetime import date


ZONES = ("1", "2", "3", "4", "5")


def offsets_for_day(settings, day):
    if not settings or day is None:
        return {}
    start = date.fromisoformat(settings["start"])
    end = date.fromisoformat(settings["end"])
    if not start <= day <= end:
        return {}
    factor = (end - day).days / (end - start).days if settings["taper"] else 1
    return {zone: seconds * factor for zone, seconds in settings["offsets"].items() if seconds}

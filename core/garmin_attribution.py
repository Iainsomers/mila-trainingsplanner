"""Source labels for confirmed Garmin recordings."""


def device_name(value):
    return " ".join(value.split())[:128] if isinstance(value, str) else ""


def garmin_label(model=""):
    model = device_name(model)
    if not model or model.casefold() == "garmin":
        return "Garmin"
    return model if model.casefold().startswith("garmin ") else f"Garmin {model}"


def fit_garmin_label(file_id, coros_label=None):
    if not coros_label and (file_id or {}).get("manufacturer") in (1, "garmin"):
        return garmin_label((file_id or {}).get("product_name") or (file_id or {}).get("field_8"))
    return ""

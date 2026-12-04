"""Helpers for separating independently prescribed Main segments."""

import re


def display_long_durations(text):
    """Round durations over twenty minutes to the nearest whole minute."""
    def format_duration(match):
        minutes = int(match["minutes"])
        seconds = int(match["seconds"])
        if minutes * 60 + seconds <= 1200:
            return match[0]
        return f"{minutes + (seconds >= 30)}{match['prime']}"

    return re.sub(
        r"""(?<![\d:.,])(?P<minutes>[0-9]+)(?P<prime>['′’])\s*(?P<seconds>[0-5]?[0-9])["″”]""",
        format_duration,
        text,
    )


def display_pause_times(text):
    """Show long p/sp durations in minutes and seconds."""
    def format_pause(match):
        seconds = int(match["seconds"])
        if seconds <= 90:
            return match[0]
        minutes, remainder = divmod(seconds, 60)
        duration = f"{minutes}'{remainder:02d}\"" if remainder else f"{minutes}'"
        return match["prefix"] + duration

    return re.sub(
        r'(?P<prefix>\b(?:sp|p)\.?\s*=?\s*)(?P<seconds>[0-9]{1,5})(?:["″]|\s*(?:secs?|seconds?|s))?(?=$|[\s)/;]|,(?!\d))',
        format_pause, str(text or ""), flags=re.IGNORECASE,
    )


def normalize_watch_main_text(text):
    """Use planner separators for Watch summaries.

    Watch summaries may include a pace after every zone and use ``+`` inside
    repeated sets.  The planner's set grammar uses ``-`` between distance
    items and ``//`` between independent Main blocks. Pace is display-only.
    """
    value = str(text or "").strip()
    if not value:
        return value
    value = re.sub(r"(Z[1-6])\s*\(\s*\d{1,3}:\d{2}\s*/?\s*(?:km)?\s*\)", r"\1", value, flags=re.IGNORECASE)
    return " // ".join(re.sub(r"\s*\+\s*", " - ", part) for part in split_main_segments(value))


def split_main_segments(text, *, split_hyphens=True):
    """Split Main text on top-level ``//``, ``+`` or block ``-`` separators.

    A plus, double slash or hyphen inside parentheses belongs to the
    repeated-set expression and is therefore preserved as part of that
    expression.  At the top level a hyphen is a separator only when its right
    side starts a new distance or minutes/repetition expression; this keeps text such as
    ``Z1-Z2`` and time ranges intact.
    """
    value = str(text or "")
    parts = []
    start = 0
    depth = 0
    index = 0

    while index < len(value):
        char = value[index]
        if char == "(":
            depth += 1
            index += 1
            continue
        if char == ")":
            depth = max(0, depth - 1)
            index += 1
            continue

        if depth == 0 and value.startswith("//", index):
            part = value[start:index].strip()
            if part:
                parts.append(part)
            index += 2
            start = index
            continue
        if depth == 0 and char == "+":
            part = value[start:index].strip()
            if part:
                parts.append(part)
            index += 1
            start = index
            continue
        if split_hyphens and depth == 0 and char == "-":
            left = value[start:index].strip()
            right = value[index + 1:].lstrip()
            right_starts_distance = re.match(
                r"(?:\d+\s*[x*×]\s*\(\s*)?(?:\d+\s*[x*×]\s*)?"
                r"\d+(?:[.,]\d+)?\s*(?:(?:km|k|m)\b|['′])",
                right,
                re.IGNORECASE,
            )
            left_has_distance = re.search(
                r"\d+(?:[.,]\d+)?\s*(?:(?:km|k|m)\b|['′])",
                left,
                re.IGNORECASE,
            )
            if left and left_has_distance and right_starts_distance:
                parts.append(left)
                start = index + 1
                index += 1
                continue
        index += 1

    final_part = value[start:].strip()
    if final_part:
        parts.append(final_part)
    return parts

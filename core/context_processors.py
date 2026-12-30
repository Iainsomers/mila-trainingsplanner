from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.utils.text import slugify

from core.models import Athlete, CoachAccess, CoachSettings


def _identity_value(value):
    return "".join(character.lower() for character in (value or "") if character.isalnum())


def _athlete_for_user(user):
    if not user or not user.is_authenticated:
        return None

    candidates = [
        getattr(user, "username", ""),
        getattr(user, "email", ""),
        getattr(user, "first_name", ""),
        getattr(user, "last_name", ""),
        f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}",
    ]
    normalized = {_identity_value(value) for value in candidates if value}
    for athlete in Athlete.objects.select_related("owner", "team").all():
        if _identity_value(athlete.name) in normalized:
            return athlete
    return None


def _active_coach_id(request):
    user = request.user
    if not (user.is_staff or user.is_superuser):
        return user.id

    allowed_ids = {user.id}
    allowed_ids.update(CoachAccess.objects.filter(grantee=user).values_list("owner_id", flat=True))
    raw_id = request.session.get("active_coach_owner_id")
    try:
        raw_id = int(raw_id)
    except (TypeError, ValueError):
        raw_id = user.id
    return raw_id if raw_id in allowed_ids else user.id


def team_branding(request):
    if not getattr(request.user, "is_authenticated", False):
        return {}

    athlete = _athlete_for_user(request.user)
    team = athlete.team if athlete else None
    settings = (
        CoachSettings.objects
        .filter(user_id=athlete.owner_id if athlete else _active_coach_id(request))
        .select_related("team")
        .first()
    )
    if team is None:
        team = settings.team if settings else None

    if team is None:
        return {}

    logo_base = f"core/brand/team-{slugify(team.name)}"
    logo_path = next(
        (
            candidate
            for candidate in (f"{logo_base}.jpg", f"{logo_base}.png")
            if finders.find(candidate) is not None
        ),
        "",
    )
    return {
        "team_branding": {
            "name": team.name,
            "loopland_papendal": bool(settings and settings.loopland_papendal),
            "loopland_style_enabled": bool(team.is_loopland and settings and settings.team and settings.team.is_loopland and settings.loopland_style_enabled),
            "color_1": team.color_1,
            "color_2": team.color_2,
            "logo_url": staticfiles_storage.url(logo_path) if logo_path else "",
        }
    }


def meeting_request_popup(request):
    """Expose undismissed meeting requests to the athlete's main coach."""
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {"new_meeting_requests": []}

    coach_id = _active_coach_id(request)
    settings = CoachSettings.objects.filter(user_id=coach_id).only("meeting_requests_seen_at").first()
    requests = Athlete.objects.filter(owner_id=coach_id, meeting_requested_at__isnull=False)
    if settings and settings.meeting_requests_seen_at:
        requests = requests.filter(meeting_requested_at__gt=settings.meeting_requests_seen_at)
    from core.access import is_coach_tools_only_user
    from core.views.common import _is_coach_user
    return {
        "new_meeting_requests": list(requests.order_by("name").only("name", "meeting_requested_at")),
        "show_missing_schedule_reminder": _is_coach_user(user) and not is_coach_tools_only_user(user),
        "missing_schedule_coach_id": coach_id,
    }

from core.zones import z0_hr_limit
from datetime import date, datetime, time, timedelta
import calendar as py_calendar
import base64
import hashlib
import json
import math
from statistics import mean, pstdev
import os
import re
import secrets
import struct
import unicodedata
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.conf import settings
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.db.models.functions import Lower, Trim
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Max, Prefetch, Q, When
from django.utils.dateparse import parse_time
from django.utils import timezone

from core.access import coach_tools_data_owner, evaluation_visibility_for_request, is_coach_tools_only_user
from core.focus_point_import import (
    FocusPointImportError,
    normalize_athlete_name,
    parse_focus_point_comments_workbook,
)
from core.fit_reader import fit_bytes_from_upload, json_safe_fit_data, parse_fit
from core.models import GarminActivity
from core.garmin_attribution import fit_garmin_label, garmin_label
from core.models import TrainingPlan, Athlete, AthleteActivityEvent, AthleteDailyVital, Group, PlanMembership, CoachAccess, CoachSettings, CoachEvaluationSharing, MatchOverview, MatchAthleteRecord, EvaluationQuestionnaire, EvaluationQuestion, EvaluationResponse, FocusPointComment, AthleteFocusPoint, NewFeature, PlannedChange, PlanLike, TrainingSlot, PlanWeekPhase, UserWish, WishLike, YearPlannerEntry, YearPlannerWhereabout, SavedTrainingTemplate, StandardStrengthProgram, StandardStrengthExercise, RaceEvent, RaceEventDistance, RaceEntry, RaceAttendance, AthleteBasePlanningBlock, AthleteBasePlanningSlot, PolarConnection
from core.parser import parse_segment_text
from core.planner_undo import latest_paste_undo
from core.stats import STATS_VERSION_KEY
from core.wucd import auto_wucd_texts_for_target, create_parsed_wucd_segment
from .common import (
    _parse_iso_date,
    _parse_int,
    _parse_float,
    _clean_int_list,
    _plans_targeting_athlete,
    _ranges_overlap,
    _filter_owned,
    _active_coach_user,
    _coach_view_options,
    _coach_view_owner_ids,
    _set_active_coach_user,
    _active_coach_access_label,
    _live_shared_trainer_plans_for_request,
    _is_coach_user,
)

from core.zones import (
    DEFAULT_ZONE_SPEED_MPS,
    zone_unit_label,
    parse_manual_zones_required,
    zones_form_from_speeds,
)


def _atletiek_nu_profile_url(athlete_id):
    cleaned = re.sub(r"\D+", "", str(athlete_id or ""))
    return f"https://www.atletiek.nu/atleet/profiel/{cleaned}/#records" if cleaned else ""


def _fetch_atletiek_nu_records(athlete_id):
    url = _atletiek_nu_profile_url(athlete_id)
    if not url:
        return {}, "", "No Atletiek.nu athlete id was provided."
    try:
        from tools.atletiek_pr_browser_fetch import fetch_text_with_browser, records_section_from_profile_text
    except Exception as exc:
        return {}, "", f"Atletiek.nu browser fetcher is unavailable: {exc}"
    try:
        page_text = fetch_text_with_browser(url)
    except Exception as exc:
        return {}, url, f"Atletiek.nu fetch failed: {exc}"
    records_text = records_section_from_profile_text(page_text)
    if not records_text:
        return {}, url, "No personal records section found on Atletiek.nu."
    records = _parse_match_athlete_records(records_text)
    if not records:
        return {}, url, "No usable PRs found on Atletiek.nu."
    return records, url, ""


def _parse_pr_time_to_seconds(value: str):
    s = (value or "").strip().replace(";", ":")
    if not s:
        raise ValueError("empty")

    if ":" in s:
        parts = s.split(":")

        if len(parts) == 2:
            mm, ss = parts
            if not mm.isdigit():
                raise ValueError("bad format")
            try:
                minutes = int(mm)
                seconds = float(ss)
            except ValueError:
                raise ValueError("bad format")
            if seconds < 0 or seconds >= 60:
                raise ValueError("bad range")
            total_s = minutes * 60 + seconds
            if total_s <= 0:
                raise ValueError("bad range")
            return total_s

        if len(parts) == 3:
            hh, mm, ss = parts
            if not (hh.isdigit() and mm.isdigit()):
                raise ValueError("bad format")
            try:
                hours = int(hh)
                minutes = int(mm)
                seconds = float(ss)
            except ValueError:
                raise ValueError("bad format")
            if minutes < 0 or minutes >= 60 or seconds < 0 or seconds >= 60:
                raise ValueError("bad range")
            total_s = hours * 3600 + minutes * 60 + seconds
            if total_s <= 0:
                raise ValueError("bad range")
            return total_s

        raise ValueError("bad format")

    dot_parts = s.split(".")

    if len(dot_parts) == 3:
        mm, ss, ms = dot_parts
        if not (mm.isdigit() and ss.isdigit() and ms.isdigit()):
            raise ValueError("bad format")
        minutes = int(mm)
        seconds = int(ss)
        millis = int(ms)
        if seconds < 0 or seconds >= 60:
            raise ValueError("bad range")
        total_s = minutes * 60 + seconds + (millis / (10 ** len(ms)))
        if total_s <= 0:
            raise ValueError("bad range")
        return total_s

    if len(dot_parts) == 2:
        ss, ms = dot_parts
        if not (ss.isdigit() and ms.isdigit()):
            raise ValueError("bad format")
        seconds = int(ss) + (int(ms) / (10 ** len(ms)))
        if seconds <= 0:
            raise ValueError("bad range")
        return seconds

    raise ValueError("bad format")



def _format_pr_seconds(value):
    if value is None:
        return ""
    try:
        total_s = float(value)
    except (TypeError, ValueError):
        return ""
    if total_s <= 0:
        return ""

    hours = int(total_s // 3600)
    minutes = int((total_s % 3600) // 60)
    seconds = total_s - (hours * 3600 + minutes * 60)

    if abs(seconds - round(seconds)) < 1e-9:
        sec_str = f"{int(round(seconds)):02d}"
    else:
        sec_str = f"{seconds:05.2f}".rstrip("0").rstrip(".")
        if seconds < 10:
            sec_str = f"0{sec_str}"

    if hours > 0:
        return f"{hours}:{minutes:02d}:{sec_str}"
    return f"{minutes}:{sec_str}"


def _parse_optional_target_prs(post):
    values = {}
    errors = []
    fields = (
        ("target_pr_600", "target_pr_600_s", "Goal T600"),
        ("target_pr_800", "target_pr_800_s", "Goal T800"),
        ("target_pr_1000", "target_pr_1000_s", "Goal T1000"),
        ("target_pr_1500", "target_pr_1500_s", "Goal T1500"),
        ("target_pr_3000", "target_pr_3000_s", "Goal T3000"),
        ("target_pr_5000", "target_pr_5000_s", "Goal T5000"),
        ("target_pr_10000", "target_pr_10000_s", "Goal T10000"),
        ("target_tm", "target_pr_tm_s", "Goal TM"),
        ("target_thm", "target_pr_thm_s", "Goal THM"),
        ("target_t4", "target_pr_400_s", "Goal T4"),
    )

    for form_key, model_field, label in fields:
        raw = (post.get(form_key) or "").strip()
        if not raw:
            values[model_field] = None
            continue
        try:
            values[model_field] = _parse_pr_time_to_seconds(raw)
        except ValueError:
            values[model_field] = None
            errors.append(f"{label} invalid format.")

    return values, errors



def _plan_week_count(start_date, end_date):
    if not start_date or not end_date:
        return 0
    start_week = start_date - timedelta(days=start_date.weekday())
    end_week = end_date - timedelta(days=end_date.weekday())
    return ((end_week - start_week).days // 7) + 1


def _copy_plan_contents(source_plan, target_plan):
    source_weeks = _plan_week_count(source_plan.start_date, source_plan.end_date)
    target_weeks = _plan_week_count(target_plan.start_date, target_plan.end_date)
    weeks_to_copy = min(source_weeks, target_weeks)

    if weeks_to_copy <= 0:
        return

    source_week0 = source_plan.start_date - timedelta(days=source_plan.start_date.weekday())
    target_week0 = target_plan.start_date - timedelta(days=target_plan.start_date.weekday())

    source_slots = (
        TrainingSlot.objects
        .filter(plan=source_plan, athlete__isnull=True)
        .prefetch_related("segments")
        .order_by("date", "slot_index", "id")
    )

    for source_slot in source_slots:
        week_index = ((source_slot.date - source_week0).days // 7)
        if week_index < 0 or week_index >= weeks_to_copy:
            continue

        target_date = target_week0 + timedelta(days=week_index * 7 + source_slot.date.weekday())
        target_slot, _ = TrainingSlot.objects.get_or_create(
            plan=target_plan,
            athlete=None,
            date=target_date,
            slot_index=source_slot.slot_index,
        )
        target_slot.segments.all().delete()

        for source_seg in source_slot.segments.order_by("order", "id"):
            seg = target_slot.segments.create(
                type=source_seg.type,
                text=source_seg.text or "",
                order=int(source_seg.order or 0),
            )
            seg.photo_ids = list(getattr(source_seg, "photo_ids", []) or [])
            seg.zone = source_seg.zone or ""
            seg.reps = int(source_seg.reps or 1)
            seg.distance_m = source_seg.distance_m if source_seg.distance_m is not None else None
            seg.duration_s = source_seg.duration_s if source_seg.duration_s is not None else None
            seg.norm_distance_m = source_seg.norm_distance_m if source_seg.norm_distance_m is not None else None
            seg.parse_ok = bool(source_seg.parse_ok)
            seg.parse_message = source_seg.parse_message or ""
            seg.special = getattr(source_seg, "special", "") or ""
            if hasattr(seg, "t_type"):
                seg.t_type = getattr(source_seg, "t_type", "") or ""
            if getattr(source_seg, "parsed_at", None):
                seg.parsed_at = source_seg.parsed_at
            seg.save()


    source_phase_map = {
        phase.week_start: (phase.phase or "")
        for phase in PlanWeekPhase.objects.filter(plan=source_plan)
    }

    for week_index in range(weeks_to_copy):
        source_week_start = source_week0 + timedelta(days=week_index * 7)
        target_week_start = target_week0 + timedelta(days=week_index * 7)
        source_phase_value = source_phase_map.get(source_week_start, None)

        if source_phase_value is None:
            continue

        PlanWeekPhase.objects.update_or_create(
            plan=target_plan,
            week_start=target_week_start,
            defaults={"phase": source_phase_value},
        )


def _identity_value(value):
    return "".join(ch.lower() for ch in (value or "") if ch.isalnum())


def _athlete_for_user(user):
    if not user or not user.is_authenticated:
        return None

    athlete_fields = {field.name for field in Athlete._meta.get_fields()}
    if "user" in athlete_fields:
        athlete = Athlete.objects.filter(user=user).first()
        if athlete:
            return athlete

    candidates = []
    for value in (
        getattr(user, "username", ""),
        getattr(user, "email", ""),
        getattr(user, "first_name", ""),
        getattr(user, "last_name", ""),
        f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}",
    ):
        normalized = _identity_value(value)
        if normalized:
            candidates.append(normalized)

    if not candidates:
        return None

    for athlete in Athlete.objects.select_related("owner").order_by("owner_id", "name", "id"):
        athlete_name = _identity_value(getattr(athlete, "name", ""))
        if athlete_name and athlete_name in candidates:
            return athlete

    return None


def _user_for_athlete(athlete):
    if not athlete:
        return None

    athlete_fields = {field.name for field in Athlete._meta.get_fields()}
    if "user" in athlete_fields and getattr(athlete, "user_id", None):
        return athlete.user

    athlete_name = _identity_value(getattr(athlete, "name", ""))
    if not athlete_name:
        return None

    UserModel = get_user_model()
    for user in UserModel.objects.order_by("id"):
        candidates = []
        for value in (
            getattr(user, "username", ""),
            getattr(user, "email", ""),
            getattr(user, "first_name", ""),
            getattr(user, "last_name", ""),
            f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}",
        ):
            normalized = _identity_value(value)
            if normalized:
                candidates.append(normalized)
        if athlete_name in candidates:
            return user
    return None


def _polar_targets_for_user(user):
    if user.is_staff or user.is_superuser:
        athletes = list(_filter_owned(Athlete.objects.order_by("name"), user))
        targets = []
        seen_user_ids = set()
        for athlete in athletes:
            athlete_user = _user_for_athlete(athlete)
            connection = PolarConnection.objects.filter(user=athlete_user).first() if athlete_user else None
            if athlete_user:
                seen_user_ids.add(athlete_user.id)
            targets.append({
                "key": f"athlete:{athlete.id}",
                "label": athlete.name,
                "athlete": athlete,
                "user": athlete_user,
                "connection": connection,
                "connected": bool(connection and connection.access_token),
            })
        for connection in PolarConnection.objects.select_related("user").exclude(user_id__in=seen_user_ids).order_by("user__username", "id"):
            if not connection.access_token:
                continue
            label = connection.user.get_full_name() or connection.user.username
            targets.append({
                "key": f"user:{connection.user_id}",
                "label": f"{label} (Polar user)",
                "athlete": None,
                "user": connection.user,
                "connection": connection,
                "connected": True,
            })
        return targets

    athlete = _athlete_for_user(user)
    label = athlete.name if athlete else (user.get_full_name() or user.username)
    return [{
        "key": "self",
        "label": label,
        "athlete": athlete,
        "user": user,
        "connection": PolarConnection.objects.filter(user=user).first(),
        "connected": bool(PolarConnection.objects.filter(user=user, access_token__gt="").exists()),
    }]


def _polar_access_allowed(request, athlete=None):
    """Coaches retain Polar access; athlete accounts need coach permission."""
    if _is_coach_user(request.user):
        return True
    athlete = athlete or _athlete_for_user(request.user)
    return not athlete or bool(getattr(athlete, "polar_enabled", False))


def _selected_polar_target(request):
    targets = _polar_targets_for_user(request.user)
    requested_key = (request.GET.get("polar_target") or request.POST.get("polar_target") or request.session.get("polar_target") or "").strip()
    keys = {target["key"] for target in targets}
    if requested_key not in keys:
        requested_key = "self" if "self" in keys else (targets[0]["key"] if targets else "")
    if requested_key:
        request.session["polar_target"] = requested_key
        request.session.modified = True
    for target in targets:
        if target["key"] == requested_key:
            return target, targets
    return None, targets


def _polar_connection_for_athlete_request(request, athlete_id):
    athlete = None
    athlete_id_str = str(athlete_id or "").strip()
    if athlete_id_str.isdigit():
        if request.user.is_staff or request.user.is_superuser:
            athlete = _filter_owned(Athlete.objects.all(), request).filter(id=int(athlete_id_str)).first()
        else:
            own_athlete = _athlete_for_user(request.user)
            if own_athlete and own_athlete.id == int(athlete_id_str):
                athlete = own_athlete
    if not athlete:
        return None, None

    athlete_user = _user_for_athlete(athlete)
    if not athlete_user:
        return athlete, None
    return athlete, PolarConnection.objects.filter(user=athlete_user).first()


def _polar_duration_seconds(value):
    text = str(value or "").strip().upper()
    match = re.fullmatch(r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?", text)
    if not match:
        return None
    hours = float(match.group(1) or 0)
    minutes = float(match.group(2) or 0)
    seconds = float(match.group(3) or 0)
    return int(round((hours * 3600) + (minutes * 60) + seconds))


def _format_seconds_hms(seconds):
    if seconds is None:
        return ""
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_pace(seconds, distance_m=1000.0):
    if not seconds or not distance_m:
        return ""
    pace_seconds = float(seconds) * (1000.0 / float(distance_m))
    minutes = int(pace_seconds // 60)
    secs = int(round(pace_seconds % 60))
    if secs == 60:
        minutes += 1
        secs = 0
    return f"{minutes}:{secs:02d}/km"


@login_required
@require_http_methods(["GET", "POST"])
def dashboard_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    is_trainer_user = bool(request.user.is_staff or request.user.is_superuser)
    coach_tools_only = is_coach_tools_only_user(request.user)

    # Installed mobile apps (notably existing iOS home-screen shortcuts) may
    # keep opening the root URL even after the manifest start_url changes.
    # Treat a direct root launch as app start, while preserving intentional
    # in-app navigation to the Dashboard through its same-origin referrer.
    if request.method == "GET" and is_athlete_user and athlete.start_on_ayc and not request.GET.get("oura"):
        referrer = request.META.get("HTTP_REFERER", "")
        if not referrer or urlsplit(referrer).netloc != request.get_host():
            return redirect("athlete_year_calendar")

    if request.method == "POST" and is_trainer_user and not coach_tools_only:
        _set_active_coach_user(request, request.POST.get("coach_view_owner"))
        return redirect("dashboard")

    if request.method == 'GET' and not coach_tools_only and request.GET.get('section') not in {'under_dev','hardware'} and not request.GET.get('oura'):
        return redirect('planning_overview')

    active_coach = _active_coach_user(request) if is_trainer_user else request.user
    evaluation_owner = athlete.owner if is_athlete_user else active_coach
    evaluation_settings = CoachSettings.objects.filter(user=evaluation_owner).first()
    dashboard_team = athlete.team if is_athlete_user else None
    if dashboard_team is None:
        dashboard_owner = athlete.owner if is_athlete_user else active_coach
        dashboard_settings = (
            CoachSettings.objects
            .filter(user=dashboard_owner)
            .select_related("team")
            .first()
        )
        dashboard_team = dashboard_settings.team if dashboard_settings else None
    is_llg_team = bool(dashboard_team and dashboard_team.name.casefold() == "llg")
    garmin_upload_athlete_count = 0
    if is_athlete_user:
        garmin_upload_athlete_count = int(bool(getattr(athlete, "garmin_fit_upload_enabled", False)))
    elif is_trainer_user and not coach_tools_only:
        garmin_upload_athlete_count = _filter_owned(
            Athlete.objects.filter(garmin_fit_upload_enabled=True), request
        ).count()

    oura_connection = None
    oura_connection_enabled = False
    oura_preview_available = False
    if is_athlete_user:
        from core.models import OuraConnection
        oura_connection_enabled = bool(getattr(athlete, "oura_connection_enabled", False))
        oura_connection = OuraConnection.objects.filter(athlete=athlete).first()
    elif is_trainer_user and not coach_tools_only:
        oura_preview_available = _filter_owned(
            Athlete.objects.filter(oura_connection_enabled=True, oura_connection__isnull=False), request
        ).exists()

    from core.views.garmin import configured as garmin_configured, ai_allowed as garmin_ai_allowed, fit_ai_allowed
    from core.models import GarminConnection
    garmin_connection = GarminConnection.objects.filter(athlete=athlete).first() if is_athlete_user else None

    under_dev_enabled = bool(evaluation_settings and evaluation_settings.under_dev_enabled)
    section = request.GET.get('section')
    template = "core/dashboard.html"
    if is_trainer_user and not coach_tools_only and under_dev_enabled:
        if section == 'hardware':
            template = "core/hardware_access.html"
        elif section == 'under_dev':
            template = "core/under_dev.html"
    return render(request, template, {
        "is_athlete_user": is_athlete_user,
        "is_trainer_user": is_trainer_user,
        "current_athlete": athlete,
        "coach_view_options": _coach_view_options(request.user),
        "active_coach": active_coach,
        "active_coach_access_label": _active_coach_access_label(request) if is_trainer_user else "own",
        "coach_tools_only": coach_tools_only,
        "evaluations_enabled": getattr(evaluation_settings, "evaluations_enabled", True),
        "under_dev_enabled": under_dev_enabled,
        "is_product_admin": _is_product_admin(request.user),
        "is_llg_team": is_llg_team,
        "garmin_upload_athlete_count": garmin_upload_athlete_count,
        "garmin_connection_enabled": bool(is_athlete_user and athlete.garmin_connection_enabled),
        "garmin_tile_visible": bool(is_athlete_user and (athlete.garmin_connection_enabled or athlete.garmin_ai_withdrawn_at)),
        "garmin_ai_allowed": garmin_ai_allowed(athlete) if is_athlete_user else False,
        "garmin_connection": garmin_connection,
        "garmin_configured": garmin_configured(),
        "garmin_status": request.GET.get("garmin", ""),
        "oura_connection": oura_connection,
        "oura_connection_enabled": oura_connection_enabled,
        "oura_preview_available": oura_preview_available,
        "polar_enabled": bool(is_athlete_user and getattr(athlete, "polar_enabled", False)),
        "coros_connection_enabled": bool(is_athlete_user and athlete.coros_connection_enabled),
        "fit_ai_allowed": fit_ai_allowed(athlete) if is_athlete_user else False,
        "mysasy_connection_enabled": bool(is_athlete_user and athlete.mysasy_connection_enabled),
        "oura_configured": bool(settings.OURA_CLIENT_ID and settings.OURA_CLIENT_SECRET and settings.OURA_REDIRECT_URI),
        "oura_status": request.GET.get("oura", ""),
    })


@login_required
@require_http_methods(["GET", "POST"])
def garmin_uploads_view(request):
    """Store and preview Garmin FIT data for an enabled athlete.

    The upload is stored per athlete but deliberately does not create a
    training slot. Model C can consume the normalized FIT information later
    without changing Polar Model B or the planner.
    """
    athlete_user = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete_user and not request.user.is_staff and not request.user.is_superuser)
    if is_athlete_user and not getattr(athlete_user, "garmin_fit_upload_enabled", False):
        return redirect("dashboard")
    if is_coach_tools_only_user(request.user):
        return redirect("dashboard")
    if is_athlete_user:
        athletes = [athlete_user]
    else:
        athletes = list(
            _filter_owned(
                Athlete.objects.filter(garmin_fit_upload_enabled=True), request
            ).order_by(Lower("name"), "id")
        )
    athlete_by_id = {item.id: item for item in athletes}
    selected_raw = (request.POST.get("athlete_id") or request.GET.get("athlete") or "").strip()
    selected_athlete = athlete_by_id.get(int(selected_raw)) if selected_raw.isdigit() else None
    if selected_athlete is None and len(athletes) == 1:
        selected_athlete = athletes[0]
    preview = None
    error = ""
    save_notice = ""
    if request.method == "POST":
        if not is_athlete_user and _active_coach_access_label(request) == "view":
            return HttpResponseForbidden("View-only coach access cannot upload files.")
        if request.POST.get('action') == 'fit_ai_consent':
            if not is_athlete_user or selected_athlete != athlete_user:
                return HttpResponseForbidden("Only the athlete can change AI permission.")
            from core.views.garmin import CONSENT_VERSION
            now = timezone.now()
            if request.POST.get('consent_fit_ai') == 'on':
                selected_athlete.fit_ai_consent_at = now
                selected_athlete.fit_ai_consent_version = CONSENT_VERSION
                selected_athlete.fit_ai_withdrawn_at = None
            else:
                selected_athlete.fit_ai_withdrawn_at = now
            selected_athlete.save(update_fields=['fit_ai_consent_at','fit_ai_consent_version','fit_ai_withdrawn_at'])
            return redirect(reverse('garmin_uploads') + '?athlete=' + str(selected_athlete.pk))
        uploaded = request.FILES.get("fit_file")
        if selected_athlete is None:
            error = "Choose an athlete first."
        elif uploaded is None:
            error = "Choose a Garmin .fit file."
        elif not uploaded.name.lower().endswith((".fit", ".zip")):
            error = "Only .fit files or Garmin .zip exports are supported."
        elif uploaded.size > 12 * 1024 * 1024:
            error = "The FIT file is too large (maximum 12 MB)."
        else:
            try:
                uploaded_data = uploaded.read()
                fit_name, fit_raw = fit_bytes_from_upload(uploaded.name, uploaded_data)
                preview = parse_fit(fit_raw)
                preview["file_name"] = fit_name
                preview["human"]["file_name"] = fit_name
                parsed_data = json_safe_fit_data(preview)
                activity_start = preview["human"].get("activity_start")
                activity_hash = hashlib.sha256(uploaded_data).hexdigest()
                activity, created = GarminActivity.objects.get_or_create(
                    athlete=selected_athlete,
                    file_hash=activity_hash,
                    defaults={
                        "activity_start": activity_start,
                        "original_filename": uploaded.name[:255],
                        "raw_file": uploaded_data,
                        "parsed_data": parsed_data,
                    },
                )
                preview["saved_activity_id"] = activity.id
                save_notice = "Activity saved." if created else "This file was already saved for this athlete."
            except (ValueError, OSError, struct.error) as exc:
                error = str(exc) or "The FIT file could not be read."
    saved_activities = list(
        GarminActivity.objects.filter(athlete=selected_athlete).only(
            "id", "activity_start", "original_filename", "parsed_data", "uploaded_at"
        )[:100]
    ) if selected_athlete else []
    for activity in saved_activities:
        parsed = activity.parsed_data or {}
        activity.garmin_attribution = fit_garmin_label(parsed.get("file_id"), parsed.get("coros_mcp_label"))
    from core.views.garmin import fit_ai_allowed
    return render(request, "core/garmin_uploads.html", {
        "preview_attribution": fit_garmin_label(preview.get("file_id")) if preview else "",
        "can_change_fit_ai": is_athlete_user,
        "fit_ai_allowed": fit_ai_allowed(selected_athlete),
        "athletes": athletes,
        "selected_athlete": selected_athlete,
        "preview": preview,
        "error": error,
        "save_notice": save_notice,
        "saved_activities": saved_activities,
    })


@login_required
@require_GET
def garmin_upload_download_view(request, activity_id):
    """Return the original upload, with the same athlete access as uploads."""
    from django.http import Http404
    from django.utils.http import content_disposition_header
    athlete_user = _athlete_for_user(request.user)
    if is_coach_tools_only_user(request.user):
        raise Http404
    if athlete_user and not request.user.is_staff and not request.user.is_superuser:
        athletes = Athlete.objects.filter(pk=athlete_user.pk,garmin_fit_upload_enabled=True)
    elif _is_coach_user(request.user):
        athletes = _filter_owned(Athlete.objects.filter(garmin_fit_upload_enabled=True),request)
    else:
        raise Http404
    activity = get_object_or_404(GarminActivity.objects.filter(athlete__in=athletes),pk=activity_id)
    if not activity.raw_file:
        raise Http404
    filename = str(activity.original_filename or 'activity.fit').replace('\\','/').rsplit('/',1)[-1]
    response = HttpResponse(bytes(activity.raw_file),content_type='application/octet-stream')
    response['Content-Disposition'] = content_disposition_header(True,filename)
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def _is_product_admin(user):
    return bool(user.is_authenticated and user.username.casefold() == "admin")


@login_required
@require_http_methods(["GET", "POST"])
def new_plans_wishes_view(request):
    is_admin = _is_product_admin(request.user)

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "add_wish":
            title = request.POST.get("title", "").strip()
            description = request.POST.get("description", "").strip()
            active_wish_count = UserWish.objects.filter(
                author=request.user,
                status=UserWish.STATUS_ACTIVE,
            ).count()
            if not title:
                return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
                    request.user,
                    is_admin,
                    error="Please add a title for your wish.",
                ))
            if active_wish_count >= 3:
                return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
                    request.user,
                    is_admin,
                    error="You can have up to 3 active wishes.",
                ))
            UserWish.objects.create(author=request.user, title=title, description=description)
            return redirect("new_plans_wishes")

        if action == "toggle_like":
            wish = get_object_or_404(UserWish, id=request.POST.get("wish_id"), status=UserWish.STATUS_ACTIVE)
            if wish.author_id != request.user.id:
                like, created = WishLike.objects.get_or_create(wish=wish, user=request.user)
                if not created:
                    like.delete()
            return redirect("new_plans_wishes")

        if action == "toggle_plan_like":
            plan = get_object_or_404(PlannedChange, id=request.POST.get("plan_id"))
            like, created = PlanLike.objects.get_or_create(plan=plan, user=request.user)
            if not created:
                like.delete()
            return redirect("new_plans_wishes")

        if action == "update_wish":
            wish = get_object_or_404(
                UserWish,
                id=request.POST.get("wish_id"),
                status=UserWish.STATUS_ACTIVE,
            )
            if wish.author_id != request.user.id and not is_admin:
                return HttpResponseForbidden("You can only edit your own wishes.")
            title = request.POST.get("title", "").strip()
            if not title:
                return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
                    request.user,
                    is_admin,
                    error="Please add a title for your wish.",
                    edit_wish=wish,
                ))
            wish.title = title
            wish.description = request.POST.get("description", "").strip()
            wish.save(update_fields=["title", "description", "updated_at"])
            return redirect("new_plans_wishes")

        if not is_admin:
            return HttpResponseForbidden("Only the admin account can manage new features and plans.")

        if action == "add_feature":
            title = request.POST.get("title", "").strip()
            if title:
                NewFeature.objects.create(
                    title=title,
                    description=request.POST.get("description", "").strip(),
                )
            return redirect("new_plans_wishes")

        if action == "add_plan":
            source_wish = None
            source_wish_id = request.POST.get("source_wish")
            if source_wish_id:
                source_wish = get_object_or_404(
                    UserWish,
                    id=source_wish_id,
                    status=UserWish.STATUS_ACTIVE,
                )
                title = source_wish.title
                description = source_wish.description
            else:
                title = request.POST.get("title", "").strip()
                description = request.POST.get("description", "").strip()

            if not title:
                return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
                    request.user,
                    is_admin,
                    error="Add a plan title or choose a wish.",
                ))

            urgency = request.POST.get("urgency", PlannedChange.URGENCY_NONE)
            valid_urgencies = {value for value, _label in PlannedChange.URGENCY_CHOICES}
            if urgency not in valid_urgencies:
                urgency = PlannedChange.URGENCY_NONE
            with transaction.atomic():
                PlannedChange.objects.create(
                    title=title,
                    description=description,
                    urgency=urgency,
                    source_wish=source_wish,
                )
                if source_wish:
                    source_wish.status = UserWish.STATUS_PLANNED
                    source_wish.save(update_fields=["status", "updated_at"])
            return redirect("new_plans_wishes")

        if action == "cancel_wish":
            wish = get_object_or_404(UserWish, id=request.POST.get("wish_id"), status=UserWish.STATUS_ACTIVE)
            wish.status = UserWish.STATUS_CANCELLED
            wish.save(update_fields=["status", "updated_at"])
            return redirect("new_plans_wishes")

        if action == "delete_plan":
            plan = get_object_or_404(PlannedChange.objects.select_related("source_wish"), id=request.POST.get("plan_id"))
            plan.delete()
            return redirect("new_plans_wishes")

        if action == "update_plan":
            plan = get_object_or_404(PlannedChange, id=request.POST.get("plan_id"))
            title = request.POST.get("title", "").strip()
            if not title:
                return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
                    request.user,
                    is_admin,
                    error="A plan title is required.",
                    edit_plan=plan,
                ))
            urgency = request.POST.get("urgency", PlannedChange.URGENCY_NONE)
            valid_urgencies = {value for value, _label in PlannedChange.URGENCY_CHOICES}
            if urgency not in valid_urgencies:
                urgency = PlannedChange.URGENCY_NONE
            plan.title = title
            plan.description = request.POST.get("description", "").strip()
            plan.urgency = urgency
            plan.save(update_fields=["title", "description", "urgency"])
            return redirect("new_plans_wishes")

        return HttpResponseForbidden("Unknown action.")

    edit_plan = None
    edit_wish = None
    if is_admin and str(request.GET.get("edit", "")).isdigit():
        edit_plan = PlannedChange.objects.filter(id=int(request.GET["edit"])).first()
    if str(request.GET.get("edit_wish", "")).isdigit():
        edit_wish = UserWish.objects.filter(
            id=int(request.GET["edit_wish"]),
            status=UserWish.STATUS_ACTIVE,
        ).first()
        if edit_wish and edit_wish.author_id != request.user.id and not is_admin:
            edit_wish = None
    return render(request, "core/new_plans_wishes.html", _new_plans_wishes_context(
        request.user,
        is_admin,
        edit_plan=edit_plan,
        edit_wish=edit_wish,
    ))


def _new_plans_wishes_context(user, is_admin, error="", edit_plan=None, edit_wish=None):
    active_wishes = UserWish.objects.filter(status=UserWish.STATUS_ACTIVE).select_related("author").prefetch_related("likes__user")
    planned_changes = (
        PlannedChange.objects
        .all()
        .select_related("source_wish")
        .prefetch_related("likes__user")
        .annotate(
            urgency_order=Case(
                When(urgency=PlannedChange.URGENCY_GOLD, then=0),
                When(urgency=PlannedChange.URGENCY_SILVER, then=1),
                When(urgency=PlannedChange.URGENCY_BRONZE, then=2),
                default=3,
                output_field=IntegerField(),
            ),
        )
        .order_by("urgency_order", "created_at", "id")
    )
    recent_feature_count = NewFeature.objects.filter(
        created_at__gte=timezone.now() - timedelta(days=14),
    ).count()
    recent_features = NewFeature.objects.filter(
        created_at__gte=timezone.now() - timedelta(days=14),
    )
    return {
        "new_features": NewFeature.objects.all(),
        "recent_features": recent_features,
        "planned_changes": planned_changes,
        "active_wishes": active_wishes,
        "active_wish_count": active_wishes.filter(author=user).count(),
        "recent_feature_count": recent_feature_count,
        "plan_count": planned_changes.count(),
        "wish_total_count": active_wishes.count(),
        "liked_wish_ids": set(WishLike.objects.filter(user=user, wish__status=UserWish.STATUS_ACTIVE).values_list("wish_id", flat=True)),
        "liked_plan_ids": set(PlanLike.objects.filter(user=user).values_list("plan_id", flat=True)),
        "is_product_admin": is_admin,
        "error": error,
        "edit_plan": edit_plan,
        "edit_wish": edit_wish,
        "urgency_choices": PlannedChange.URGENCY_CHOICES,
    }


@login_required
@require_GET
def track_timer_view(request):
    return render(request, "core/track_timer.html", {
        "distances": list(range(100, 1700, 100)),
    })


@login_required
@require_GET
def coach_tools_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")

    return render(request, "core/coach_tools.html")


def _evaluation_coach_feedback_enabled(questionnaire):
    def normalized(value):
        value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
        return re.sub(r"[^a-z0-9]", "", value)
    owner = questionnaire.owner
    return (
        "honorehoedt" in {normalized(owner.username), normalized(owner.get_full_name())}
        and normalized(questionnaire.title) == "evaluatieseizoen20252026"
    )


def _evaluation_matrix_display_rows(question):
    """Add named rows without changing any existing positional storage keys."""
    rows = list(enumerate(question.matrix_rows))
    if not _evaluation_coach_feedback_enabled(question.questionnaire) or "verbeterpunten" not in question.text.lower():
        return rows
    def normalized(label):
        return re.sub(r"[^a-z0-9]", "", label.lower())
    labels = {normalized(label) for _, label in rows}
    if "algemeen" not in labels:
        rows.insert(0, ("extra_algemeen", "Algemeen"))
    for position, (_, label) in enumerate(rows):
        if "z45" in normalized(label):
            additions = [(key, label) for key, label in (
                ("extra_atletische_vorming", "Atletische vorming"),
                ("extra_kracht", "Kracht"),
            ) if normalized(label) not in labels]
            rows[position + 1:position + 1] = additions
            break
    return rows


@login_required
@require_http_methods(["GET", "POST"])
def evaluations_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_coach_tools_only_user(request.user):
        return redirect("dashboard")

    evaluation_owner = athlete.owner if is_athlete_user else _active_coach_user(request)
    evaluation_settings = CoachSettings.objects.filter(user=evaluation_owner).first()
    if evaluation_settings is not None and not evaluation_settings.evaluations_enabled:
        return redirect("dashboard")

    if is_athlete_user:
        questionnaires = list(
            EvaluationQuestionnaire.objects
            .filter(owner=athlete.owner, is_active=True)
            .filter(
                Q(available_to_all=True)
                | Q(available_to_athletes=athlete)
                | Q(available_to_groups__athletes=athlete)
            )
            .prefetch_related("questions")
            .distinct()
            .order_by("title", "id")
        )
        responses = {
            response.questionnaire_id: response
            for response in EvaluationResponse.objects.filter(
                athlete=athlete,
                questionnaire__in=questionnaires,
            )
        }
        rows = [
            {"questionnaire": questionnaire, "response": responses.get(questionnaire.id)}
            for questionnaire in questionnaires
        ]
        return render(request, "core/evaluations.html", {
            "is_athlete_user": True,
            "rows": rows,
            "current_athlete": athlete,
        })

    owner = _active_coach_user(request)
    can_edit = _active_coach_access_label(request) != "view"
    show_new = (request.GET.get("new") or "") == "1"
    copy_id = (request.GET.get("copy") or "").strip()
    edit_id = (request.GET.get("edit") or "").strip()
    copy_source = None
    edit_questionnaire = None
    form_error = ""
    form_data = request.POST if request.method == "POST" else None
    copy_owner_ids = {request.user.id}
    copy_owner_ids.update(
        CoachAccess.objects.filter(grantee=request.user, can_edit=True)
        .values_list("owner_id", flat=True)
    )
    copy_sources = list(
        EvaluationQuestionnaire.objects.filter(owner_id__in=copy_owner_ids)
        .select_related("owner")
        .prefetch_related("questions")
        .order_by("owner__username", "title", "id")
    )
    if request.method == "POST":
        if not can_edit:
            return HttpResponse("Forbidden", status=403)
        delete_id = (request.POST.get("delete_questionnaire") or "").strip()
        if delete_id.isdigit():
            questionnaire = get_object_or_404(EvaluationQuestionnaire, id=delete_id, owner=owner)
            questionnaire.delete()
            return redirect("evaluations")
        update_id = (request.POST.get("update_questionnaire") or "").strip()
        if update_id.isdigit():
            edit_id = update_id
            edit_questionnaire = get_object_or_404(EvaluationQuestionnaire, id=update_id, owner=owner)
            audience_mode = request.POST.get("audience_mode", "all")
            selected_athlete_ids = request.POST.getlist("available_athletes")
            target_athletes = Athlete.objects.filter(owner=owner, id__in=selected_athlete_ids)
            valid_selection = (
                audience_mode == "all"
                or (
                    audience_mode == "selected"
                    and target_athletes.exists()
                    and target_athletes.count() == len(set(selected_athlete_ids))
                )
            )
            title = (request.POST.get("title") or "").strip()
            if not valid_selection:
                form_error = "Choose at least one athlete from this coach."
                show_new = False
            elif not title:
                form_error = "Enter a title for this questionnaire."
                show_new = False
            else:
                edit_questionnaire.title = title
                edit_questionnaire.is_active = bool(request.POST.get("is_active"))
                edit_questionnaire.available_to_all = audience_mode == "all"
                edit_questionnaire.save(update_fields=["title", "is_active", "available_to_all", "updated_at"])
                if audience_mode == "selected":
                    edit_questionnaire.available_to_athletes.set(target_athletes)
                else:
                    edit_questionnaire.available_to_athletes.clear()
                edit_questionnaire.available_to_groups.clear()
                return redirect("evaluations")
        if not update_id.isdigit():
            title = (request.POST.get("title") or "").strip()
            description = (request.POST.get("description") or "").strip()
            questions_text = (request.POST.get("questions") or "").strip()
            matrix_titles = request.POST.getlist("matrix_title")
            matrix_columns = request.POST.getlist("matrix_columns")
            matrix_rows = request.POST.getlist("matrix_rows")
            is_active = bool(request.POST.get("is_active"))
            audience_mode = request.POST.get("audience_mode", "all")
            selected_athlete_ids = request.POST.getlist("available_athletes")
            text_questions = [line.strip() for line in questions_text.splitlines() if line.strip()]
            matrix_questions = []
            for matrix_title, columns_text, rows_text in zip(matrix_titles, matrix_columns, matrix_rows):
                columns = [line.strip() for line in columns_text.splitlines() if line.strip()]
                rows = [line.strip() for line in rows_text.splitlines() if line.strip()]
                if matrix_title.strip() and columns and rows:
                    matrix_questions.append((matrix_title.strip(), columns, rows))
            target_athletes = Athlete.objects.filter(owner=owner, id__in=selected_athlete_ids)
            valid_selection = (
                audience_mode == "all"
                or (
                    audience_mode == "selected"
                    and target_athletes.exists()
                    and target_athletes.count() == len(set(selected_athlete_ids))
                )
            )
            if not valid_selection:
                form_error = "Choose at least one athlete from this coach."
                show_new = True
            elif title and (text_questions or matrix_questions):
                questionnaire = EvaluationQuestionnaire.objects.create(
                    owner=owner,
                    title=title,
                    description=description,
                    is_active=is_active,
                    available_to_all=(audience_mode == "all"),
                )
                if audience_mode == "selected":
                    questionnaire.available_to_athletes.set(target_athletes)
                questions_to_create = [
                    EvaluationQuestion(
                        questionnaire=questionnaire,
                        text=text,
                        order=index,
                        required=False,
                    )
                    for index, text in enumerate(text_questions, start=1)
                ]
                next_order = len(questions_to_create) + 1
                questions_to_create.extend(
                    EvaluationQuestion(
                        questionnaire=questionnaire,
                        text=matrix_title,
                        order=next_order + index,
                        required=False,
                        question_type=EvaluationQuestion.TYPE_MATRIX,
                        matrix_columns=columns,
                        matrix_rows=rows,
                    )
                    for index, (matrix_title, columns, rows) in enumerate(matrix_questions)
                )
                EvaluationQuestion.objects.bulk_create(questions_to_create)
                return redirect("evaluations")

    questionnaires = list(
        EvaluationQuestionnaire.objects
        .filter(owner=owner)
        .prefetch_related("questions")
        .order_by("-updated_at", "-id")
    )
    if edit_id.isdigit():
        edit_questionnaire = next((q for q in questionnaires if q.id == int(edit_id)), None)
    if edit_questionnaire:
        selected_athlete_ids = set(edit_questionnaire.available_to_athletes.values_list("id", flat=True))
        selected_athlete_ids.update(
            edit_questionnaire.available_to_groups.filter(owner=owner)
            .values_list("athletes__id", flat=True)
        )
        selected_athlete_ids.discard(None)
    else:
        selected_athlete_ids = set()
    audience_athletes = list(Athlete.objects.filter(owner=owner).order_by("name"))
    for listed_athlete in audience_athletes:
        listed_athlete.is_selected = listed_athlete.id in selected_athlete_ids
    if copy_id.isdigit():
        copy_source = next((q for q in copy_sources if q.id == int(copy_id)), None)
        show_new = bool(copy_source)

    responses = list(
        EvaluationResponse.objects
        .filter(questionnaire__owner=owner)
        .select_related("questionnaire__owner", "athlete")
        .prefetch_related("questionnaire__questions")
        .order_by("-submitted_at", "athlete__name")
    )
    response_counts = {}
    for response in responses:
        response_counts[response.questionnaire_id] = response_counts.get(response.questionnaire_id, 0) + 1
    for response in responses:
        response.answer_rows = []
        response.coach_feedback_enabled = _evaluation_coach_feedback_enabled(response.questionnaire)
        feedback = response.coach_feedback or {}
        for question in response.questionnaire.questions.all():
            answer = (response.answers or {}).get(str(question.id), "")
            question_key = str(question.id)
            notes = feedback.get(question_key, {})
            row = {"question": question, "answer": answer, "feedback_key": question_key,
                   "coach_comment": notes.get("coach_comment", ""), "plan": notes.get("plan", "")}
            if question.question_type == EvaluationQuestion.TYPE_MATRIX:
                answer = answer if isinstance(answer, dict) else {}
                row["matrix_rows"] = [
                    {
                        "label": label,
                        "cells": [answer.get(f"{row_index}:{column_index}", "") for column_index, _ in enumerate(question.matrix_columns)],
                        "feedback_key": f"{question.id}:{row_index}",
                        "coach_comment": feedback.get(f"{question.id}:{row_index}", {}).get("coach_comment", ""),
                        "plan": feedback.get(f"{question.id}:{row_index}", {}).get("plan", ""),
                    }
                    for row_index, label in _evaluation_matrix_display_rows(question)
                ]
            response.answer_rows.append(row)
    responses_by_questionnaire = {}
    for response in responses:
        responses_by_questionnaire.setdefault(response.questionnaire_id, []).append(response)
    filled_questionnaire_id = (request.GET.get("filled") or "").strip()
    selected_filled_questionnaire = None
    filled_responses = []
    if filled_questionnaire_id.isdigit():
        selected_filled_questionnaire = next((q for q in questionnaires if q.id == int(filled_questionnaire_id)), None)
        if selected_filled_questionnaire:
            filled_responses = [
                response for response in responses
                if response.questionnaire_id == selected_filled_questionnaire.id
            ]

    selected_response = None
    selected_response_id = (request.GET.get("response") or "").strip()
    if selected_response_id.isdigit() and filled_responses:
        selected_response = next((response for response in filled_responses if response.id == int(selected_response_id)), None)

    for questionnaire in questionnaires:
        questionnaire.response_count = response_counts.get(questionnaire.id, 0)
        questionnaire.filled_responses = responses_by_questionnaire.get(questionnaire.id, [])
        questionnaire.audience_summary = "All athletes" if questionnaire.available_to_all else "Selected athletes"

    return render(request, "core/evaluations.html", {
        "is_athlete_user": False,
        "questionnaires": questionnaires,
        "responses": responses,
        "can_edit": can_edit,
        "show_new": show_new,
        "copy_source": copy_source,
        "copy_sources": copy_sources,
        "edit_questionnaire": edit_questionnaire,
        "audience_athletes": audience_athletes,
        "form_error": form_error,
        "form_data": form_data,
        "selected_filled_questionnaire": selected_filled_questionnaire,
        "filled_responses": filled_responses,
        "selected_response": selected_response,
        "has_coach_feedback": any(response.coach_feedback_enabled for response in responses),
    })


@login_required
@require_http_methods(["POST"])
def evaluation_feedback_save_view(request, response_id):
    athlete = _athlete_for_user(request.user)
    if (athlete and not request.user.is_staff and not request.user.is_superuser) or is_coach_tools_only_user(request.user):
        return HttpResponse("Forbidden", status=403)
    if _active_coach_access_label(request) == "view":
        return HttpResponse("Forbidden", status=403)
    owner = _active_coach_user(request)
    settings = CoachSettings.objects.filter(user=owner).first()
    if settings is not None and not settings.evaluations_enabled:
        return HttpResponse("Forbidden", status=403)
    field = request.POST.get("field")
    key = request.POST.get("key")
    if field not in {"coach_comment", "plan"}:
        return HttpResponse("Invalid feedback field", status=400)
    with transaction.atomic():
        response = get_object_or_404(
            EvaluationResponse.objects.select_for_update().select_related("questionnaire"),
            id=response_id, questionnaire__owner=owner,
        )
        if not _evaluation_coach_feedback_enabled(response.questionnaire):
            return HttpResponse("Feedback is not enabled for this questionnaire", status=403)
        valid_keys = set()
        for question in response.questionnaire.questions.all():
            if question.question_type == EvaluationQuestion.TYPE_MATRIX:
                valid_keys.update(f"{question.id}:{index}" for index, _ in _evaluation_matrix_display_rows(question))
            else:
                valid_keys.add(str(question.id))
        if key not in valid_keys:
            return HttpResponse("Invalid feedback row", status=400)
        feedback = dict(response.coach_feedback or {})
        notes = dict(feedback.get(key, {}))
        notes[field] = (request.POST.get("value") or "").strip()
        feedback[key] = notes
        response.coach_feedback = feedback
        # Coaching notes must not change athlete answers or their submission date.
        response.save(update_fields=["coach_feedback"])
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["GET", "POST"])
def evaluation_fill_view(request, questionnaire_id):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if not is_athlete_user:
        return redirect("evaluations")

    evaluation_settings = CoachSettings.objects.filter(user=athlete.owner).first()
    if evaluation_settings is not None and not evaluation_settings.evaluations_enabled:
        return redirect("dashboard")

    questionnaire = get_object_or_404(
        EvaluationQuestionnaire.objects.prefetch_related("questions").filter(
            Q(available_to_all=True)
            | Q(available_to_athletes=athlete)
            | Q(available_to_groups__athletes=athlete)
        ).distinct(),
        id=questionnaire_id,
        owner=athlete.owner,
        is_active=True,
    )
    response = EvaluationResponse.objects.filter(
        questionnaire=questionnaire,
        athlete=athlete,
    ).first()

    if request.method == "POST":
        answers = {}
        for question in questionnaire.questions.all():
            if question.question_type == EvaluationQuestion.TYPE_MATRIX:
                matrix_answer = {}
                for row_index, _ in _evaluation_matrix_display_rows(question):
                    for column_index, _ in enumerate(question.matrix_columns):
                        value = (request.POST.get(f"question_{question.id}_{row_index}_{column_index}") or "").strip()
                        if value:
                            matrix_answer[f"{row_index}:{column_index}"] = value
                answers[str(question.id)] = matrix_answer
            else:
                answers[str(question.id)] = (request.POST.get(f"question_{question.id}") or "").strip()
        EvaluationResponse.objects.update_or_create(
            questionnaire=questionnaire,
            athlete=athlete,
            defaults={"answers": answers},
        )
        return redirect("evaluations")

    answers = response.answers if response else {}
    show_coach_feedback = bool(response and _evaluation_coach_feedback_enabled(questionnaire))
    feedback = (response.coach_feedback or {}) if show_coach_feedback else {}
    for question in questionnaire.questions.all():
        notes = feedback.get(str(question.id), {})
        question.coach_comment = notes.get("coach_comment", "")
        question.coach_plan = notes.get("plan", "")
        current_answer = answers.get(str(question.id), "")
        if question.question_type == EvaluationQuestion.TYPE_MATRIX:
            current_answer = current_answer if isinstance(current_answer, dict) else {}
            question.current_matrix_rows = [
                {
                    "label": label,
                    "coach_comment": feedback.get(f"{question.id}:{row_index}", {}).get("coach_comment", ""),
                    "plan": feedback.get(f"{question.id}:{row_index}", {}).get("plan", ""),
                    "cells": [
                        {
                            "row_index": row_index,
                            "column_index": column_index,
                            "value": current_answer.get(f"{row_index}:{column_index}", ""),
                        }
                        for column_index, _ in enumerate(question.matrix_columns)
                    ],
                }
                for row_index, label in _evaluation_matrix_display_rows(question)
            ]
        else:
            question.current_answer = current_answer

    return render(request, "core/evaluation_fill.html", {
        "questionnaire": questionnaire,
        "response": response,
        "show_coach_feedback": show_coach_feedback,
    })


def _clean_match_text(value):
    text = str(value or "")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("**", "")
    text = text.replace("|", " ")
    text = text.replace("&nbsp;", " ").replace("&#x20;", " ")
    text = text.replace("\\", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()


def _match_words(value):
    return re.findall(r"[a-z0-9]+", str(value or "").lower())


def _match_key(value):
    return "".join(_match_words(value))


def _match_schedule_blocks(schedule_text):
    blocks = []
    current = ""
    for raw_line in str(schedule_text or "").splitlines():
        if re.search(r"^\s*(?:\|\s*)?(?:\[)?\d{1,2}:\d{2}\b", raw_line):
            if current.strip():
                blocks.append(current)
            current = raw_line
        elif current and raw_line.strip():
            current = f"{current}\n{raw_line}"
    if current.strip():
        blocks.append(current)
    return blocks


def _parse_match_schedule(schedule_text):
    entries = []
    seen = set()
    for raw_line in _match_schedule_blocks(schedule_text):
        if not re.search(r"\b\d{1,2}:\d{2}\b", raw_line):
            continue

        cleaned_line = _clean_match_text(raw_line)
        time_match = re.search(r"\b(\d{1,2}:\d{2})\b", cleaned_line)
        if not time_match:
            continue
        start_time = time_match.group(1).zfill(5)

        if "|" in raw_line:
            cells = [_clean_match_text(cell).strip() for cell in raw_line.strip().strip("|").split("|")]
        else:
            cells = [_clean_match_text(cell).strip() for cell in raw_line.rstrip().split("\t")]

        if len(cells) >= 3:
            group = cells[1] if cells[1] != start_time else ""
            event = cells[2].splitlines()[0].strip()
        else:
            remainder = cleaned_line[time_match.end():].strip()
            group = ""
            event = remainder.splitlines()[0].strip()

        group_lines = _match_group_lines(group)
        group = _match_effective_group(group)

        if not event or "weegmoment" in event.lower() or "jury" in event.lower():
            continue

        label = event
        if group and group.lower() not in {"-", "none"}:
            label = f"{event} {group}"

        event_key = _match_key(event)
        group_key = _match_key(group)
        if not event_key:
            continue
        dedupe_key = (start_time, event_key, group_key)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append({
            "time": start_time,
            "event": event,
            "group": group,
            "label": label,
            "event_key": event_key,
            "group_key": group_key,
            "group_lines": group_lines,
        })
    return entries


def _event_phrase_is_present(text, event):
    words = _match_words(event)
    if not words:
        return False
    event_key = _match_key(event)
    if event_key in {"60meter", "80meter", "100meter", "110meter"}:
        for line in _clean_match_text(text).splitlines():
            line_key = _match_key(line)
            if line_key == event_key:
                return True
        return False
    pattern = r"\b" + r"\s+".join(re.escape(word) for word in words) + r"\b"
    return bool(re.search(pattern, text, flags=re.IGNORECASE))


def _group_phrase_is_present(text, group):
    if not group:
        return True
    group_key = _match_key(group)
    if not group_key:
        return True
    return group_key in _match_key(text)


def _match_group_lines(group):
    lines = []
    for line in _clean_match_text(group).splitlines():
        cleaned = line.strip()
        if cleaned and not re.search(r"\b\d+\s+atleten\b|\b\d+\s+series\b", cleaned, flags=re.IGNORECASE):
            lines.append(cleaned)
    return lines or ([str(group or "").strip()] if str(group or "").strip() else [])


def _match_effective_group(group):
    lines = _match_group_lines(group)
    return lines[-1] if lines else ""


def _match_participant_effective_group(lines):
    group_lines = []
    for line in lines:
        line_key = _match_key(line)
        if "groep" not in line_key:
            continue
        if any(event_word in line_key for event_word in (
            "meter",
            "horden",
            "verspringen",
            "hoogspringen",
            "kogelstoten",
            "kogelslingeren",
            "speerwerpen",
            "vortexwerpen",
        )):
            continue
        group_lines.append(line)
    return group_lines[-1] if group_lines else ""


def _match_schedule_entry_group_in_participant(chunk, entry):
    if not entry.get("group"):
        return "" if _event_phrase_is_present(chunk, entry["event"]) else None

    participant_lines = [line.strip() for line in _clean_match_text(chunk).splitlines() if line.strip()]
    participant_is_multievent = "meerkamp" in _match_words(chunk)
    participant_effective_group = _match_participant_effective_group(participant_lines) if participant_is_multievent else ""
    for group_line in (entry.get("group_lines") or _match_group_lines(entry["group"])):
        for line in participant_lines:
            event_present = _event_phrase_is_present(line, entry["event"])
            group_present = _group_phrase_is_present(line, group_line)
            if event_present and group_present:
                return group_line
            if participant_is_multievent and participant_effective_group and _match_key(participant_effective_group) == _match_key(group_line):
                return group_line
    return None


def _match_schedule_entry_in_participant(chunk, entry):
    return _match_schedule_entry_group_in_participant(chunk, entry) is not None


def _normalize_match_rows(rows):
    normalized = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        updated = dict(row)
        updated["time"] = str(updated.get("time", ""))
        updated["athlete"] = str(updated.get("athlete", ""))
        updated["category"] = str(updated.get("category", ""))
        updated["event"] = str(updated.get("event", ""))
        updated["event_name"] = str(updated.get("event_name", "")) or updated["event"]
        updated["event_detail"] = str(updated.get("event_detail", ""))
        if not updated["event_detail"]:
            event_name, event_detail = _split_match_event_label(updated["event"])
            updated["event_name"] = event_name
            updated["event_detail"] = event_detail
        updated["pre_note"] = str(updated.get("pre_note", ""))
        updated["result"] = str(updated.get("result", ""))
        updated["note"] = str(updated.get("note", ""))
        updated["done"] = bool(updated.get("done", False))
        updated["pb"] = bool(updated.get("pb", False))
        normalized.append(updated)
    return normalized


def _split_match_event_label(label):
    text = str(label or "").strip()
    for marker in (" Groep ", " groep "):
        if marker in text:
            before, after = text.split(marker, 1)
            return before.strip(), f"Groep {after.strip()}"
    return text, ""


MATCH_RECORD_EVENTS = [
    "40 meter",
    "60 meter",
    "80 meter",
    "100 meter",
    "110 meter horden",
    "100 meter horden",
    "80 meter horden",
    "60 meter horden",
    "300 meter horden",
    "400 meter horden",
    "150 meter",
    "200 meter",
    "300 meter",
    "400 meter",
    "600 meter",
    "800 meter",
    "1000 meter",
    "1500 meter",
    "Kogelstoten",
    "Kogelslingeren",
    "Discuswerpen",
    "Speerwerpen",
    "Vortex",
    "Vortexwerpen",
    "Hoogspringen",
    "Verspringen",
]

MATCH_RECORD_EVENT_ALIASES = {
    "vortex": "Vortexwerpen",
}


def _match_record_event_for_line(line):
    line_key = _match_key(line)
    for event in sorted(MATCH_RECORD_EVENTS, key=len, reverse=True):
        event_key = _match_key(event)
        if line_key == event_key or line_key.startswith(event_key):
            return event
    return ""


def _match_record_event_tail(line, event):
    words = _match_words(event)
    text = str(line or "").strip()
    for word in words:
        match = re.search(r"\b" + re.escape(word) + r"\b", text, flags=re.IGNORECASE)
        if not match:
            return ""
        text = text[match.end():].strip()
    return text


def _match_record_event_key(event):
    event_name, _event_detail = _split_match_event_label(event)
    key = _match_key(event_name)
    return _match_key(MATCH_RECORD_EVENT_ALIASES.get(key, event_name))


def _match_record_weight_suffix(event, block):
    event_key = _match_record_event_key(event)
    if event_key not in {"kogelstoten", "kogelslingeren"}:
        return ""
    text = " ".join([str(event or "")] + [str(item or "") for item in block])
    match = re.search(r"\b(\d+(?:[,.]\d+)?)\s*kg\b", text, flags=re.IGNORECASE)
    if not match:
        return ""
    weight = match.group(1).replace(",", ".")
    if weight.endswith(".0"):
        weight = weight[:-2]
    return f"{weight}kg"


def _match_record_display_event(event, block):
    display_event = MATCH_RECORD_EVENT_ALIASES.get(_match_key(event), event)
    weight_suffix = _match_record_weight_suffix(display_event, block)
    if weight_suffix and weight_suffix not in _match_key(display_event):
        return f"{display_event} {weight_suffix}"
    return display_event


def _looks_like_match_record_value(value):
    text = str(value or "").strip()
    if not text or re.search(r"\d{1,2}/\d{1,2}/\d{4}", text):
        return False
    if re.search(r"[<>]", text):
        return False
    return bool(re.search(r"\d", text) and re.fullmatch(r"[0-9:,.]+", text))


def _extract_match_record_value(line):
    text = str(line or "").strip()
    if not text:
        return ""
    text = re.sub(r"\d{1,2}/\d{1,2}/\d{4}", " ", text)
    text = re.sub(r"\b\d+(?:[,.]\d+)?\s*kg\b", " ", text, flags=re.IGNORECASE)
    if re.search(r"m\s*/\s*s", text, flags=re.IGNORECASE):
        return ""
    candidates = re.findall(r"\d+(?::\d+)*(?:[,.]\d+)?", text)
    if not candidates:
        return ""
    return candidates[-1].replace(",", ".")


def _parse_match_athlete_records(raw_text):
    lines = [
        line.strip()
        for line in _clean_match_text(raw_text).splitlines()
        if line.strip()
    ]
    records = {}
    idx = 0
    while idx < len(lines):
        event = _match_record_event_for_line(lines[idx])
        if not event:
            idx += 1
            continue

        block = []
        event_tail = _match_record_event_tail(lines[idx], event)
        if event_tail:
            block.append(event_tail)
        idx += 1
        while idx < len(lines) and not _match_record_event_for_line(lines[idx]):
            block.append(lines[idx])
            idx += 1

        value = ""
        date_value = ""
        context = []
        for item in block:
            date_match = re.search(r"\d{1,2}/\d{1,2}/\d{4}", item)
            if date_match:
                date_value = date_match.group(0)
            if not value:
                extracted = _extract_match_record_value(item)
                if extracted:
                    value = extracted
                continue
            if not value and item:
                context.append(item)

        if value:
            label = value.replace(".", ",")
            display_date = ""
            if date_value:
                date_parts = date_value.split("/")
                if len(date_parts) == 3:
                    display_date = f"{date_parts[1]}/{date_parts[2]}"
                label = f"{label} ({date_value})"
            display_event = _match_record_display_event(event, block)
            key = _match_record_event_key(display_event)
            records[key] = {
                "event": display_event,
                "value": value,
                "label": label,
                "date": date_value,
                "display_date": display_date,
                "context": " ".join(context[:2]),
            }

    return records


def _normalise_result_event_label(label):
    key = _match_key(label)
    weight_match = re.search(r"\b(\d+(?:[,.]\d+)?)\s*kg\b", str(label or ""), flags=re.IGNORECASE)
    weight_suffix = ""
    if weight_match:
        weight = weight_match.group(1).replace(",", ".")
        if weight.endswith(".0"):
            weight = weight[:-2]
        weight_suffix = f" {weight}kg"
    aliases = {
        "40m": "40 meter",
        "60m": "60 meter",
        "80m": "80 meter",
        "100m": "100 meter",
        "110mh": "110 meter horden",
        "100mh": "100 meter horden",
        "80mh": "80 meter horden",
        "60mh": "60 meter horden",
        "300mh": "300 meter horden",
        "400mh": "400 meter horden",
        "150m": "150 meter",
        "200m": "200 meter",
        "300m": "300 meter",
        "400m": "400 meter",
        "600m": "600 meter",
        "800m": "800 meter",
        "1000m": "1000 meter",
        "1500m": "1500 meter",
        "kogel": f"Kogelstoten{weight_suffix}",
        "kogelsl": "Kogelslingeren",
        "discus": "Discuswerpen",
        "speer": "Speerwerpen",
        "vortex": "Vortexwerpen",
        "hoog": "Hoogspringen",
        "ver": "Verspringen",
    }
    if key.startswith("kogel") and weight_suffix:
        return f"Kogelstoten{weight_suffix}"
    if key.startswith("kogelsl") and weight_suffix:
        return f"Kogelslingeren{weight_suffix}"
    return aliases.get(key, MATCH_RECORD_EVENT_ALIASES.get(key, str(label or "").strip()))


def _match_record_is_track_event(event_name):
    key = _match_record_event_key(event_name)
    return bool(re.search(r"(?:meter|horden)$", key))


def _parse_field_result_value(value):
    try:
        parsed = float(str(value or "").strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _match_result_is_better(event_name, result_value, current_value):
    if str(result_value or "").strip().upper() in {"DNS", "DNF", "DQ", "NM", "NT"}:
        return False
    try:
        if _match_record_is_track_event(event_name):
            new_value = _parse_pr_time_to_seconds(str(result_value))
            old_value = _parse_pr_time_to_seconds(str(current_value)) if current_value else None
            return old_value is None or new_value < old_value
        new_value = _parse_field_result_value(result_value)
        old_value = _parse_field_result_value(current_value) if current_value else None
    except ValueError:
        return False
    if new_value is None:
        return False
    return old_value is None or new_value > old_value


def _parse_match_result_rows_for_pbs(raw_text, import_date=None):
    import_date = import_date or timezone.localdate()
    date_value = import_date.strftime("%d/%m/%Y")
    display_date = import_date.strftime("%m/%Y")
    lines = [
        line.strip()
        for line in _clean_match_text(raw_text).splitlines()
        if line.strip()
    ]
    headers = []
    parsed = []
    for line in lines:
        if line.startswith("#"):
            cells = [cell.strip() for cell in line.split() if cell.strip()]
            if not cells or not any(_match_key(cell) == "naam" for cell in cells):
                headers = []
                continue
            name_index = next((idx for idx, cell in enumerate(cells) if _match_key(cell) == "naam"), -1)
            points_index = next((idx for idx, cell in enumerate(cells) if _match_key(cell).startswith("punten")), len(cells))
            headers = [
                _normalise_result_event_label(cell)
                for cell in cells[name_index + 1:points_index]
                if _normalise_result_event_label(cell)
            ]
            continue
        if not headers or re.search(r"\bestafette(?:team)?\b", line, flags=re.I):
            continue

        tokens = line.split()
        if tokens and tokens[0].isdigit():
            tokens = tokens[1:]
        while tokens and _match_key(tokens[0]) in {"nederland", "europe"}:
            tokens = tokens[1:]
        if len(tokens) < len(headers) + 2:
            continue

        results = tokens[-(len(headers) + 1):-1]
        name = " ".join(tokens[:-(len(headers) + 1)]).strip()
        if not name:
            continue
        for event_name, result in zip(headers, results):
            result = str(result or "").strip()
            if not result or result.upper() in {"DNS", "DNF", "DQ"}:
                continue
            parsed.append({
                "athlete_name": name,
                "event": event_name,
                "key": _match_record_event_key(event_name),
                "value": result.replace(",", "."),
                "label": f"{result} ({date_value})",
                "date": date_value,
                "display_date": display_date,
                "context": "Imported from results",
            })
    return parsed


def _apply_match_result_pbs(owner, raw_text, import_date=None):
    candidates = _parse_match_result_rows_for_pbs(raw_text, import_date=import_date)
    updated = []
    skipped = 0
    missing_names = set()
    existing_records = {
        _match_key(record.athlete_name): record
        for record in MatchAthleteRecord.objects.filter(owner=owner)
    }
    for candidate in candidates:
        record = existing_records.get(_match_key(candidate["athlete_name"]))
        if record is None:
            missing_names.add(candidate["athlete_name"])
            skipped += 1
            continue
        records = dict(record.records or {})
        current = records.get(candidate["key"]) or {}
        if not _match_result_is_better(candidate["event"], candidate["value"], current.get("value")):
            skipped += 1
            continue
        records[candidate["key"]] = {
            "event": candidate["event"],
            "value": candidate["value"],
            "label": candidate["label"],
            "date": candidate["date"],
            "display_date": candidate["display_date"],
            "context": candidate["context"],
        }
        record.records = records
        record.save(update_fields=["records", "updated_at"])
        updated.append({
            "athlete_name": candidate["athlete_name"],
            "event": candidate["event"],
            "value": candidate["value"],
        })
    return {
        "checked": len(candidates),
        "updated": updated,
        "skipped": skipped,
        "missing": sorted(missing_names, key=str.lower),
    }


def _parse_atletiek_batch_pr_blocks(raw_text):
    lines = [line.rstrip() for line in str(raw_text or "").splitlines()]
    blocks = []
    current = None

    def finish_current():
        if not current:
            return
        records_text = "\n".join(current["lines"]).strip()
        records = _parse_match_athlete_records(records_text)
        if records:
            current["records"] = records
            current["raw_text"] = records_text
            blocks.append(current.copy())

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current:
                current["lines"].append("")
            continue
        if stripped.startswith("MILA_ATLETIEK_PB_EXPORT_V1"):
            continue
        if re.match(r"^ATHLETE\s+", stripped):
            finish_current()
            parts = [part.strip() for part in re.split(r"\t+|\s{2,}", stripped) if part.strip()]
            if len(parts) < 3:
                fallback = re.match(r"^ATHLETE\s+(.+?)\s+(\d{4,})$", stripped)
                parts = ["ATHLETE", fallback.group(1), fallback.group(2)] if fallback else parts
            current = {
                "athlete_name": (parts[1] if len(parts) > 1 else "").strip(),
                "atletiek_nu_id": re.sub(r"\D+", "", parts[2] if len(parts) > 2 else ""),
                "lines": [],
            }
            continue
        if stripped == "END":
            finish_current()
            current = None
            continue
        if current:
            current["lines"].append(line)

    finish_current()
    return blocks


def _apply_atletiek_batch_prs(owner, raw_text):
    blocks = _parse_atletiek_batch_pr_blocks(raw_text)
    updated = []
    skipped = 0
    for block in blocks:
        athlete_name = block["athlete_name"]
        if not athlete_name:
            skipped += 1
            continue
        record, _created = MatchAthleteRecord.objects.update_or_create(
            owner=owner,
            athlete_name=athlete_name[:160],
            defaults={
                "atletiek_nu_id": block["atletiek_nu_id"],
                "records": block["records"],
                "raw_text": block["raw_text"],
            },
        )
        for item in block["records"].values():
            updated.append({
                "athlete_name": record.athlete_name,
                "event": item.get("event") or "Atletiek.nu PR",
                "value": item.get("value") or "",
            })
    return {
        "checked": len(blocks),
        "updated": updated,
        "skipped": skipped,
        "missing": [],
    }


def _match_pr_record_for_row(row, records_by_athlete):
    athlete_records = records_by_athlete.get(_match_key(row.get("athlete"))) or {}
    return athlete_records.get(_match_record_event_key(row.get("event_name") or row.get("event"))) or {}


def _match_pr_note_for_row(row, records_by_athlete):
    record = _match_pr_record_for_row(row, records_by_athlete)
    return str(record.get("label") or "").strip()


def _match_pr_display_for_row(row, records_by_athlete):
    record = _match_pr_record_for_row(row, records_by_athlete)
    if not record:
        return {}
    value = str(record.get("value") or "").replace(".", ",")
    display_date = str(record.get("display_date") or "")
    if not display_date and record.get("date"):
        date_parts = str(record["date"]).split("/")
        if len(date_parts) == 3:
            display_date = f"{date_parts[1]}/{date_parts[2]}"
    return {
        "value": value,
        "date": display_date,
    }


def _apply_match_pr_notes(rows, records_by_athlete):
    applied = []
    for row in _normalize_match_rows(rows):
        updated = dict(row)
        athlete_record_bucket = records_by_athlete.get(_match_key(updated.get("athlete"))) or {}
        pr_note = _match_pr_note_for_row(updated, records_by_athlete)
        updated["pr_note"] = pr_note
        updated["pr_display"] = _match_pr_display_for_row(updated, records_by_athlete)
        updated["pr_status_class"] = athlete_record_bucket.get("__status_class", "match-pr-stale")
        applied.append(updated)
    return applied


def _match_record_status_class(updated_at):
    if not updated_at:
        return "match-pr-stale"
    age_days = (timezone.now() - updated_at).days
    if age_days < 14:
        return "match-pr-fresh"
    if age_days < 42:
        return "match-pr-recent"
    if age_days < 84:
        return "match-pr-aging"
    return "match-pr-stale"


def _match_records_for_rows(owner, rows):
    athlete_keys = {_match_key(row.get("athlete")) for row in rows if row.get("athlete")}
    records_by_athlete = {}
    ui_records = {}
    if not athlete_keys:
        return records_by_athlete, ui_records

    for record in MatchAthleteRecord.objects.filter(owner=owner):
        key = _match_key(record.athlete_name)
        if key not in athlete_keys:
            continue
        athlete_records = dict(record.records or {})
        athlete_records["__status_class"] = _match_record_status_class(record.updated_at)
        records_by_athlete[key] = athlete_records
        ui_records[record.athlete_name] = {
            "raw_text": record.raw_text or "",
            "records": list((record.records or {}).values()),
            "atletiek_nu_id": record.atletiek_nu_id or "",
            "updated_at": record.updated_at.isoformat() if record.updated_at else "",
        }

    return records_by_athlete, ui_records


def _parse_match_participants(participants_text, schedule_entries, club="AV Atverni"):
    source_text = str(participants_text or "")
    source_text = re.sub(r"<br\s*/?>", "\n", source_text, flags=re.IGNORECASE)
    source_text = re.sub(r"<[^>]+>", " ", source_text)
    source_text = source_text.replace("&nbsp;", " ").replace("&#x20;", " ")
    source_text = source_text.replace("\\", " ")
    country_pattern = r"(?:Nederland|Belgium|Germany|France|Europe)"
    club_pattern = re.escape(club)
    chunks = re.split(
        rf"(?m)(?=^\s*(?:\d+\t|\d+\s+{country_pattern}\b|[^\n\t]+\t{club_pattern}\b))",
        source_text,
        flags=re.IGNORECASE,
    )
    rows = []
    seen = set()

    for chunk in chunks:
        chunk = _clean_match_text(chunk)
        if not chunk or club.lower() not in chunk.lower():
            continue

        lines = [line.strip() for line in chunk.splitlines() if line.strip()]
        club_match = re.search(re.escape(club), chunk, flags=re.IGNORECASE)
        if not club_match:
            continue

        before_club = chunk[:club_match.start()].replace("\n", " ")
        before_club = re.sub(r"^\s*\d+\s+", "", before_club).strip()
        before_club = re.sub(r"^(Nederland|Europe)\s+", "", before_club, flags=re.IGNORECASE).strip()
        before_club = re.sub(r"^(Nederland|Europe)\s+", "", before_club, flags=re.IGNORECASE).strip()
        athlete_name = before_club
        if not athlete_name:
            continue

        category = ""
        for line in reversed(lines):
            if re.match(r"^(U\d+|Senioren|Masters)\b", line, flags=re.IGNORECASE):
                category = line
                break

        for entry in schedule_entries:
            matched_group = _match_schedule_entry_group_in_participant(chunk, entry)
            if matched_group is None:
                continue

            event_label = entry["event"]
            if matched_group:
                event_label = f"{entry['event']} {matched_group}"
            dedupe_key = (entry["time"], athlete_name.lower(), event_label.lower())
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            rows.append({
                "time": entry["time"],
                "athlete": athlete_name,
                "category": category,
                "event": event_label,
                "event_name": entry["event"],
                "event_detail": matched_group or entry["group"],
                "pre_note": "",
                "result": "",
                "note": "",
                "done": False,
                "pb": False,
            })

    rows.sort(key=lambda row: (row["time"], row["event"].lower(), row["athlete"].lower()))
    return rows


@login_required
@require_GET
def match_overview_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")

    active_coach = _active_coach_user(request)
    active_coach = coach_tools_data_owner(active_coach)
    matches = MatchOverview.objects.filter(owner=active_coach).order_by("-updated_at", "-id")

    return render(request, "core/match_overview_list.html", {
        "matches": matches,
        "can_edit": _active_coach_access_label(request) != "view",
    })


@login_required
@require_http_methods(["POST"])
def match_overview_create_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")
    if _active_coach_access_label(request) == "view":
        return redirect("match_overview")

    active_coach = _active_coach_user(request)
    active_coach = coach_tools_data_owner(active_coach)
    next_number = MatchOverview.objects.filter(owner=active_coach).count() + 1
    match = MatchOverview.objects.create(
        owner=active_coach,
        name=f"Match Race {next_number} - {timezone.localdate().isoformat()}",
    )
    return redirect("match_overview_detail", match_id=match.id)


@login_required
@require_http_methods(["POST"])
def match_overview_delete_view(request, match_id):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")
    if _active_coach_access_label(request) == "view":
        return redirect("match_overview")

    active_coach = _active_coach_user(request)
    active_coach = coach_tools_data_owner(active_coach)
    MatchOverview.objects.filter(owner=active_coach, id=match_id).delete()
    return redirect("match_overview")


@login_required
@require_http_methods(["GET", "POST"])
def match_overview_detail_view(request, match_id):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")

    active_coach = _active_coach_user(request)
    active_coach = coach_tools_data_owner(active_coach)
    match = get_object_or_404(MatchOverview.objects.filter(owner=active_coach), id=match_id)
    can_edit = _active_coach_access_label(request) != "view"
    schedule_count = None

    if request.method == "POST" and can_edit:
        action = request.POST.get("action") or ""
        name = (request.POST.get("name") or "").strip()
        if name:
            match.name = name[:160]

        if action == "process":
            match.schedule_text = request.POST.get("schedule_text", "")
            match.participants_text = request.POST.get("participants_text", "")
            old_notes = {
                (row["time"], row["athlete"], row["event"]): row
                for row in _normalize_match_rows(match.rows)
            }
            schedule_entries = _parse_match_schedule(match.schedule_text)
            rows = _parse_match_participants(match.participants_text, schedule_entries)
            records_by_athlete, _ui_records = _match_records_for_rows(active_coach, rows)
            for row in rows:
                old_row = old_notes.get((row["time"], row["athlete"], row["event"]), {})
                row["pre_note"] = old_row.get("pre_note", row.get("pre_note", ""))
                row["result"] = old_row.get("result", row.get("result", ""))
                row["note"] = old_row.get("note", row.get("note", ""))
                row["done"] = bool(old_row.get("done", row.get("done", False)))
                row["pb"] = bool(old_row.get("pb", row.get("pb", False)))
            rows = _apply_match_pr_notes(rows, records_by_athlete)
            match.rows = rows
            schedule_count = len(schedule_entries)
        elif action == "save_notes":
            rows = []
            current_rows = _normalize_match_rows(match.rows)
            records_by_athlete, _ui_records = _match_records_for_rows(active_coach, current_rows)
            for idx, row in enumerate(_normalize_match_rows(match.rows)):
                if not isinstance(row, dict):
                    continue
                updated_row = dict(row)
                updated_row["pr_note"] = _match_pr_note_for_row(updated_row, records_by_athlete)
                updated_row["result"] = (request.POST.get(f"result_{idx}") or "").strip()
                updated_row["note"] = (request.POST.get(f"note_{idx}") or "").strip()
                updated_row["done"] = request.POST.get(f"done_{idx}") == "1"
                updated_row["pb"] = request.POST.get(f"pb_{idx}") == "1"
                rows.append(updated_row)
            match.rows = rows
        elif action == "save_prs":
            athlete_name = (request.POST.get("athlete_name") or "").strip()
            raw_records = request.POST.get("records_text") or ""
            atletiek_nu_id = re.sub(r"\D+", "", request.POST.get("atletiek_nu_id") or "")
            if athlete_name:
                parsed_records = _parse_match_athlete_records(raw_records)
                MatchAthleteRecord.objects.update_or_create(
                    owner=active_coach,
                    athlete_name=athlete_name[:160],
                    defaults={
                        "atletiek_nu_id": atletiek_nu_id,
                        "records": parsed_records,
                        "raw_text": raw_records,
                    },
                )
                rows = _normalize_match_rows(match.rows)
                records_by_athlete, _ui_records = _match_records_for_rows(active_coach, rows)
                match.rows = _apply_match_pr_notes(rows, records_by_athlete)
        elif action == "fetch_prs":
            athlete_name = (request.POST.get("athlete_name") or "").strip()
            atletiek_nu_id = re.sub(r"\D+", "", request.POST.get("atletiek_nu_id") or "")
            if athlete_name:
                record, _created = MatchAthleteRecord.objects.get_or_create(
                    owner=active_coach,
                    athlete_name=athlete_name[:160],
                    defaults={
                        "atletiek_nu_id": atletiek_nu_id,
                        "records": {},
                        "raw_text": "",
                    },
                )
                if record.atletiek_nu_id != atletiek_nu_id:
                    record.atletiek_nu_id = atletiek_nu_id
                    record.save(update_fields=["atletiek_nu_id", "updated_at"])
                records, url, error = _fetch_atletiek_nu_records(atletiek_nu_id)
                if records:
                    raw_records = "\n".join(
                        f"{item.get('event') or ''}\n{str(item.get('value') or '').replace('.', ',')}\t{item.get('date') or ''}".rstrip()
                        for item in sorted(records.values(), key=lambda record: str(record.get("event") or "").lower())
                    )
                    record.atletiek_nu_id = atletiek_nu_id
                    record.records = records
                    record.raw_text = raw_records
                    record.save(update_fields=["atletiek_nu_id", "records", "raw_text", "updated_at"])
                    rows = _normalize_match_rows(match.rows)
                    records_by_athlete, _ui_records = _match_records_for_rows(active_coach, rows)
                    match.rows = _apply_match_pr_notes(rows, records_by_athlete)
                    request.session["match_pr_status"] = f"Fetched {len(records)} PRs from Atletiek.nu for {athlete_name}."
                else:
                    prefix = f"Saved Atletiek.nu ID {atletiek_nu_id} for {athlete_name}. " if atletiek_nu_id else ""
                    request.session["match_pr_status"] = prefix + (error or f"No PRs fetched from {url or 'Atletiek.nu'}.")

        match.save()
        if action in {"save_name", "save_notes", "save_prs", "fetch_prs"}:
            return redirect("match_overview_detail", match_id=match.id)
    elif request.method == "POST":
        return redirect("match_overview_detail", match_id=match.id)

    if schedule_count is None and (match.schedule_text or match.participants_text):
        schedule_count = len(_parse_match_schedule(match.schedule_text))

    rows = _normalize_match_rows(match.rows)
    records_by_athlete, athlete_records = _match_records_for_rows(active_coach, rows)
    rows = _apply_match_pr_notes(rows, records_by_athlete)
    if schedule_count is None and rows:
        schedule_count = 0
    show_paste_form = not rows and not match.schedule_text and not match.participants_text

    return render(request, "core/match_overview.html", {
        "match": match,
        "schedule_text": match.schedule_text,
        "participants_text": match.participants_text,
        "rows": rows,
        "schedule_count": schedule_count,
        "can_edit": can_edit,
        "show_paste_form": show_paste_form,
        "athlete_records": athlete_records,
        "match_pr_status": request.session.pop("match_pr_status", ""),
    })


@login_required
@require_GET
def pr_database_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")

    active_coach = coach_tools_data_owner(_active_coach_user(request))
    records = []
    fetch_lines = []
    for record in MatchAthleteRecord.objects.filter(owner=active_coach).order_by(Lower("athlete_name")):
        if record.atletiek_nu_id:
            fetch_lines.append(f"{record.athlete_name}\t{record.atletiek_nu_id}")
        if not record.records:
            continue
        records.append({
            "id": record.id,
            "athlete_name": record.athlete_name,
            "status_class": _match_record_status_class(record.updated_at),
            "updated_at": record.updated_at,
            "record_count": len(record.records or {}),
        })

    return render(request, "core/pr_database.html", {
        "records": records,
        "fetch_list": "\n".join(fetch_lines),
    })


@login_required
@require_http_methods(["GET", "POST"])
def pr_database_import_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")
    if _active_coach_access_label(request) == "view":
        return redirect("pr_database")

    active_coach = coach_tools_data_owner(_active_coach_user(request))
    raw_text = ""
    result = None
    if request.method == "POST":
        raw_text = request.POST.get("results_text") or ""
        action = request.POST.get("action") or "process_results"
        if action == "import_fetched_prs" or "MILA_ATLETIEK_PB_EXPORT_V1" in raw_text or re.search(r"(?m)^ATHLETE\s+", raw_text):
            result = _apply_atletiek_batch_prs(active_coach, raw_text)
        else:
            result = _apply_match_result_pbs(active_coach, raw_text)

    return render(request, "core/pr_database_import.html", {
        "results_text": raw_text,
        "result": result,
    })


@login_required
@require_GET
def pr_database_detail_view(request, record_id):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return redirect("dashboard")

    active_coach = coach_tools_data_owner(_active_coach_user(request))
    record = get_object_or_404(MatchAthleteRecord.objects.filter(owner=active_coach), id=record_id)
    prs = sorted(
        (record.records or {}).values(),
        key=lambda item: str(item.get("event") or "").lower(),
    )

    return render(request, "core/pr_database_detail.html", {
        "record": record,
        "prs": prs,
        "status_class": _match_record_status_class(record.updated_at),
    })


POLAR_AUTHORIZATION_URL = "https://flow.polar.com/oauth2/authorization"
POLAR_TOKEN_URL = "https://polarremote.com/v2/oauth2/token"
POLAR_V4_AUTHORIZATION_URL = "https://auth.polar.com/oauth/authorize"
POLAR_V4_TOKEN_URL = "https://auth.polar.com/oauth/token"
POLAR_REGISTER_USER_URL = "https://www.polaraccesslink.com/v3/users"
POLAR_EXERCISES_URL = "https://www.polaraccesslink.com/v3/exercises"
POLAR_PHYSICAL_INFO_URL = "https://www.polaraccesslink.com/v3/users/physical-info"
POLAR_ACTIVITIES_URL = "https://www.polaraccesslink.com/v3/users/activities"
POLAR_V4_TRAINING_SESSIONS_URL = "https://www.polaraccesslink.com/v4/data/training-sessions/list"


def _polar_exercises_url(include_detail=True):
    params = {
        "samples": "true" if include_detail else "false",
        "zones": "true" if include_detail else "false",
        "route": "true" if include_detail else "false",
    }
    return f"{POLAR_EXERCISES_URL}?{urlencode(params)}"


def _polar_value(data, *names, default=None):
    for name in names:
        if isinstance(data, dict) and name in data:
            return data.get(name)
    return default


def _polar_sample_type(sample):
    value = _polar_value(sample, "sample_type", "sample-type")
    return str(value) if value is not None else ""


def _polar_sample_values(sample):
    raw = _polar_value(sample, "data", default="")
    values = []
    parts = raw if isinstance(raw, list) else str(raw or "").split(",")
    for part in parts:
        if part is None:
            values.append(None)
            continue
        if isinstance(part, (int, float)):
            values.append(float(part))
            continue
        part = str(part).strip().strip("[]'\"")
        if not part or part.upper() == "NULL":
            values.append(None)
            continue
        try:
            values.append(float(part))
        except ValueError:
            values.append(None)
    return values


def _polar_sample_rate(sample):
    value = _polar_value(sample, "recording_rate", "recording-rate", default=1)
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = 1.0
    return value if value > 0 else 1.0


def _polar_sample_map(exercise):
    sample_map = {}
    for sample in exercise.get("samples") or []:
        if not isinstance(sample, dict):
            continue
        sample_map[_polar_sample_type(sample)] = sample
    return sample_map


def _splits_from_cumulative_distance(values, rate_seconds, split_m=1000.0, max_count=None):
    points = []
    for index, distance_m in enumerate(values):
        if distance_m is None:
            continue
        try:
            distance_m = float(distance_m)
        except (TypeError, ValueError):
            continue
        if distance_m >= 0:
            points.append((index * rate_seconds, distance_m))
    return _splits_from_time_distance_points(points, split_m=split_m, max_count=max_count)


def _splits_from_speed(values, rate_seconds, split_m=1000.0, max_count=None):
    points = [(0.0, 0.0)]
    elapsed = 0.0
    distance_m = 0.0
    for speed_kmh in values:
        if speed_kmh is not None:
            try:
                distance_m += (float(speed_kmh) * 1000.0 / 3600.0) * rate_seconds
            except (TypeError, ValueError):
                pass
        elapsed += rate_seconds
        points.append((elapsed, distance_m))
    return _splits_from_time_distance_points(points, split_m=split_m, max_count=max_count)


def _polar_route_time_seconds(point, fallback_index):
    seconds = _polar_duration_seconds(point.get("time") or "")
    if seconds is not None:
        return float(seconds)
    return float(fallback_index)


def _haversine_m(lat1, lon1, lat2, lon2):
    radius_m = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2) + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2) ** 2)
    return radius_m * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _splits_from_route(route, split_m=1000.0, max_count=None):
    points = []
    previous = None
    distance_m = 0.0
    for index, point in enumerate(route or []):
        if not isinstance(point, dict):
            continue
        try:
            lat = float(point.get("latitude"))
            lon = float(point.get("longitude"))
        except (TypeError, ValueError):
            continue
        elapsed = _polar_route_time_seconds(point, index)
        if previous:
            distance_m += _haversine_m(previous["lat"], previous["lon"], lat, lon)
        points.append((elapsed, distance_m))
        previous = {"lat": lat, "lon": lon}
    return _splits_from_time_distance_points(points, split_m=split_m, max_count=max_count)


def _time_distance_points_from_exercise(exercise):
    samples = _polar_sample_map(exercise)
    if "10" in samples:
        sample = samples["10"]
        rate_seconds = _polar_sample_rate(sample)
        points = []
        for index, distance_m in enumerate(_polar_sample_values(sample)):
            if distance_m is None:
                continue
            try:
                distance_m = float(distance_m)
            except (TypeError, ValueError):
                continue
            if distance_m >= 0:
                points.append((index * rate_seconds, distance_m))
        return "distance samples", points

    if "1" in samples:
        sample = samples["1"]
        rate_seconds = _polar_sample_rate(sample)
        points = [(0.0, 0.0)]
        elapsed = 0.0
        distance_m = 0.0
        for speed_kmh in _polar_sample_values(sample):
            if speed_kmh is not None:
                try:
                    distance_m += (float(speed_kmh) * 1000.0 / 3600.0) * rate_seconds
                except (TypeError, ValueError):
                    pass
            elapsed += rate_seconds
            points.append((elapsed, distance_m))
        return "speed samples", points

    if isinstance(exercise.get("route"), list):
        points = []
        previous = None
        distance_m = 0.0
        for index, point in enumerate(exercise.get("route") or []):
            if not isinstance(point, dict):
                continue
            try:
                lat = float(point.get("latitude"))
                lon = float(point.get("longitude"))
            except (TypeError, ValueError):
                continue
            elapsed = _polar_route_time_seconds(point, index)
            if previous:
                distance_m += _haversine_m(previous["lat"], previous["lon"], lat, lon)
            points.append((elapsed, distance_m))
            previous = {"lat": lat, "lon": lon}
        return "route", points

    return "", []


def _splits_from_time_distance_points(points, split_m=1000.0, max_count=None):
    if len(points) < 2:
        return []
    split_m = float(split_m or 1000.0)
    if split_m <= 0:
        split_m = 1000.0
    points = sorted(points, key=lambda item: item[0])
    max_distance = max(distance for _time, distance in points)
    splits = []
    previous_threshold_m = 0.0
    previous_threshold_t = 0.0
    threshold_m = split_m
    point_index = 1
    while threshold_m <= max_distance:
        if max_count and len(splits) >= max_count:
            break
        while point_index < len(points) and points[point_index][1] < threshold_m:
            point_index += 1
        if point_index >= len(points):
            break
        t1, d1 = points[point_index - 1]
        t2, d2 = points[point_index]
        if d2 <= d1:
            threshold_t = t2
        else:
            threshold_t = t1 + ((threshold_m - d1) / (d2 - d1)) * (t2 - t1)
        duration = threshold_t - previous_threshold_t
        label = f"{int(threshold_m / 1000)} km" if split_m == 1000.0 else f"{len(splits) + 1} x {int(round(split_m))}m"
        splits.append({
            "label": label,
            "distance_m": round(split_m),
            "duration": _format_seconds_hms(round(duration)),
            "duration_s": duration,
            "pace": _format_pace(duration, split_m),
        })
        previous_threshold_m = threshold_m
        previous_threshold_t = threshold_t
        threshold_m += split_m

    final_t, final_d = points[-1]
    partial_m = final_d - previous_threshold_m
    partial_t = final_t - previous_threshold_t
    if not max_count and partial_m >= 50 and partial_t > 0:
        splits.append({
            "label": f"{final_d / 1000:.2f} km",
            "distance_m": round(partial_m),
            "duration": _format_seconds_hms(round(partial_t)),
            "duration_s": partial_t,
            "pace": _format_pace(partial_t, partial_m),
        })
    return splits


def _polar_exercise_splits(exercise):
    samples = _polar_sample_map(exercise)
    source = ""
    splits = []
    if "10" in samples:
        source = "distance samples"
        sample = samples["10"]
        splits = _splits_from_cumulative_distance(_polar_sample_values(sample), _polar_sample_rate(sample))
    if not splits and "1" in samples:
        source = "speed samples"
        sample = samples["1"]
        splits = _splits_from_speed(_polar_sample_values(sample), _polar_sample_rate(sample))
    if not splits and isinstance(exercise.get("route"), list):
        source = "route"
        splits = _splits_from_route(exercise.get("route"))

    distance_m = None
    try:
        distance_m = float(exercise.get("distance")) if exercise.get("distance") is not None else None
    except (TypeError, ValueError):
        distance_m = None
    duration_s = _polar_duration_seconds(exercise.get("duration") or "")
    return {
        "id": exercise.get("id") or "",
        "start_time": exercise.get("start_time") or "",
        "sport": exercise.get("sport") or exercise.get("detailed_sport_info") or "",
        "duration": _format_seconds_hms(duration_s),
        "distance_km": round(distance_m / 1000.0, 2) if distance_m is not None else None,
        "average_pace": _format_pace(duration_s, distance_m) if duration_s and distance_m else "",
        "sample_types": ", ".join(sorted(samples.keys(), key=lambda item: int(item) if item.isdigit() else 99)),
        "source": source,
        "splits": splits,
    }


def _polar_splits_for_distance(exercise, split_m, max_count=None):
    samples = _polar_sample_map(exercise)
    if "10" in samples:
        sample = samples["10"]
        return "distance samples", _splits_from_cumulative_distance(
            _polar_sample_values(sample),
            _polar_sample_rate(sample),
            split_m=split_m,
            max_count=max_count,
        )
    if "1" in samples:
        sample = samples["1"]
        return "speed samples", _splits_from_speed(
            _polar_sample_values(sample),
            _polar_sample_rate(sample),
            split_m=split_m,
            max_count=max_count,
        )
    if isinstance(exercise.get("route"), list):
        return "route", _splits_from_route(exercise.get("route"), split_m=split_m, max_count=max_count)
    return "", []


def _planned_rep_spec(plan_text):
    text = str(plan_text or "").lower().replace(",", ".")
    match = re.search(r"(\d+)\s*\*+\s*(?:\(\s*)?(\d+(?:\.\d+)?)\s*m", text)
    if not match:
        return None
    reps = int(match.group(1))
    distance_m = float(match.group(2))
    if reps <= 0 or distance_m <= 0:
        return None
    return {"reps": reps, "distance_m": distance_m}


def _planned_single_distance_spec(plan_text):
    text = str(plan_text or "").lower().replace(",", ".")
    if "*" in text:
        return None
    distances = []
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(km|k|m)\b", text, re.I):
        meters = _ayc_like_meters(value, unit)
        if meters > 0:
            distances.append(meters)
    if not distances:
        return None
    distance_m = sum(distances)
    return {"distance_m": distance_m} if distance_m > 0 else None


def _planned_interval_structure(plan_text):
    text = str(plan_text or "").lower().replace(",", ".")
    match = re.search(r"(\d+)\s*\*+\s*\(([^)]+)\)", text)
    simple_matches = []
    if not match:
        simple_matches = list(re.finditer(r"(\d+)\s*\*+\s*(\d+(?:\.\d+)?)\s*(km|k|m)\b", text, re.I))
        if not simple_matches:
            return None

    try:
        sets = int(match.group(1) if match else 1)
    except (TypeError, ValueError):
        return None
    if sets <= 0:
        return None

    if simple_matches:
        simple_parts = []
        for simple_match in simple_matches:
            try:
                simple_reps = int(simple_match.group(1))
            except (TypeError, ValueError):
                return None
            meters = _ayc_like_meters(simple_match.group(2), simple_match.group(3))
            if simple_reps <= 0 or meters <= 0:
                return None
            simple_parts.extend([f"{int(round(meters))}m"] * simple_reps)
        inner = "-".join(simple_parts)
        match_start = simple_matches[0].start()
        match_end = simple_matches[-1].end()
    else:
        inner = match.group(2) or ""
        match_start = match.start()
        match_end = match.end()
    parts = [part.strip() for part in re.split(r"\s*-\s*", inner) if part.strip()]
    distances = []
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(km|k|m)\b", inner, re.I):
        meters = _ayc_like_meters(value, unit)
        if meters > 0:
            distances.append(round(meters))

    durations = []
    if not distances:
        for part in parts:
            seconds = _coach_duration_token_seconds(part)
            if seconds is None:
                durations = []
                break
            durations.append(seconds)

    if not distances and not durations:
        return None

    pause_s = _coach_suffix_duration_seconds(text, "p")
    set_pause_s = _coach_suffix_duration_seconds(text, "sp", default_unit="min")
    lead_in_s, lead_out_s = _planned_easy_bookends_s(text, match_start, match_end)
    lead_in_m, lead_out_m = _planned_easy_bookends_m(text, match_start, match_end)
    out = {
        "sets": sets,
        "pattern_type": "distance" if distances else "duration",
        "reps_total": sets * len(distances or durations),
        "pause_s": pause_s,
        "set_pause_s": set_pause_s,
        "lead_in_s": lead_in_s,
        "lead_out_s": lead_out_s,
        "lead_in_m": lead_in_m,
        "lead_out_m": lead_out_m,
        "pause": _format_seconds_hms(pause_s) if pause_s else "",
        "set_pause": _format_seconds_hms(set_pause_s) if set_pause_s else "",
    }
    if distances:
        out["pattern_m"] = distances
        out["core_distance_m"] = sets * sum(distances)
    else:
        out["pattern_s"] = durations
        out["core_duration_s"] = sets * sum(durations)
    return out


def _ayc_like_meters(value, unit):
    try:
        n = float(str(value or "0").replace(",", "."))
    except (TypeError, ValueError):
        return 0.0
    return n * 1000.0 if str(unit or "m").lower() in ("km", "k") else n


def _coach_duration_token_seconds(token):
    s = str(token or "").replace("”", '"').replace("“", '"').replace("″", '"').replace("’", "'").replace("‘", "'").replace("′", "'")
    s = re.sub(r"\bz\s*[1-6]\b", "", s, flags=re.I).strip()
    s = re.sub(r"\b(?:tm|thm|t4|t\s*(?:10|5|3|15|1|8|6|600|800|1000|1500|3000|5000|10000))\b", "", s, flags=re.I).strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        a = int(m.group(1))
        b = int(m.group(2))
        c = m.group(3)
        return (a * 3600) + (b * 60) + int(c) if c is not None else (a * 60) + b
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:\"|sec|secs|second|seconds|s)", s, re.I)
    if m:
        return int(round(float(m.group(1).replace(",", "."))))
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:'|min|mins|minute|minutes)", s, re.I)
    if m:
        return int(round(float(m.group(1).replace(",", ".")) * 60))
    return None


def _coach_distance_token_m(token):
    s = str(token or "").replace(",", ".")
    s = re.sub(r"\bz\s*[1-6]\b", "", s, flags=re.I).strip()
    s = re.sub(r"\b(?:tm|thm|t4|t\s*(?:10|5|3|15|1|8|6|600|800|1000|1500|3000|5000|10000))\b", "", s, flags=re.I).strip()
    total = 0.0
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(km|k|m)\b", s, flags=re.I):
        total += _ayc_like_meters(value, unit)
    return total if total > 0 else None


def _coach_suffix_duration_seconds(text, label, default_unit="s"):
    normalised = str(text or "").replace("”", '"').replace("“", '"').replace("″", '"').replace("’", "'").replace("‘", "'").replace("′", "'")
    pattern = rf"\b{re.escape(label)}\s*=?\s*(\d+(?:[.,]\d+)?)(?:\s*(min|mins|minute|minutes|sec|secs|second|seconds|s|m|\"|'))?"
    matches = list(re.finditer(pattern, normalised, re.I))
    if not matches:
        return 0
    match = matches[-1]
    try:
        value = float(match.group(1).replace(",", "."))
    except (TypeError, ValueError):
        return 0
    explicit_unit = match.group(2)
    unit = (explicit_unit or default_unit or "s").lower()
    if unit == "m":
        return 0
    if not explicit_unit and str(label or "").lower() in ("p", "sp"):
        unit = "s" if value > 10 else "min"
    if unit in ("min", "mins", "minute", "minutes", "'"):
        return int(round(value * 60))
    return int(round(value))


def _planned_easy_bookends_s(text, main_start, main_end):
    chunks = []
    offset = 0
    for chunk in re.split(r"\s*//\s*", text or ""):
        start = (text or "").find(chunk, offset)
        end = start + len(chunk) if start >= 0 else offset + len(chunk)
        chunks.append((start, end, chunk))
        offset = end

    before = 0
    after = 0
    for start, end, chunk in chunks:
        seconds = _coach_duration_token_seconds(chunk)
        if seconds is None:
            continue
        if end <= main_start:
            before += seconds
        elif start >= main_end:
            after += seconds
    return before, after


def _planned_easy_bookends_m(text, main_start, main_end):
    chunks = []
    offset = 0
    for chunk in re.split(r"\s*//\s*", text or ""):
        start = (text or "").find(chunk, offset)
        end = start + len(chunk) if start >= 0 else offset + len(chunk)
        chunks.append((start, end, chunk))
        offset = end

    before = 0.0
    after = 0.0
    for start, end, chunk in chunks:
        meters = _coach_distance_token_m(chunk)
        if meters is None:
            continue
        if end <= main_start:
            before += meters
        elif start >= main_end:
            after += meters
    return before, after


def _seconds_label_to_seconds(label):
    parts = [int(part) for part in str(label or "").split(":") if part.isdigit()]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] if parts else None


def _first_athlete_attr_value(athlete, names):
    for name in names:
        if hasattr(athlete, name):
            value = getattr(athlete, name, None)
            if value not in (None, ""):
                return name, value
    return None, None


def _watch_pr_seconds_from_attrs(athlete, names):
    name, value = _first_athlete_attr_value(athlete, names)
    if value in (None, ""):
        return None
    if str(name or "").endswith("_s"):
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            seconds = None
        return seconds if seconds and seconds > 0 else None
    try:
        return _parse_pr_time_to_seconds(str(value))
    except ValueError:
        return None


def _watch_t_reference_speeds(athlete):
    distances = {
        "TM": 42195.0,
        "THM": 21097.5,
        "T10": 10000.0,
        "T5": 5000.0,
        "T3": 3000.0,
        "T15": 1500.0,
        "T1": 1000.0,
        "T8": 800.0,
        "T6": 600.0,
        "T4": 400.0,
    }
    attr_names = {
        "TM": ["pr_tm_s", "pr_tm", "pr_marathon_s", "pr_marathon", "pr_m_s", "pr_m"],
        "THM": ["pr_thm_s", "pr_thm", "pr_half_marathon_s", "pr_half_marathon", "pr_hm_s", "pr_hm"],
        "T10": ["pr_10000_s", "pr_10000", "pr_10k_s", "pr_10k", "pr_t10_s", "pr_t10"],
        "T5": ["pr_5000_s", "pr_5000", "pr_5k_s", "pr_5k", "pr_t5_s", "pr_t5"],
        "T3": ["pr_3000_s", "pr_3000", "pr_3k_s", "pr_3k", "pr_t3_s", "pr_t3"],
        "T15": ["pr_1500_s", "pr_1500", "pr_t15_s", "pr_t15"],
        "T1": ["pr_1000_s", "pr_1000", "pr_t1_s", "pr_t1"],
        "T8": ["pr_800_s", "pr_800", "pr_t8_s", "pr_t8"],
        "T6": ["pr_600_s", "pr_600", "pr_t6_s", "pr_t6"],
        "T4": ["pr_t4_s", "pr_t4", "pr_400_s", "pr_400"],
    }
    speeds = {}
    for label, names in attr_names.items():
        seconds = _watch_pr_seconds_from_attrs(athlete, names)
        distance_m = distances.get(label)
        if seconds and distance_m:
            speeds[label] = distance_m / float(seconds)
    return speeds


def _watch_z_reference_speeds(athlete):
    try:
        raw = athlete.get_zone_speed_mps()
    except Exception:
        raw = getattr(athlete, "zone_speed_mps", {}) or {}
    speeds = {}
    if isinstance(raw, dict):
        for zone in ["1", "2", "3", "4", "5", "6"]:
            try:
                speed = float(raw.get(zone) or raw.get(str(zone)) or 0)
            except (TypeError, ValueError):
                speed = 0
            if speed > 0:
                speeds[f"Z{zone}"] = speed
    return speeds


def _closest_watch_label(speed_mps, references):
    if not speed_mps or not references:
        return ""
    return min(references.items(), key=lambda item: abs(float(item[1]) - float(speed_mps)))[0]


def _threshold_watch_label(speed_mps, references):
    if not speed_mps or not references:
        return ""
    thresholds = []
    for label, reference_speed in references.items():
        try:
            reference_speed = float(reference_speed)
        except (TypeError, ValueError):
            continue
        if reference_speed > 0:
            thresholds.append((reference_speed, label))
    thresholds.sort()
    selected = ""
    for reference_speed, label in thresholds:
        if float(speed_mps) + 1e-9 >= reference_speed:
            selected = label
        else:
            break
    return selected


def _km_label(value_m):
    km = float(value_m or 0) / 1000.0
    return f"{km:.1f}"


def _watch_split_display_speed(split, duration_s, distance_m):
    pace_s = _pace_label_seconds_per_km((split or {}).get("pace") or "")
    if pace_s and pace_s > 0:
        return 1000.0 / float(pace_s)
    return distance_m / duration_s if duration_s > 0 and distance_m > 0 else 0.0


def _watch_zone_totals_summary(athlete, splits):
    z_refs = _watch_z_reference_speeds(athlete)
    t_refs = _watch_t_reference_speeds(athlete)
    if not z_refs and not t_refs:
        return ""

    z_totals = {}
    t_totals = {}
    for split in splits or []:
        duration_s = float(split.get("duration_s") or _seconds_label_to_seconds(split.get("duration") or "") or 0)
        distance_m = float(split.get("distance_m") or 0)
        if duration_s <= 0 or distance_m <= 0:
            continue
        speed = _watch_split_display_speed(split, duration_s, distance_m)
        from core.views.polar_raw import lap_zone_paces
        z_label, _ = lap_zone_paces(distance_m, distance_m / speed * 1000, athlete) if speed > 0 else ("", "")
        if z_label == "Z0" and not getattr(athlete, "display_split_z0_z1", getattr(athlete, "split_z0_z1", False)):
            z_label = "Z1"
        t_label = _threshold_watch_label(speed, t_refs)
        if z_label:
            z_totals[z_label] = z_totals.get(z_label, 0.0) + distance_m
        if t_label:
            t_totals[t_label] = t_totals.get(t_label, 0.0) + distance_m

    lines = []
    if z_totals:
        zone_order = ["Z0", "Z1", "Z2", "Z3", "Z4", "Z5", "Z6"]
        lines.append(", ".join(f"{label} {_km_label(z_totals[label])}" for label in zone_order if z_totals.get(label)))
    if t_totals:
        t_order = ["TM", "THM", "T10", "T5", "T3", "T15", "T1", "T8", "T6", "T4"]
        lines.append(", ".join(f"{label} {_km_label(t_totals[label])}" for label in t_order if t_totals.get(label)))
    return "\n".join(lines)


def _watch_activity_zone_totals_from_samples(athlete, activities, split_m=50.0):
    if not athlete:
        return "", ""
    best = None
    for activity in activities or []:
        source, splits = _polar_splits_for_distance(activity.get("raw") or {}, split_m, max_count=None)
        if not splits:
            continue
        distance_m = float(activity.get("distance_m") or 0)
        if distance_m <= 0:
            distance_m = sum(float(split.get("distance_m") or 0) for split in splits)
        if best is None or distance_m > best["distance_m"]:
            best = {
                "activity_id": activity.get("id") or "",
                "distance_m": distance_m,
                "source": source,
                "splits": splits,
            }
    if not best:
        return "", ""
    return best["activity_id"], _watch_zone_totals_summary(athlete, best["splits"])


def _rep_times_text(splits, limit=40):
    times = [split.get("duration") for split in splits if split.get("duration")]
    if len(times) <= limit:
        return ", ".join(times)
    return ", ".join(times[:limit]) + f", +{len(times) - limit} more"


def _watch_split_brief(split):
    return {
        "label": split.get("label") or "",
        "distance_m": split.get("distance_m"),
        "duration": split.get("duration") or "",
        "pace": split.get("pace") or "",
    }


def _block_from_equal_splits(splits, start_index, distance_m):
    if not splits:
        return None
    try:
        split_m = float(splits[0].get("distance_m") or 0)
    except (TypeError, ValueError):
        split_m = 0.0
    if split_m <= 0:
        return None

    remaining = float(distance_m or 0)
    cursor = int(start_index)
    duration_s = 0.0
    used_m = 0.0
    while remaining > 0 and cursor < len(splits):
        split = splits[cursor]
        split_duration_s = _seconds_label_to_seconds(split.get("duration") or "")
        if split_duration_s is None:
            return None
        take_m = min(split_m, remaining)
        duration_s += float(split_duration_s) * (take_m / split_m)
        used_m += take_m
        remaining -= take_m
        cursor += 1

    if remaining > 1:
        return None
    return {
        "distance_m": round(used_m),
        "duration": _format_seconds_hms(round(duration_s)),
        "pace": _format_pace(duration_s, used_m),
        "start_m": round(start_index * split_m),
        "end_m": round(start_index * split_m + used_m),
        "next_index": cursor,
        "duration_s": duration_s,
    }


def _block_from_duration_splits(splits, start_index, duration_target_s):
    if not splits:
        return None
    try:
        split_m = float(splits[0].get("distance_m") or 0)
    except (TypeError, ValueError):
        split_m = 0.0
    if split_m <= 0:
        return None

    remaining = float(duration_target_s or 0)
    cursor = int(start_index)
    used_s = 0.0
    used_m = 0.0
    while remaining > 0 and cursor < len(splits):
        split = splits[cursor]
        split_duration_s = _seconds_label_to_seconds(split.get("duration") or "")
        if not split_duration_s:
            return None
        take_s = min(float(split_duration_s), remaining)
        used_s += take_s
        used_m += split_m * (take_s / float(split_duration_s))
        remaining -= take_s
        cursor += 1

    if remaining > 1:
        return None
    return {
        "distance_m": round(used_m),
        "duration": _format_seconds_hms(round(used_s)),
        "pace": _format_pace(used_s, used_m),
        "start_m": round(start_index * split_m),
        "end_m": round(start_index * split_m + used_m),
        "next_index": cursor,
        "duration_s": used_s,
    }


def _skip_duration_splits(splits, start_index, duration_target_s, label):
    if not duration_target_s:
        return {"next_index": int(start_index), "block": None}
    block = _block_from_duration_splits(splits, start_index, duration_target_s)
    if not block:
        return None
    return {
        "next_index": int(block["next_index"]),
        "block": {
            "type": "recovery",
            "label": label,
            "duration": block["duration"],
            "duration_s": block.get("duration_s") or "",
            "distance_m": block["distance_m"],
            "pace": block["pace"],
            "start_m": block["start_m"],
            "end_m": block["end_m"],
        },
    }


def _distance_at_elapsed(points, target_s):
    if not points:
        return None
    target_s = float(target_s or 0)
    points = sorted(points, key=lambda item: item[0])
    if target_s <= points[0][0]:
        return float(points[0][1])
    for index in range(1, len(points)):
        t1, d1 = points[index - 1]
        t2, d2 = points[index]
        if t2 < target_s:
            continue
        if t2 <= t1:
            return float(d2)
        return float(d1) + ((target_s - t1) / (t2 - t1)) * (float(d2) - float(d1))
    return float(points[-1][1])


def _elapsed_at_distance(points, target_m):
    if not points:
        return None
    target_m = float(target_m or 0)
    points = sorted(points, key=lambda item: item[0])
    if target_m <= points[0][1]:
        return float(points[0][0])
    for index in range(1, len(points)):
        t1, d1 = points[index - 1]
        t2, d2 = points[index]
        if d2 < target_m:
            continue
        if d2 <= d1:
            return float(t2)
        return float(t1) + ((target_m - d1) / (d2 - d1)) * (float(t2) - float(t1))
    return None


def _duration_block_from_points(points, start_s, duration_s):
    end_s = float(start_s or 0) + float(duration_s or 0)
    start_m = _distance_at_elapsed(points, start_s)
    end_m = _distance_at_elapsed(points, end_s)
    if start_m is None or end_m is None:
        return None
    used_m = max(0.0, end_m - start_m)
    return {
        "distance_m": round(used_m),
        "duration": _format_seconds_hms(round(duration_s)),
        "pace": _format_pace(duration_s, used_m),
        "start_m": round(start_m),
        "end_m": round(end_m),
        "duration_s": float(duration_s or 0),
    }


def _distance_block_from_points(points, start_s, distance_m):
    start_s = float(start_s or 0)
    distance_m = float(distance_m or 0)
    if distance_m <= 0:
        return None
    start_m = _distance_at_elapsed(points, start_s)
    if start_m is None:
        return None
    end_m = start_m + distance_m
    end_s = _elapsed_at_distance(points, end_m)
    if end_s is None or end_s <= start_s:
        return None
    duration_s = end_s - start_s
    return {
        "distance_m": round(distance_m),
        "duration": _format_seconds_hms(round(duration_s)),
        "pace": _format_pace(duration_s, distance_m),
        "start_m": round(start_m),
        "end_m": round(end_m),
        "start_s": round(start_s),
        "end_s": round(end_s),
        "duration_s": duration_s,
    }


def _candidate_sequences_from_duration_points(points, structure, activity_duration_s=None, max_sequences=3):
    if not points or not structure or structure.get("pattern_type") != "duration":
        return []
    pattern = structure.get("pattern_s") or []
    sets = int(structure.get("sets") or 0)
    if not pattern or sets <= 0:
        return []

    pause_s = int(structure.get("pause_s") or 0)
    set_pause_s = int(structure.get("set_pause_s") or 0)
    lead_in_s = int(structure.get("lead_in_s") or 0)
    lead_out_s = int(structure.get("lead_out_s") or 0)
    core_s = sets * sum(int(item or 0) for item in pattern)
    recovery_s = (sets * max(0, len(pattern) - 1) * pause_s) + (max(0, sets - 1) * set_pause_s)
    planned_total_s = lead_in_s + core_s + recovery_s + lead_out_s
    if planned_total_s <= 0:
        return []

    points = sorted(points, key=lambda item: item[0])
    final_time_s = float(activity_duration_s or points[-1][0] or 0)
    latest_start_s = max(0, min(180, int(final_time_s - planned_total_s + 60)))
    step_s = 5 if latest_start_s <= 60 else 10
    candidates = []

    for offset_s in range(0, latest_start_s + 1, step_s):
        cursor_s = float(offset_s)
        sequence = []
        recovery_blocks = []
        if offset_s > 0:
            pre_block = _duration_block_from_points(points, 0, offset_s)
            if pre_block and float(pre_block.get("distance_m") or 0) > 0:
                pre_block.update({"type": "recovery", "label": "extra before planned structure"})
                recovery_blocks.append(pre_block)
        if lead_in_s:
            lead_block = _duration_block_from_points(points, cursor_s, lead_in_s)
            if lead_block:
                lead_block.update({"type": "recovery", "label": "lead-in/easy"})
                recovery_blocks.append(lead_block)
            cursor_s += lead_in_s

        total_work_s = 0.0
        total_work_m = 0.0
        ok = True
        for set_number in range(1, sets + 1):
            for rep_number, duration_s in enumerate(pattern, start=1):
                block = _duration_block_from_points(points, cursor_s, duration_s)
                if not block:
                    ok = False
                    break
                block.update({
                    "set": set_number,
                    "rep": rep_number,
                    "planned_duration": _format_seconds_hms(int(duration_s)),
                })
                sequence.append(block)
                total_work_s += float(duration_s or 0)
                total_work_m += float(block.get("distance_m") or 0)
                cursor_s += float(duration_s or 0)

                if rep_number < len(pattern) and pause_s:
                    recovery = _duration_block_from_points(points, cursor_s, pause_s)
                    if recovery:
                        recovery.update({"type": "recovery", "label": f"Set {set_number} recovery after rep {rep_number}"})
                        recovery_blocks.append(recovery)
                    cursor_s += pause_s
            if not ok:
                break
            if set_number < sets and set_pause_s:
                recovery = _duration_block_from_points(points, cursor_s, set_pause_s)
                if recovery:
                    recovery.update({"type": "recovery", "label": f"Recovery between set {set_number} and {set_number + 1}"})
                    recovery_blocks.append(recovery)
                cursor_s += set_pause_s
        if not ok or not sequence:
            continue
        if lead_out_s:
            lead_out = _duration_block_from_points(points, cursor_s, lead_out_s)
            if lead_out:
                lead_out.update({"type": "recovery", "label": "lead-out/easy"})
                recovery_blocks.append(lead_out)
            cursor_s += lead_out_s
        if cursor_s > final_time_s + 30:
            continue
        trailing_s = final_time_s - cursor_s
        if trailing_s > 10:
            trailing = _duration_block_from_points(points, cursor_s, trailing_s)
            if trailing and float(trailing.get("distance_m") or 0) > 0:
                trailing.update({"type": "recovery", "label": "extra after planned structure"})
                recovery_blocks.append(trailing)
        candidates.append({
            "start_s": offset_s,
            "end_s": round(cursor_s),
            "start_m": sequence[0]["start_m"],
            "end_m": sequence[-1]["end_m"],
            "average_pace": _format_pace(total_work_s, total_work_m),
            "total_duration": _format_seconds_hms(round(total_work_s)),
            "recovery_blocks": recovery_blocks[:20],
            "blocks": sequence,
        })

    return sorted(candidates, key=lambda item: abs(float(item.get("start_s") or 0)))[:max_sequences]


def _candidate_sequences_from_distance_points(points, structure, activity_duration_s=None, max_sequences=3):
    if not points or not structure or structure.get("pattern_type") != "distance":
        return []
    pattern = structure.get("pattern_m") or []
    sets = int(structure.get("sets") or 0)
    if not pattern or sets <= 0:
        return []

    pause_s = int(structure.get("pause_s") or 0)
    set_pause_s = int(structure.get("set_pause_s") or 0)
    lead_in_m = float(structure.get("lead_in_m") or 0)
    lead_out_m = float(structure.get("lead_out_m") or 0)
    if not pause_s and not set_pause_s:
        return []

    points = sorted(points, key=lambda item: item[0])
    final_time_s = float(activity_duration_s or points[-1][0] or 0)
    total_distance_m = float(points[-1][1] or 0)

    start_s = _elapsed_at_distance(points, lead_in_m) if lead_in_m > 0 else 0.0
    if start_s is None:
        return []

    sequence = []
    recovery_blocks = []
    if lead_in_m > 0:
        lead_in = _duration_block_from_points(points, 0, start_s)
        if lead_in:
            lead_in.update({"type": "recovery", "label": "lead-in/easy"})
            recovery_blocks.append(lead_in)

    cursor_s = float(start_s)
    total_work_s = 0.0
    total_work_m = 0.0
    ok = True
    for set_number in range(1, sets + 1):
        for rep_number, distance_m in enumerate(pattern, start=1):
            block = _distance_block_from_points(points, cursor_s, distance_m)
            if not block:
                ok = False
                break
            block.update({"set": set_number, "rep": rep_number})
            sequence.append(block)
            total_work_s += float(block.get("duration_s") or 0)
            total_work_m += float(block.get("distance_m") or 0)
            cursor_s = float(block.get("end_s") or cursor_s)

            if rep_number < len(pattern) and pause_s:
                recovery = _duration_block_from_points(points, cursor_s, pause_s)
                if recovery:
                    recovery.update({"type": "recovery", "label": f"Set {set_number} recovery after rep {rep_number}"})
                    recovery_blocks.append(recovery)
                cursor_s += pause_s
        if not ok:
            break
        if set_number < sets and set_pause_s:
            recovery = _duration_block_from_points(points, cursor_s, set_pause_s)
            if recovery:
                recovery.update({"type": "recovery", "label": f"Recovery between set {set_number} and {set_number + 1}"})
                recovery_blocks.append(recovery)
            cursor_s += set_pause_s
    if not ok or not sequence or cursor_s > final_time_s + 30:
        return []

    if lead_out_m > 0:
        remaining_after_m = total_distance_m - float(sequence[-1].get("end_m") or 0)
        if remaining_after_m < (lead_out_m * 0.65):
            return []
        lead_out_end_s = _elapsed_at_distance(points, min(total_distance_m, float(sequence[-1].get("end_m") or 0) + lead_out_m))
        if lead_out_end_s and lead_out_end_s > cursor_s:
            lead_out = _duration_block_from_points(points, cursor_s, lead_out_end_s - cursor_s)
            if lead_out:
                lead_out.update({"type": "recovery", "label": "lead-out/easy"})
                recovery_blocks.append(lead_out)
            cursor_s = lead_out_end_s

    trailing_s = final_time_s - cursor_s
    if trailing_s > 10:
        trailing = _duration_block_from_points(points, cursor_s, trailing_s)
        if trailing and float(trailing.get("distance_m") or 0) > 0:
            trailing.update({"type": "recovery", "label": "extra after planned structure"})
            recovery_blocks.append(trailing)

    return [{
        "start_s": round(start_s),
        "end_s": round(cursor_s),
        "start_m": sequence[0]["start_m"],
        "end_m": sequence[-1]["end_m"],
        "average_pace": _format_pace(total_work_s, total_work_m),
        "total_duration": _format_seconds_hms(round(total_work_s)),
        "recovery_blocks": recovery_blocks[:20],
        "blocks": sequence,
    }][:max_sequences]


def _candidate_sequences_from_structure(splits, structure, max_sequences=6, activity_distance_m=None):
    if not splits or not structure:
        return []

    pattern = structure.get("pattern_m") or structure.get("pattern_s") or []
    sets = int(structure.get("sets") or 0)
    if not pattern or sets <= 0:
        return []
    pattern_type = structure.get("pattern_type") or ("duration" if structure.get("pattern_s") else "distance")

    try:
        split_m = float(splits[0].get("distance_m") or 0)
    except (TypeError, ValueError):
        split_m = 0.0
    if split_m <= 0:
        return []

    total_core_m = float(structure.get("core_distance_m") or 0)
    total_core_s = float(structure.get("core_duration_s") or 0)
    pause_s = int(structure.get("pause_s") or 0)
    set_pause_s = int(structure.get("set_pause_s") or 0)
    lead_in_s = int(structure.get("lead_in_s") or 0)
    lead_in_m = float(structure.get("lead_in_m") or 0)
    lead_out_m = float(structure.get("lead_out_m") or 0)
    try:
        total_activity_m = float(activity_distance_m or 0)
    except (TypeError, ValueError):
        total_activity_m = 0.0
    if total_activity_m <= 0:
        total_activity_m = len(splits) * split_m
    if total_core_m <= 0 and pattern_type == "distance":
        total_core_m = float(sets * sum(pattern))
    if total_core_s <= 0 and pattern_type == "duration":
        total_core_s = float(sets * sum(pattern))
    distance_for_window_m = total_core_m if total_core_m > 0 else (len(splits) * split_m * 0.75)
    max_start_index = (
        max(0, len(splits) - 1)
        if pattern_type == "duration"
        else max(0, int((total_activity_m - lead_out_m - distance_for_window_m) // split_m))
    )
    candidates = []

    for start_index in range(0, max_start_index + 1):
        cursor = start_index
        sequence = []
        recovery_blocks = []
        total_duration_s = 0.0
        ok = True

        lead_skip = _skip_duration_splits(splits, cursor, lead_in_s, "lead-in/easy")
        if lead_skip is None:
            continue
        cursor = int(lead_skip["next_index"])
        if lead_skip.get("block"):
            recovery_blocks.append(lead_skip["block"])

        for set_number in range(1, sets + 1):
            for rep_number, distance_m in enumerate(pattern, start=1):
                block = (
                    _block_from_duration_splits(splits, cursor, distance_m)
                    if pattern_type == "duration"
                    else _block_from_equal_splits(splits, cursor, distance_m)
                )
                if not block:
                    ok = False
                    break
                sequence.append({
                    "set": set_number,
                    "rep": rep_number,
                    "planned_duration": _format_seconds_hms(int(distance_m)) if pattern_type == "duration" else "",
                    "distance_m": block["distance_m"],
                    "duration": block["duration"],
                    "duration_s": block.get("duration_s") or "",
                    "pace": block["pace"],
                    "start_m": block["start_m"],
                    "end_m": block["end_m"],
                })
                total_duration_s += float(block.get("duration_s") or 0)
                cursor = int(block["next_index"])

                if rep_number < len(pattern) and pause_s:
                    skipped = _skip_duration_splits(splits, cursor, pause_s, f"Set {set_number} recovery after rep {rep_number}")
                    if skipped is None:
                        ok = False
                        break
                    cursor = int(skipped["next_index"])
                    if skipped.get("block"):
                        recovery_blocks.append(skipped["block"])
            if not ok:
                break
            if set_number < sets and set_pause_s:
                skipped = _skip_duration_splits(splits, cursor, set_pause_s, f"Recovery between set {set_number} and {set_number + 1}")
                if skipped is None:
                    ok = False
                    break
                cursor = int(skipped["next_index"])
                if skipped.get("block"):
                    recovery_blocks.append(skipped["block"])
        if not ok or not sequence:
            continue
        if pattern_type == "distance" and lead_out_m > 0:
            remaining_after_m = total_activity_m - float(sequence[-1].get("end_m") or 0)
            if remaining_after_m < (lead_out_m * 0.75):
                continue
        candidates.append({
            "start_m": round(start_index * split_m),
            "end_m": sequence[-1]["end_m"],
            "average_pace": _format_pace(total_duration_s, total_core_m or (sequence[-1]["end_m"] - sequence[0]["start_m"])),
            "total_duration": _format_seconds_hms(round(total_duration_s)),
            "recovery_blocks": recovery_blocks[:20],
            "blocks": sequence,
        })

    def _candidate_score(candidate):
        blocks = candidate.get("blocks") or []
        work_seconds = []
        for block in blocks:
            try:
                duration = float(block.get("duration_s") or _seconds_label_to_seconds(block.get("duration") or "") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            if duration > 0:
                work_seconds.append(duration)
        seconds = sum(work_seconds) if work_seconds else (_seconds_label_to_seconds(candidate.get("total_duration") or "") or 999999)
        if work_seconds:
            sorted_work = sorted(work_seconds)
            median_work = sorted_work[len(sorted_work) // 2]
            variability = sum(abs(duration - median_work) for duration in work_seconds) / float(len(work_seconds))
            first_outlier = max(0.0, work_seconds[0] - median_work) if len(work_seconds) > 2 else 0.0
        else:
            median_work = 0.0
            variability = 999999.0
            first_outlier = 999999.0

        recovery_seconds = []
        recovery_m = 0.0
        for block in candidate.get("recovery_blocks") or []:
            label = str(block.get("label") or "").lower()
            if "recovery after rep" not in label:
                continue
            try:
                duration = float(block.get("duration_s") or _seconds_label_to_seconds(block.get("duration") or "") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            if duration > 0:
                recovery_seconds.append(duration)
                try:
                    recovery_m += float(block.get("distance_m") or 0)
                except (TypeError, ValueError):
                    pass
        avg_recovery_s = sum(recovery_seconds) / float(len(recovery_seconds)) if recovery_seconds else 0.0
        recovery_penalty = abs(avg_recovery_s - float(pause_s)) if pause_s and avg_recovery_s else 0.0
        try:
            work_m = sum(float(block.get("distance_m") or 0) for block in blocks)
        except (TypeError, ValueError):
            work_m = 0.0
        work_speed = work_m / seconds if work_m > 0 and seconds > 0 else 0.0
        recovery_speed = recovery_m / sum(recovery_seconds) if recovery_m > 0 and recovery_seconds else 0.0
        contrast_penalty = 0.0
        if work_speed and recovery_speed:
            contrast_penalty = max(0.0, recovery_speed - (work_speed * 0.92)) * 100.0
        expected_start_m = lead_in_m if lead_in_m else (0.0 if lead_in_s else 2000.0)
        if lead_in_s:
            lead_blocks = candidate.get("recovery_blocks") or []
            if lead_blocks:
                expected_start_m = float(lead_blocks[0].get("start_m") or 0)
        start_penalty = abs(float(candidate.get("start_m") or 0) - expected_start_m) / max(split_m, 1.0)
        return (
            round(first_outlier, 3),
            round(variability, 3),
            round(contrast_penalty, 3),
            round(recovery_penalty, 3),
            round(start_penalty, 3),
            seconds,
        )

    return sorted(candidates, key=_candidate_score)[:max_sequences]


def _watch_activity_ai_payload(activity, planned_structure=None, max_splits=160):
    raw = activity.get("raw") or {}
    source, splits = _polar_splits_for_distance(raw, 100.0, max_count=max_splits)
    if not splits:
        source, splits = _polar_splits_for_distance(raw, 200.0, max_count=max_splits)
    if not splits:
        split_info = _polar_exercise_splits(raw)
        source = split_info.get("source") or ""
        splits = split_info.get("splits") or []

    split_payload = [_watch_split_brief(split) for split in splits[:max_splits]]
    candidate_sequences = []
    point_source = ""
    point_count = 0
    if planned_structure and planned_structure.get("pattern_type") in ("duration", "distance"):
        point_source, points = _time_distance_points_from_exercise(raw)
        point_count = len(points or [])
        if planned_structure.get("pattern_type") == "duration":
            candidate_sequences = _candidate_sequences_from_duration_points(
                points,
                planned_structure,
                activity_duration_s=activity.get("duration_seconds"),
            )
        else:
            candidate_sequences = _candidate_sequences_from_distance_points(
                points,
                planned_structure,
                activity_duration_s=activity.get("duration_seconds"),
            )
    payload = {
        "id": activity.get("id") or "",
        "start_time": activity.get("start_time") or "",
        "sport": activity.get("sport") or "",
        "duration": activity.get("duration_label") or activity.get("duration") or "",
        "duration_seconds": activity.get("duration_seconds"),
        "distance_m": round(activity.get("distance_m") or 0),
        "distance_km": activity.get("distance_km"),
        "avg_hr": activity.get("avg_hr"),
        "max_hr": activity.get("max_hr"),
        "split_source": source,
        "splits": split_payload,
        "splits_truncated": len(splits) > max_splits,
        "point_source": point_source,
        "point_count": point_count,
    }
    if planned_structure:
        payload["candidate_sequences"] = candidate_sequences or _candidate_sequences_from_structure(
            split_payload,
            planned_structure,
            activity_distance_m=activity.get("distance_m"),
        )
    return payload


def _clean_ai_suggestion_text(value, max_len=1800):
    text = str(value or "").strip()
    if len(text) > max_len:
        return text[:max_len].rstrip() + "..."
    return text


def _normalise_ai_watch_suggestion(data, fallback_activity_id=""):
    if not isinstance(data, dict):
        return None

    title = _clean_ai_suggestion_text(data.get("title") or "AI watch suggestion", max_len=180)
    summary = _clean_ai_suggestion_text(data.get("summary") or "", max_len=1800)
    if not summary:
        return None

    splits = []
    for index, item in enumerate(data.get("splits") or [], start=1):
        if not isinstance(item, dict):
            continue
        label = _clean_ai_suggestion_text(item.get("label") or f"Rep {index}", max_len=80)
        duration = _clean_ai_suggestion_text(item.get("duration") or item.get("time") or "", max_len=40)
        pace = _clean_ai_suggestion_text(item.get("pace") or "", max_len=40)
        try:
            distance_m = round(float(item.get("distance_m") or item.get("planned_m") or 0))
        except (TypeError, ValueError):
            distance_m = 0
        splits.append({
            "label": label,
            "distance_m": distance_m or "",
            "duration": duration,
            "pace": pace,
        })
        if len(splits) >= 80:
            break

    try:
        confidence = float(data.get("confidence"))
    except (TypeError, ValueError):
        confidence = None

    return {
        "mode": "ai",
        "activity_id": data.get("activity_id") or fallback_activity_id or "ai-watch-suggestion",
        "title": title,
        "summary": summary,
        "splits": splits,
        "confidence": confidence,
        "ai": True,
    }


def _pace_label_seconds_per_km(label):
    match = re.search(r"(\d{1,2}):(\d{2})(?=\s*/\s*km\b)", str(label or ""), flags=re.I)
    if not match:
        return None
    return (int(match.group(1)) * 60) + int(match.group(2))


def _split_with_inferred_watch_values(split):
    item = dict(split or {})
    duration_s = item.get("duration_s")
    if duration_s in (None, ""):
        duration_s = _seconds_label_to_seconds(item.get("duration") or "")
    try:
        duration_s = float(duration_s or 0)
    except (TypeError, ValueError):
        duration_s = 0.0

    try:
        distance_m = float(item.get("distance_m") or 0)
    except (TypeError, ValueError):
        distance_m = 0.0

    pace_s = _pace_label_seconds_per_km(item.get("pace") or "")
    inferred_m = 0.0
    if duration_s > 0 and pace_s and pace_s > 0:
        inferred_m = duration_s * 1000.0 / float(pace_s)
    if distance_m <= 0 and inferred_m > 0:
        distance_m = inferred_m
    elif distance_m > 0 and inferred_m > 0:
        conflict_ratio = abs(distance_m - inferred_m) / max(distance_m, inferred_m)
        if conflict_ratio > 0.35:
            distance_m = inferred_m

    if duration_s <= 0 and distance_m > 0 and pace_s and pace_s > 0:
        duration_s = distance_m * float(pace_s) / 1000.0

    if distance_m > 0:
        item["distance_m"] = distance_m
        rounded_m = int(round(distance_m))
        label = str(item.get("label") or "")
        if label and re.search(r"\d+(?:\.\d+)?\s*(?:km|k|m)\b", label, flags=re.I):
            replacement = f"{rounded_m}m"
            item["label"] = re.sub(r"\d+(?:\.\d+)?\s*(?:km|k|m)\b", replacement, label, count=1, flags=re.I)
    if duration_s > 0:
        item["duration_s"] = duration_s
    return item


def _ai_suggestion_total_splits(suggestion, activity_payloads):
    splits = [_split_with_inferred_watch_values(split) for split in (suggestion or {}).get("splits") or []]
    usable_splits = [
        split for split in splits
        if float(split.get("distance_m") or 0) > 0 and float(split.get("duration_s") or 0) > 0
    ]
    if not usable_splits:
        return []

    activity_id = (suggestion or {}).get("activity_id") or ""
    activity = None
    for candidate in activity_payloads or []:
        if activity_id and candidate.get("id") == activity_id:
            activity = candidate
            break
    if activity is None and activity_payloads:
        activity = activity_payloads[0]

    total = list(usable_splits)
    if activity:
        used_m = sum(float(split.get("distance_m") or 0) for split in usable_splits)
        used_s = sum(float(split.get("duration_s") or 0) for split in usable_splits)
        remaining_m = float(activity.get("distance_m") or 0) - used_m
        remaining_s = float(activity.get("duration_seconds") or 0) - used_s
        if remaining_m > 50 and remaining_s > 0:
            total.append({
                "label": "Unmatched easy/recovery",
                "distance_m": remaining_m,
                "duration": _format_seconds_hms(round(remaining_s)),
                "duration_s": remaining_s,
                "pace": _format_pace(remaining_s, remaining_m),
            })
    return total


def _candidate_blocks_as_splits(activity_payloads, expected_reps=0):
    best = None
    for activity in activity_payloads or []:
        for candidate in activity.get("candidate_sequences") or []:
            blocks = candidate.get("blocks") or []
            if expected_reps and len(blocks) != expected_reps:
                continue
            if not blocks:
                continue
            score = _seconds_label_to_seconds(candidate.get("total_duration") or "") or 999999
            if best is None or score < best["score"]:
                best = {
                    "score": score,
                    "activity_id": activity.get("id") or "",
                    "activity": activity,
                    "blocks": blocks,
                    "recovery_blocks": candidate.get("recovery_blocks") or [],
                }

    if not best:
        return "", [], []

    def _split_from_block(block, default_label="Rep"):
        set_number = block.get("set")
        rep_number = block.get("rep")
        planned_duration = block.get("planned_duration") or ""
        label = f"Set {set_number}, Rep {rep_number}" if set_number and rep_number else (block.get("label") or default_label)
        if planned_duration:
            label = f"{label} ({planned_duration})"
        return {
            "label": label,
            "distance_m": block.get("distance_m") or "",
            "duration": block.get("duration") or "",
            "duration_s": block.get("duration_s") or "",
            "pace": block.get("pace") or "",
        }

    splits = [_split_from_block(block) for block in best["blocks"]]
    total_splits = splits + [_split_from_block(block, default_label="Recovery") for block in best["recovery_blocks"]]
    used_m = sum(float(split.get("distance_m") or 0) for split in total_splits)
    used_s = sum(float(split.get("duration_s") or 0) for split in total_splits)
    activity = best.get("activity") or {}
    remaining_m = float(activity.get("distance_m") or 0) - used_m
    remaining_s = float(activity.get("duration_seconds") or 0) - used_s
    if remaining_m > 50 and remaining_s > 0:
        total_splits.append({
            "label": "Unmatched easy/recovery",
            "distance_m": remaining_m,
            "duration": _format_seconds_hms(round(remaining_s)),
            "duration_s": remaining_s,
            "pace": _format_pace(remaining_s, remaining_m),
        })
    return best["activity_id"], splits, total_splits


def _build_structured_watch_suggestion(plan_text, planned_structure, activity_payloads, athlete=None):
    expected_reps = int((planned_structure or {}).get("reps_total") or 0)
    if not expected_reps:
        return None

    activity_id, splits, total_splits = _candidate_blocks_as_splits(activity_payloads, expected_reps=expected_reps)
    if not splits:
        return None

    bits = [
        f"Planned: {plan_text}",
        f"Matched {len(splits)} work reps from the planned pattern",
    ]
    if planned_structure.get("lead_in_s"):
        bits.append(f"lead-in {_format_seconds_hms(int(planned_structure['lead_in_s']))}")
    if planned_structure.get("pause_s"):
        bits.append(f"recovery {_format_seconds_hms(int(planned_structure['pause_s']))} between reps")
    if planned_structure.get("set_pause_s"):
        bits.append(f"set recovery {_format_seconds_hms(int(planned_structure['set_pause_s']))}")
    if planned_structure.get("lead_out_s"):
        bits.append(f"lead-out {_format_seconds_hms(int(planned_structure['lead_out_s']))}")

    zone_totals = _watch_zone_totals_summary(athlete, total_splits) if athlete else ""
    return {
        "mode": "structured",
        "activity_id": activity_id or "structured-watch-suggestion",
        "title": "Structured workout match",
        "summary": " | ".join(bits),
        "splits": splits,
        "zone_totals": zone_totals,
        "confidence": 0.75,
        "ai": False,
    }


def _build_ai_watch_suggestion(plan_text, activities, athlete=None):
    if not plan_text:
        return None, "AI unavailable: no planned training text."
    if not activities:
        return None, "AI unavailable: no watch activities."

    planned_structure = _planned_interval_structure(plan_text)
    activity_payloads = [
        _watch_activity_ai_payload(activity, planned_structure=planned_structure)
        for activity in activities[:3]
    ]
    fallback_activity_id = activity_payloads[0].get("id") if activity_payloads else ""

    structured_suggestion = _build_structured_watch_suggestion(plan_text, planned_structure, activity_payloads, athlete=athlete)
    if structured_suggestion:
        return structured_suggestion, "Structured watch suggestion created."
    if planned_structure:
        expected_reps = int(planned_structure.get("reps_total") or 0)
        sample_activity_id, fallback_zone_totals = _watch_activity_zone_totals_from_samples(athlete, activities)
        diagnostics = []
        for activity in activity_payloads[:1]:
            split_count = len(activity.get("splits") or [])
            point_count = int(activity.get("point_count") or 0)
            point_source = activity.get("point_source") or activity.get("split_source") or "no sample source"
            diagnostics.append(f"sample source: {point_source}, points: {point_count}, 100m splits: {split_count}")
        diagnostic_text = f" | {'; '.join(diagnostics)}" if diagnostics else ""
        return {
            "mode": "structured_unmatched",
            "activity_id": sample_activity_id or fallback_activity_id or "structured-watch-unmatched",
            "title": "Structured workout match",
            "summary": (
                f"Planned: {plan_text} | Mila recognised {expected_reps} planned work reps, "
                f"but could not match them reliably from the watch samples yet.{diagnostic_text}"
            ),
            "splits": [],
            "zone_totals": fallback_zone_totals,
            "confidence": 0.2,
            "ai": False,
        }, "Structured watch match was inconclusive."

    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        return None, "AI unavailable: OPENAI_API_KEY is not set."

    model = (os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()
    system_prompt = (
        "You interpret running watch data for a coaching planner. "
        "Match the planned workout text against watch splits. "
        "The input may include warmup, cooldown and recovery jogging. "
        "Return only compact JSON. Do not invent exact precision when confidence is low."
    )
    user_payload = {
        "planned_workout": plan_text,
        "parsed_planned_structure": planned_structure,
        "activities": activity_payloads,
        "task": (
            "Detect whether the watch activity matches the planned workout. "
            "Handle flexible coach notation such as 3*(330m-330m-330m-1050m) z4 p30 sp2. "
            "If parsed_planned_structure is present, use it as the required structure. "
            "For example sets=3 and pattern_m=[330,330,330,1050] means 12 reps total, not 4 reps total. "
            "If pattern_s is present, the planned reps are time-based; report the detected distance, duration and pace per planned time block. "
            "pause_s and set_pause_s are recovery gaps; candidate_sequences already skip them between work reps/sets. "
            "Use recovery_blocks to judge plausibility, but do not report recovery blocks as work reps. "
            "Prefer candidate_sequences when available; choose the most plausible sequence or explain low confidence. "
            "Prefer set/rep summaries over listing every 100m split. "
            "If there is extra distance, label it as warmup/cooldown/recovery/dribble when likely. "
            "Return JSON with keys: title, summary, confidence, activity_id, splits. "
            "splits should list the relevant planned reps compactly, with label, distance_m, duration, pace. "
            "Do not collapse repeated sets into a single set."
        ),
    }
    body = json.dumps({
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }).encode("utf-8")

    request = Request(
        "https://api.openai.com/v1/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        message = f"AI unavailable: OpenAI returned HTTP {exc.code}."
        try:
            raw = exc.read().decode("utf-8")
            payload = json.loads(raw)
            detail = payload.get("error", {}).get("message") if isinstance(payload, dict) else ""
            if detail:
                message = f"{message} {detail}"
        except Exception:
            pass
        return None, message[:500]
    except URLError as exc:
        return None, f"AI unavailable: network error ({exc.reason})."
    except TimeoutError:
        return None, "AI unavailable: OpenAI request timed out."
    except (ValueError, OSError) as exc:
        return None, f"AI unavailable: OpenAI request failed ({exc})."

    try:
        content = payload["choices"][0]["message"]["content"]
        data = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError):
        return None, "AI unavailable: OpenAI response could not be parsed."

    suggestion = _normalise_ai_watch_suggestion(data, fallback_activity_id=fallback_activity_id)
    if not suggestion:
        return None, "AI unavailable: OpenAI response did not contain a usable suggestion."
    suggestion["splits"] = [_split_with_inferred_watch_values(split) for split in suggestion.get("splits") or []]

    expected_reps = int((planned_structure or {}).get("reps_total") or 0)
    has_candidate_totals = False
    if expected_reps:
        candidate_activity_id, candidate_splits, candidate_total_splits = _candidate_blocks_as_splits(activity_payloads, expected_reps=expected_reps)
        if candidate_splits:
            suggestion["splits"] = candidate_splits
            suggestion["zone_totals"] = _watch_zone_totals_summary(athlete, candidate_total_splits) if athlete else ""
            has_candidate_totals = True
            suggestion["activity_id"] = candidate_activity_id or suggestion.get("activity_id") or fallback_activity_id
            if len(candidate_splits) != len(data.get("splits") or []):
                suggestion["summary"] = (
                    f"{suggestion.get('summary') or ''} "
                    f"Mila kept the structured work-rep list at {len(candidate_splits)} reps from the planned pattern."
                ).strip()
    if athlete and not has_candidate_totals:
        ai_total_splits = _ai_suggestion_total_splits(suggestion, activity_payloads)
        if ai_total_splits:
            suggestion["zone_totals"] = _watch_zone_totals_summary(athlete, ai_total_splits)
    if athlete and not has_candidate_totals and not suggestion.get("zone_totals"):
        sample_activity_id, fallback_zone_totals = _watch_activity_zone_totals_from_samples(athlete, activities)
        if fallback_zone_totals:
            suggestion["zone_totals"] = fallback_zone_totals
            suggestion["activity_id"] = suggestion.get("activity_id") or sample_activity_id or fallback_activity_id
    return suggestion, "AI suggestion created."


def _build_plan_watch_suggestion(plan_text, activities, athlete=None):
    spec = _planned_rep_spec(plan_text)
    if not spec:
        distance_spec = _planned_single_distance_spec(plan_text)
        if not distance_spec:
            return None
        planned_m = float(distance_spec.get("distance_m") or 0)
        best_activity = None
        best_ratio = None
        for activity in activities or []:
            distance_m = float(activity.get("distance_m") or 0)
            duration_s = activity.get("duration_seconds")
            if distance_m <= 0 or not duration_s:
                continue
            ratio = abs(distance_m - planned_m) / max(distance_m, planned_m)
            if ratio <= 0.15 and (best_ratio is None or ratio < best_ratio):
                best_activity = activity
                best_ratio = ratio
        if not best_activity:
            return None
        distance_m = float(best_activity.get("distance_m") or planned_m)
        duration_s = best_activity.get("duration_seconds")
        splits = [{
            "label": "Total",
            "distance_m": round(distance_m),
            "duration": _format_seconds_hms(duration_s),
            "duration_s": duration_s,
            "pace": _format_pace(duration_s, distance_m),
        }]
        return {
            "mode": "direct_distance_activity",
            "activity_id": best_activity.get("id") or "",
            "title": "Mila distance activity match",
            "summary": (
                f"Planned: {plan_text} | Watch activity matched as one continuous run: "
                f"{distance_m / 1000.0:.2f} km in {_format_seconds_hms(duration_s)}."
            ),
            "splits": splits,
            "zone_totals": _watch_zone_totals_summary(athlete, splits) if athlete else "",
            "confidence": 0.95,
            "ai": False,
        }
    rep_distance = spec["distance_m"]
    reps = spec["reps"]
    loose_rep_activities = []
    for activity in activities:
        distance_m = activity.get("distance_m")
        duration_s = activity.get("duration_seconds")
        if distance_m is None or duration_s is None:
            continue
        if rep_distance * 0.75 <= distance_m <= rep_distance * 1.25:
            loose_rep_activities.append(activity)

    if len(loose_rep_activities) >= max(2, min(reps, 3)):
        loose_rep_activities = sorted(loose_rep_activities, key=lambda item: item.get("start_time") or "")[:reps]
        splits = []
        for index, activity in enumerate(loose_rep_activities, start=1):
            duration_s = activity.get("duration_seconds")
            distance_m = activity.get("distance_m") or rep_distance
            splits.append({
                "label": f"Rep {index}",
                "distance_m": round(distance_m),
                "duration": _format_seconds_hms(duration_s),
                "pace": _format_pace(duration_s, distance_m),
            })
        return {
            "mode": "rep_only",
            "title": f"Detected {len(splits)} separate reps around {int(round(rep_distance))}m",
            "summary": f"Planned: {plan_text} | Detected: {len(splits)} reps around {int(round(rep_distance))}m | Rep times: {_rep_times_text(splits)}",
            "splits": splits,
            "zone_totals": _watch_zone_totals_summary(athlete, splits) if athlete else "",
        }

    best = None
    for activity in activities:
        source, splits = _polar_splits_for_distance(activity.get("raw") or {}, rep_distance, max_count=reps)
        if not splits:
            continue
        score = min(len(splits), reps)
        if best is None or score > best["score"]:
            best = {"activity": activity, "source": source, "splits": splits, "score": score}
    if best:
        splits = best["splits"]
        return {
            "mode": "direct_distance_splits",
            "activity_id": best["activity"].get("id") or "",
            "title": f"Mila distance split analysis ({int(round(rep_distance))}m)",
            "summary": (
                f"Planned: {plan_text} | Mila split the watch activity into "
                f"{len(splits)} blocks of {int(round(rep_distance))}m from {best['source']}."
            ),
            "splits": splits,
            "zone_totals": _watch_zone_totals_summary(athlete, splits) if athlete else "",
            "confidence": 0.9,
            "ai": False,
        }
    sample_activity_id, fallback_zone_totals = _watch_activity_zone_totals_from_samples(athlete, activities)
    return {
        "mode": "unclear",
        "activity_id": sample_activity_id or "",
        "title": f"Planned {reps} x {int(round(rep_distance))}m, but no matching split source found",
        "summary": f"Planned: {plan_text} | Watch data found, but no distance/speed/route samples for {int(round(rep_distance))}m reps.",
        "splits": [],
        "zone_totals": fallback_zone_totals,
    }


def _should_use_direct_distance_splits(plan_text, activities):
    spec = _planned_rep_spec(plan_text)
    if not spec:
        distance_spec = _planned_single_distance_spec(plan_text)
        if not distance_spec or not activities:
            return False
        planned_m = float(distance_spec.get("distance_m") or 0)
        if planned_m <= 0:
            return False
        activity_m = max(float(activity.get("distance_m") or 0) for activity in activities or [])
        if activity_m <= 0:
            return False
        return abs(activity_m - planned_m) / max(activity_m, planned_m) <= 0.15
    if not spec or not activities:
        return False
    reps = int(spec.get("reps") or 0)
    rep_distance = float(spec.get("distance_m") or 0)
    planned_m = reps * rep_distance
    if reps <= 0 or rep_distance <= 0 or planned_m <= 0:
        return False
    activity_m = max(float(activity.get("distance_m") or 0) for activity in activities or [])
    if activity_m <= 0:
        return False
    distance_ratio = abs(activity_m - planned_m) / max(activity_m, planned_m)
    return distance_ratio <= 0.15 or reps >= 20


def _polar_config():
    return {
        "client_id": (os.environ.get("POLAR_CLIENT_ID") or "").strip(),
        "client_secret": (os.environ.get("POLAR_CLIENT_SECRET") or "").strip(),
        "redirect_uri": (os.environ.get("POLAR_REDIRECT_URI") or "").strip(),
    }


def _polar_missing_config(config):
    env_names = {
        "client_id": "POLAR_CLIENT_ID",
        "client_secret": "POLAR_CLIENT_SECRET",
        "redirect_uri": "POLAR_REDIRECT_URI",
    }
    return [env_names[key] for key, value in config.items() if not value]


def _polar_basic_auth_header(client_id, client_secret):
    raw = f"{client_id}:{client_secret}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _polar_json_request(url, *, method="GET", data=None, headers=None):
    body = None
    request_headers = dict(headers or {})
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            if not raw:
                return response.status, {}
            return response.status, json.loads(raw)
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"error": raw}
        return exc.code, payload
    except URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc


@login_required
@require_GET
def polar_integration_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    config = _polar_config()
    selected_target, polar_targets = _selected_polar_target(request)
    is_coach_polar_view = bool(request.user.is_staff or request.user.is_superuser)
    connection = selected_target["connection"] if selected_target else PolarConnection.objects.filter(user=request.user).first()
    sync_result = request.session.pop("polar_sync_result", None)
    steps_result = request.session.pop("polar_steps_result", None)
    splits_result = request.session.pop("polar_splits_result", None)
    v4_result = request.session.pop("polar_v4_result", None)
    return render(request, "core/polar_integration.html", {
        "connection": connection,
        "selected_target": selected_target,
        "polar_targets": polar_targets,
        "is_coach_polar_view": is_coach_polar_view,
        "missing_config": _polar_missing_config(config),
        "polar_error": request.GET.get("error", ""),
        "polar_connected": request.GET.get("connected") == "1",
        "sync_result": sync_result,
        "steps_result": steps_result,
        "splits_result": splits_result,
        "v4_result": v4_result,
    })


@login_required
@require_GET
def polar_connect_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    config = _polar_config()
    missing = _polar_missing_config(config)
    if missing:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Missing Polar configuration: ' + ', '.join(missing)})}")

    state = secrets.token_urlsafe(32)
    request.session["polar_oauth_state"] = state
    params = {
        "response_type": "code",
        "client_id": config["client_id"],
        "redirect_uri": config["redirect_uri"],
        "scope": "accesslink.read_all",
        "state": state,
    }
    return redirect(f"{POLAR_AUTHORIZATION_URL}?{urlencode(params)}")


@login_required
@require_GET
def polar_v4_connect_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    config = _polar_config()
    missing = _polar_missing_config(config)
    if missing:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Missing Polar configuration: ' + ', '.join(missing)})}")

    state = secrets.token_urlsafe(32)
    request.session["polar_oauth_state"] = state
    request.session["polar_oauth_flow"] = "v4"
    params = {
        "response_type": "code",
        "client_id": config["client_id"],
        "redirect_uri": config["redirect_uri"],
        "scope": "training_sessions:read",
        "state": state,
    }
    return redirect(f"{POLAR_V4_AUTHORIZATION_URL}?{urlencode(params)}")


def _polar_v4_callback(request, code, config):
    token_body = urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": config["redirect_uri"],
    }).encode("utf-8")
    token_headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": _polar_basic_auth_header(config["client_id"], config["client_secret"]),
    }

    try:
        token_status, token_payload = _polar_json_request(
            POLAR_V4_TOKEN_URL,
            method="POST",
            data=token_body,
            headers=token_headers,
        )
    except RuntimeError as exc:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Polar v4 token request failed: ' + str(exc)})}")

    if token_status >= 400:
        polar_message = ""
        if isinstance(token_payload, dict):
            polar_message = token_payload.get("error_description") or token_payload.get("error") or token_payload.get("message") or ""
        error_message = f"Polar v4 token request failed with status {token_status}."
        if polar_message:
            error_message = f"{error_message} {polar_message}"
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    access_token = token_payload.get("access_token", "")
    if not access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Polar v4 token response was incomplete.'})}")

    connection, _created = PolarConnection.objects.get_or_create(
        user=request.user,
        defaults={"member_id": f"mila-user-{request.user.id}"},
    )
    _save_polar_v4_token(connection, token_payload)
    return redirect(f"{reverse('polar_integration')}?connected=1")


def _polar_token_metadata(token_payload):
    """Keep diagnostic OAuth metadata, never bearer or refresh secrets."""
    if not isinstance(token_payload, dict):
        return {}
    secret_keys = {"access_token", "refresh_token", "client_secret", "id_token"}
    return {
        str(key): value
        for key, value in token_payload.items()
        if str(key).lower() not in secret_keys
    }


def _save_polar_v4_token(connection, token_payload):
    connection.v4_access_token = token_payload.get("access_token", "")
    refresh_token = token_payload.get("refresh_token", "")
    if refresh_token:
        connection.v4_refresh_token = refresh_token
    connection.v4_token_type = token_payload.get("token_type", "")
    connection.v4_expires_in = token_payload.get("expires_in")
    connection.v4_scope = token_payload.get("scope", "")
    connection.raw_v4_token_response = _polar_token_metadata(token_payload)
    connection.v4_connected_at = timezone.now()
    connection.status = PolarConnection.STATUS_CONNECTED
    connection.last_error = ""
    connection.save(update_fields=[
        "v4_access_token", "v4_refresh_token", "v4_token_type", "v4_expires_in",
        "v4_scope", "raw_v4_token_response", "v4_connected_at",
        "status", "last_error", "updated_at",
    ])


def _refresh_polar_v4_token(connection):
    if not connection or not connection.v4_refresh_token:
        return False, "No Polar v4 refresh token is available."
    config = _polar_config()
    missing = _polar_missing_config(config)
    if missing:
        return False, "Missing Polar configuration: " + ", ".join(missing)

    token_body = urlencode({
        "grant_type": "refresh_token",
        "refresh_token": connection.v4_refresh_token,
    }).encode("utf-8")
    token_headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": _polar_basic_auth_header(config["client_id"], config["client_secret"]),
    }
    try:
        token_status, token_payload = _polar_json_request(
            POLAR_V4_TOKEN_URL,
            method="POST",
            data=token_body,
            headers=token_headers,
        )
    except RuntimeError as exc:
        return False, str(exc)

    if token_status >= 400:
        polar_message = ""
        if isinstance(token_payload, dict):
            polar_message = token_payload.get("error_description") or token_payload.get("error") or token_payload.get("message") or ""
        message = f"Polar v4 refresh failed with status {token_status}."
        if polar_message:
            message = f"{message} {polar_message}"
        return False, message
    if not isinstance(token_payload, dict) or not token_payload.get("access_token"):
        return False, "Polar v4 refresh response did not contain an access token."
    _save_polar_v4_token(connection, token_payload)
    return True, ""


@login_required
@require_GET
def polar_callback_view(request):
    expected_state = request.session.pop("polar_oauth_state", "")
    oauth_flow = request.session.pop("polar_oauth_flow", "")
    received_state = request.GET.get("state", "")
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    if not expected_state or received_state != expected_state:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Polar authorization state did not match.'})}")

    code = request.GET.get("code", "")
    if not code:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': request.GET.get('error') or 'Polar did not return an authorization code.'})}")

    config = _polar_config()
    missing = _polar_missing_config(config)
    if missing:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Missing Polar configuration: ' + ', '.join(missing)})}")
    if oauth_flow == "v4":
        return _polar_v4_callback(request, code, config)

    token_body = urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": config["redirect_uri"],
    }).encode("utf-8")
    token_headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": _polar_basic_auth_header(config["client_id"], config["client_secret"]),
    }

    try:
        token_status, token_payload = _polar_json_request(
            POLAR_TOKEN_URL,
            method="POST",
            data=token_body,
            headers=token_headers,
        )
    except RuntimeError as exc:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Polar token request failed: ' + str(exc)})}")

    if token_status >= 400:
        polar_message = ""
        if isinstance(token_payload, dict):
            polar_message = token_payload.get("error_description") or token_payload.get("error") or ""
        error_message = f"Polar token request failed with status {token_status}."
        if polar_message:
            error_message = f"{error_message} {polar_message}"
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    access_token = token_payload.get("access_token", "")
    polar_user_id = str(token_payload.get("x_user_id") or "")
    if not access_token or not polar_user_id:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'Polar token response was incomplete.'})}")

    member_id = f"mila-user-{request.user.id}"
    register_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    register_status, register_payload = _polar_json_request(
        POLAR_REGISTER_USER_URL,
        method="POST",
        data={"member-id": member_id},
        headers=register_headers,
    )

    last_error = ""
    if not (200 <= int(register_status or 0) < 300) and register_status != 409:
        last_error = f"Polar user registration failed with status {register_status}."

    PolarConnection.objects.update_or_create(
        user=request.user,
        defaults={
            "member_id": member_id,
            "polar_user_id": polar_user_id,
            "access_token": access_token,
            "token_type": token_payload.get("token_type", ""),
            "expires_in": token_payload.get("expires_in"),
            "scope": token_payload.get("scope", ""),
            "status": PolarConnection.STATUS_ERROR if last_error else PolarConnection.STATUS_CONNECTED,
            "last_error": last_error,
            "raw_token_response": _polar_token_metadata(token_payload),
            "raw_user_response": register_payload if isinstance(register_payload, dict) else {},
            "connected_at": timezone.now(),
        },
    )

    if last_error:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': last_error})}")
    return redirect(f"{reverse('polar_integration')}?connected=1")


@login_required
@require_http_methods(["POST"])
def polar_sync_test_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    selected_target, _targets = _selected_polar_target(request)
    connection = selected_target["connection"] if selected_target else None
    if not connection or not connection.access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'No Polar account is connected yet.'})}")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.access_token}",
    }

    checks = [
        ("Exercises", _polar_exercises_url(include_detail=True)),
        ("Physical info", POLAR_PHYSICAL_INFO_URL),
        ("Daily activity", f"{POLAR_ACTIVITIES_URL}?{urlencode({'steps': 'false', 'activity_zones': 'false', 'inactivity_stamps': 'false'})}"),
    ]
    results = []
    error_message = ""
    for label, url in checks:
        try:
            status, payload = _polar_json_request(url, method="GET", headers=headers)
        except RuntimeError as exc:
            status = 0
            payload = {"error": str(exc)}

        if isinstance(payload, list):
            item_count = len(payload)
        elif isinstance(payload, dict) and isinstance(payload.get("exercises"), list):
            item_count = len(payload["exercises"])
        elif isinstance(payload, dict) and payload:
            item_count = 1
        else:
            item_count = 0

        pretty_payload = json.dumps(payload, indent=2, ensure_ascii=False)
        if len(pretty_payload) > 12000:
            pretty_payload = pretty_payload[:12000] + "\n... truncated ..."

        results.append({
            "label": label,
            "status": status,
            "item_count": item_count,
            "payload": pretty_payload,
        })

        if status >= 400 or status == 0:
            polar_message = ""
            if isinstance(payload, dict):
                polar_message = payload.get("error_description") or payload.get("error") or ""
            error_message = f"Polar {label.lower()} request failed with status {status}."
            if polar_message:
                error_message = f"{error_message} {polar_message}"
            break

    request.session["polar_sync_result"] = {"checks": results}

    if error_message:
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    connection.status = PolarConnection.STATUS_CONNECTED
    connection.last_error = ""
    connection.save(update_fields=["status", "last_error", "updated_at"])
    return redirect("polar_integration")


@login_required
@require_http_methods(["POST"])
def polar_steps_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    selected_target, _targets = _selected_polar_target(request)
    connection = selected_target["connection"] if selected_target else None
    if not connection or not connection.access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'No Polar account is connected yet.'})}")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.access_token}",
    }
    url = f"{POLAR_ACTIVITIES_URL}?{urlencode({'steps': 'false', 'activity_zones': 'false', 'inactivity_stamps': 'false'})}"
    try:
        status, payload = _polar_json_request(url, method="GET", headers=headers)
    except RuntimeError as exc:
        error_message = f"Polar steps request failed: {exc}"
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    if status >= 400:
        polar_message = ""
        if isinstance(payload, dict):
            polar_message = payload.get("error_description") or payload.get("error") or ""
        error_message = f"Polar steps request failed with status {status}."
        if polar_message:
            error_message = f"{error_message} {polar_message}"
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    rows = []
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            start_time = item.get("start_time") or ""
            steps = item.get("steps")
            if steps is None:
                continue
            rows.append({
                "date": start_time[:10] if start_time else "",
                "steps": int(steps),
            })

    rows = sorted(rows, key=lambda row: row["date"], reverse=True)[:21]
    values = [row["steps"] for row in rows]
    if values:
        average_steps = round(sum(values) / len(values))
        max_steps = max(values)
        min_steps = min(values)
    else:
        average_steps = max_steps = min_steps = 0

    request.session["polar_steps_result"] = {
        "status": status,
        "days": len(rows),
        "average_steps": average_steps,
        "max_steps": max_steps,
        "min_steps": min_steps,
        "rows": rows,
    }

    connection.status = PolarConnection.STATUS_CONNECTED
    connection.last_error = ""
    connection.save(update_fields=["status", "last_error", "updated_at"])
    return redirect("polar_integration")


@login_required
@require_http_methods(["POST"])
def polar_splits_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    selected_target, _targets = _selected_polar_target(request)
    connection = selected_target["connection"] if selected_target else None
    if not connection or not connection.access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'No Polar account is connected yet.'})}")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.access_token}",
    }
    try:
        status, payload = _polar_json_request(_polar_exercises_url(include_detail=True), method="GET", headers=headers)
    except RuntimeError as exc:
        error_message = f"Polar splits request failed: {exc}"
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    if status >= 400:
        polar_message = ""
        if isinstance(payload, dict):
            polar_message = payload.get("error_description") or payload.get("error") or ""
        error_message = f"Polar splits request failed with status {status}."
        if polar_message:
            error_message = f"{error_message} {polar_message}"
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    rows = []
    if isinstance(payload, list):
        rows = [_polar_exercise_splits(item) for item in payload if isinstance(item, dict)]

    request.session["polar_splits_result"] = {
        "status": status,
        "exercise_count": len(rows),
        "rows": rows,
    }
    connection.status = PolarConnection.STATUS_CONNECTED
    connection.last_error = ""
    connection.save(update_fields=["status", "last_error", "updated_at"])
    return redirect("polar_integration")


@login_required
@require_http_methods(["POST"])
def polar_v4_laps_test_view(request):
    if not _polar_access_allowed(request):
        return redirect("dashboard")
    selected_target, _targets = _selected_polar_target(request)
    connection = selected_target["connection"] if selected_target else None
    if not connection or not connection.access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'No Polar account is connected yet.'})}")
    if not connection.v4_access_token:
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': 'No Polar v4 account is connected yet. Use Connect Polar v4 first.'})}")

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.v4_access_token}",
    }
    # Samples provide the fine-grained speed/distance curve needed to detect
    # short efforts that are not represented by Polar's automatic laps.
    features = ["laps", "pause-times", "statistics", "zones", "samples"]
    today = date.today()
    checks = []
    found_sessions = []
    error_message = ""
    last_query = ""
    refreshed_v4_token = False
    date_formats = [
        ("date-time", "{day}T00:00:00"),
        ("date-time-ms", "{day}T00:00:00.000"),
        ("date-time-z", "{day}T00:00:00Z"),
        ("date-time-ms-z", "{day}T00:00:00.000Z"),
        ("date-time-offset", "{day}T00:00:00+00:00"),
        ("date-time-ms-offset", "{day}T00:00:00.000+00:00"),
        ("date-time-compact-offset", "{day}T00:00:00+0000"),
        ("date-only", "{day}"),
    ]

    for offset in range(0, 21):
        day = today - timedelta(days=offset)
        next_day = day + timedelta(days=1)
        for format_label, format_value in date_formats:
            from_value = format_value.format(day=day.isoformat())
            to_value = format_value.format(day=next_day.isoformat())
            params = [("from", from_value), ("to", to_value)]
            params.extend(("features", feature) for feature in features)
            url = f"{POLAR_V4_TRAINING_SESSIONS_URL}?{urlencode(params)}"
            last_query = url

            try:
                status, payload = _polar_json_request(url, method="GET", headers=headers)
            except RuntimeError as exc:
                status = 0
                payload = {"error": str(exc)}
            refreshed_this_request = False
            if status == 401 and not refreshed_v4_token:
                refreshed_v4_token = True
                refresh_ok, refresh_error = _refresh_polar_v4_token(connection)
                if refresh_ok:
                    refreshed_this_request = True
                    headers["Authorization"] = f"Bearer {connection.v4_access_token}"
                    try:
                        status, payload = _polar_json_request(url, method="GET", headers=headers)
                    except RuntimeError as exc:
                        status = 0
                        payload = {"error": str(exc)}
                else:
                    payload = {"error": refresh_error or "Polar v4 token refresh failed."}

            sessions = []
            if isinstance(payload, dict):
                sessions = payload.get("trainingSessions") or payload.get("training-sessions") or payload.get("sessions") or []
            elif isinstance(payload, list):
                sessions = payload
            if not isinstance(sessions, list):
                sessions = []

            manual_laps = 0
            auto_laps = 0
            lap_preview = []
            lap_preview_source = ""
            for session in sessions:
                if not isinstance(session, dict):
                    continue
                laps, auto = _polar_v4_laps_from_session(session)
                manual_laps += len(laps or []) if isinstance(laps, list) else 0
                auto_laps += len(auto or []) if isinstance(auto, list) else 0
                if len(lap_preview) < 30:
                    preview_laps = laps if laps else auto
                    if preview_laps:
                        lap_preview_source = "manual" if laps else "automatic"
                        lap_preview.extend(_polar_v4_lap_preview_rows(preview_laps, limit=30 - len(lap_preview)))

            polar_message = ""
            if isinstance(payload, dict):
                polar_message = payload.get("error_description") or payload.get("message") or payload.get("error") or ""

            checks.append({
                "date": day.isoformat(),
                "format": format_label,
                "status": status,
                "sessions": len(sessions),
                "manual_laps": manual_laps,
                "auto_laps": auto_laps,
                "refreshed": refreshed_this_request,
                "query": url,
            })

            date_parse_error = status == 400 and "from" in str(polar_message).lower() and "datetime" in str(polar_message).lower()
            if date_parse_error:
                continue

            if status >= 400 or status == 0:
                error_message = f"Polar v4 request failed with status {status}."
                if polar_message:
                    error_message = f"{error_message} {polar_message}"
                break

            if sessions:
                found_sessions = sessions
                pretty_payload = json.dumps(payload, indent=2, ensure_ascii=False)
                if len(pretty_payload) > 20000:
                    pretty_payload = pretty_payload[:20000] + "\n... truncated ..."
                request.session["polar_v4_result"] = {
                    "status": status,
                    "date": day.isoformat(),
                    "features": ", ".join(features),
                    "query": last_query,
                    "checks": checks,
                    "session_count": len(sessions),
                    "manual_laps": manual_laps,
                    "auto_laps": auto_laps,
                    "lap_preview_source": lap_preview_source,
                    "lap_preview": lap_preview,
                    "session_debug": "\n\n".join(_polar_v4_session_debug(session) for session in sessions[:3]),
                    "payload": pretty_payload,
                }
                break
            break
        if found_sessions or error_message:
            break

    if not found_sessions and not error_message and checks:
        all_date_parse_errors = all(
            int(check.get("status") or 0) == 400
            for check in checks
        )
        if all_date_parse_errors:
            error_message = "Polar v4 request failed: none of the tested datetime formats were accepted."

    if not found_sessions and not error_message:
        request.session["polar_v4_result"] = {
            "status": checks[-1]["status"] if checks else "",
            "date": "",
            "features": ", ".join(features),
            "query": last_query,
            "checks": checks,
            "session_count": 0,
            "manual_laps": 0,
            "auto_laps": 0,
            "payload": "No v4 training sessions found in the last 21 days.",
        }

    if error_message:
        request.session["polar_v4_result"] = {
            "status": checks[-1]["status"] if checks else 0,
            "date": checks[-1]["date"] if checks else "",
            "features": ", ".join(features),
            "query": last_query,
            "checks": checks,
            "session_count": 0,
            "manual_laps": 0,
            "auto_laps": 0,
            "payload": json.dumps(payload, indent=2, ensure_ascii=False) if "payload" in locals() else "",
        }
        connection.status = PolarConnection.STATUS_ERROR
        connection.last_error = error_message
        connection.save(update_fields=["status", "last_error", "updated_at"])
        return redirect(f"{reverse('polar_integration')}?{urlencode({'error': error_message})}")

    connection.status = PolarConnection.STATUS_CONNECTED
    connection.last_error = ""
    connection.save(update_fields=["status", "last_error", "updated_at"])
    return redirect("polar_integration")


def _polar_v4_laps_from_session(session):
    if not isinstance(session, dict):
        return [], []
    manual = []
    auto = []

    def collect_from_laps_obj(value):
        if not isinstance(value, dict):
            return
        laps = value.get("laps") or value.get("manualLaps") or value.get("manual-laps") or []
        auto_laps = value.get("autoLaps") or value.get("auto-laps") or []
        if isinstance(laps, list):
            manual.extend(laps)
        if isinstance(auto_laps, list):
            auto.extend(auto_laps)

    collect_from_laps_obj(session.get("laps"))
    exercises = session.get("exercises") if isinstance(session.get("exercises"), list) else []
    for exercise in exercises:
        if isinstance(exercise, dict):
            collect_from_laps_obj(exercise.get("laps"))
    return manual, auto


def _polar_v4_normalize_exercise_samples(exercise):
    """Convert v4 interval samples to the legacy sample shape used by Mila.

    Polar v4 returns ``samples`` as a dictionary containing typed arrays and
    an ``intervalMillis`` value.  The existing matching code accepts the
    older AccessLink shape (numeric sample type, recording rate and data), so
    normalize only the in-memory copy used for analysis.
    """
    if not isinstance(exercise, dict):
        return {}
    normalized = dict(exercise)
    source = exercise.get("samples")
    if not isinstance(source, dict):
        return normalized
    converted = []
    for sample in source.get("samples") or []:
        if not isinstance(sample, dict):
            continue
        sample_type = str(sample.get("type") or "").upper()
        if "DISTANCE" in sample_type:
            legacy_type = "10"
        elif "SPEED" in sample_type:
            legacy_type = "1"
        elif "HEART_RATE" in sample_type or sample_type in {"HR", "HEARTRATE"}:
            legacy_type = "0"
        else:
            continue
        try:
            interval_seconds = float(sample.get("intervalMillis") or 1000) / 1000.0
        except (TypeError, ValueError):
            interval_seconds = 1.0
        converted.append({
            "sample_type": legacy_type,
            "recording_rate": interval_seconds,
            "data": sample.get("values") or [],
            "source_type": sample_type,
        })
    normalized["samples"] = converted
    return normalized


def _polar_v4_sample_activities(sessions):
    """Expose v4 exercises as watch activities for the existing matcher."""
    activities = []
    for session in sessions or []:
        if not isinstance(session, dict):
            continue
        identifier = session.get("identifier") if isinstance(session.get("identifier"), dict) else {}
        session_id = identifier.get("id") or session.get("id") or "polar-v4"
        for index, raw_exercise in enumerate(session.get("exercises") or []):
            if not isinstance(raw_exercise, dict):
                continue
            exercise = _polar_v4_normalize_exercise_samples(raw_exercise)
            distance_m = exercise.get("distanceMeters", exercise.get("distance"))
            duration_ms = exercise.get("durationMillis") or exercise.get("duration")
            try:
                distance_m = float(distance_m) if distance_m is not None else None
            except (TypeError, ValueError):
                distance_m = None
            try:
                duration_s = float(duration_ms) / 1000.0 if duration_ms is not None else None
            except (TypeError, ValueError):
                duration_s = None
            if distance_m is None and duration_s is None:
                continue
            exercise["distance"] = distance_m
            if duration_s is not None:
                exercise["duration"] = f"PT{duration_s:g}S"
            activities.append({
                "id": f"polar-v4:{session_id}:{index}",
                "start_time": exercise.get("startTime") or session.get("startTime") or "",
                "sport": exercise.get("sport") or session.get("sport") or "",
                "duration_seconds": duration_s,
                "distance_m": distance_m,
                "distance_km": round(distance_m / 1000.0, 2) if distance_m is not None else None,
                "avg_hr": session.get("hrAvg"),
                "max_hr": session.get("hrMax"),
                "raw": exercise,
            })
    return activities


def _polar_v4_duration_label_from_millis(value):
    try:
        millis = float(value)
    except (TypeError, ValueError):
        return ""
    return _format_seconds_hms(round(millis / 1000.0))


def _polar_v4_pace_label(duration_millis, distance_m):
    try:
        seconds = float(duration_millis) / 1000.0
        distance_m = float(distance_m)
    except (TypeError, ValueError):
        return ""
    return _format_pace(seconds, distance_m) if seconds > 0 and distance_m > 0 else ""


def _polar_v4_lap_preview_rows(laps, limit=30):
    rows = []
    for index, lap in enumerate(laps or [], start=1):
        if not isinstance(lap, dict):
            continue
        duration = (
            _polar_v4_duration_label_from_millis(lap.get("durationMillis"))
            or _polar_v4_duration_label_from_millis(lap.get("duration"))
            or str(lap.get("duration") or "")
        )
        distance = lap.get("distanceMeters", lap.get("distance"))
        pace = _polar_v4_pace_label(lap.get("durationMillis") or lap.get("duration"), distance)
        rows.append({
            "index": index,
            "duration": duration or "-",
            "distance": f"{float(distance) / 1000.0:.2f} km" if distance not in (None, "") else "-",
            "pace": pace or "-",
        })
        if len(rows) >= limit:
            break
    return rows


def _polar_v4_split_from_lap(lap, index):
    if not isinstance(lap, dict):
        return None
    duration_millis = lap.get("durationMillis", lap.get("duration"))
    distance_m = lap.get("distanceMeters", lap.get("distance"))
    try:
        duration_s = float(duration_millis) / 1000.0
        distance_m = float(distance_m)
    except (TypeError, ValueError):
        return None
    if duration_s <= 0 or distance_m <= 0:
        return None
    return {
        "label": f"Lap {index}",
        "distance_m": round(distance_m),
        "duration": _format_seconds_hms(round(duration_s)),
        "duration_s": duration_s,
        "pace": _format_pace(duration_s, distance_m),
    }


def _polar_v4_activity_label(session):
    if not isinstance(session, dict):
        return "Polar v4 activity"
    start_time = session.get("startTime") or session.get("start_time") or ""
    sport = session.get("sport") or ""
    distance_m = session.get("distanceMeters") or session.get("distance")
    duration_ms = session.get("durationMillis") or session.get("duration")
    try:
        distance_label = f"{float(distance_m) / 1000.0:.2f} km"
    except (TypeError, ValueError):
        distance_label = ""
    duration_label = _polar_v4_duration_label_from_millis(duration_ms)
    bits = [str(item) for item in [start_time, sport, distance_label, duration_label] if item]
    return " | ".join(bits) or "Polar v4 activity"


def _build_polar_v4_lap_suggestion(plan_text, sessions, athlete=None):
    best = None
    for session in sessions or []:
        if not isinstance(session, dict):
            continue
        manual_laps, auto_laps = _polar_v4_laps_from_session(session)
        lap_source = "manual" if manual_laps else "automatic"
        source_laps = manual_laps or auto_laps
        if not source_laps:
            continue
        splits = []
        for index, lap in enumerate(source_laps, start=1):
            split = _polar_v4_split_from_lap(lap, index)
            if split:
                splits.append(split)
        if not splits:
            continue
        score = len(splits)
        if best is None or score > best["score"]:
            best = {
                "score": score,
                "session": session,
                "splits": splits,
                "lap_source": lap_source,
                "manual_count": len(manual_laps),
                "auto_count": len(auto_laps or []),
            }
    if not best:
        return None

    session = best["session"]
    identifier = session.get("identifier") if isinstance(session.get("identifier"), dict) else {}
    activity_id = identifier.get("id") or session.get("id") or "polar-v4-lap-suggestion"
    total_distance_m = sum(float(split.get("distance_m") or 0) for split in best["splits"])
    total_duration_s = sum(float(split.get("duration_s") or 0) for split in best["splits"])
    summary_bits = []
    if plan_text:
        summary_bits.append(f"Planned: {plan_text}")
    if best["lap_source"] == "manual":
        lap_summary = f"V4 manual laps: {best['manual_count']} laps"
        if best["auto_count"]:
            lap_summary += f", {best['auto_count']} auto laps available"
    else:
        lap_summary = (
            f"V4 automatic laps: {best['auto_count']} laps;"
            " automatic laps are used as a pace-based suggestion"
        )
    summary_bits.append(lap_summary)
    if total_distance_m > 0 and total_duration_s > 0:
        summary_bits.append(
            f"Total from laps: {total_distance_m / 1000.0:.2f} km in {_format_seconds_hms(round(total_duration_s))}"
        )
    summary_bits.append(_polar_v4_activity_label(session))
    return {
        "mode": "polar_v4_laps" if best["lap_source"] == "manual" else "polar_v4_auto_laps",
        "activity_id": f"polar-v4:{activity_id}",
        "title": "V4 lap suggestion" if best["lap_source"] == "manual" else "V4 automatic-lap suggestion",
        "summary": " | ".join(summary_bits),
        "splits": best["splits"],
        "zone_totals": _watch_zone_totals_summary(athlete, best["splits"]) if athlete else "",
        "confidence": 0.98 if best["lap_source"] == "manual" else 0.65,
        "ai": False,
        "lap_source": best["lap_source"],
    }


def _polar_v4_sessions_for_day(connection, target_date):
    if not connection or not connection.v4_access_token:
        return [], "No Polar v4 account is connected."
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.v4_access_token}",
    }
    next_day = target_date + timedelta(days=1)
    params = [
        ("from", f"{target_date.isoformat()}T00:00:00"),
        ("to", f"{next_day.isoformat()}T00:00:00"),
    ]
    for feature in ["laps", "pause-times", "statistics", "zones", "samples"]:
        params.append(("features", feature))
    url = f"{POLAR_V4_TRAINING_SESSIONS_URL}?{urlencode(params)}"
    try:
        status, payload = _polar_json_request(url, method="GET", headers=headers)
    except RuntimeError as exc:
        return [], f"Polar v4 sync failed: {exc}"
    if status == 401:
        refresh_ok, refresh_error = _refresh_polar_v4_token(connection)
        if refresh_ok:
            headers["Authorization"] = f"Bearer {connection.v4_access_token}"
            try:
                status, payload = _polar_json_request(url, method="GET", headers=headers)
            except RuntimeError as exc:
                return [], f"Polar v4 sync failed after refresh: {exc}"
        else:
            return [], refresh_error or "Polar v4 token refresh failed."
    if status >= 400:
        polar_message = ""
        if isinstance(payload, dict):
            polar_message = payload.get("error_description") or payload.get("message") or payload.get("error") or ""
        message = f"Polar v4 sync failed with status {status}."
        if polar_message:
            message = f"{message} {polar_message}"
        return [], message
    sessions = []
    if isinstance(payload, dict):
        sessions = payload.get("trainingSessions") or payload.get("training-sessions") or payload.get("sessions") or []
    elif isinstance(payload, list):
        sessions = payload
    return sessions if isinstance(sessions, list) else [], ""


def _polar_v4_session_debug(session):
    if not isinstance(session, dict):
        return "Session debug: session is not an object."

    def describe(value):
        if isinstance(value, list):
            return f"list({len(value)})"
        if isinstance(value, dict):
            return f"dict({len(value)})"
        if value is None:
            return "null"
        return type(value).__name__

    wanted = ("lap", "phase", "split", "segment", "pause", "zone", "route", "sample")
    matches = []

    def walk(value, path="", depth=0):
        if depth > 4:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = f"{path}.{key}" if path else str(key)
                if any(term in str(key).lower() for term in wanted):
                    matches.append(f"{child_path}: {describe(child)}")
                walk(child, child_path, depth + 1)
        elif isinstance(value, list):
            if value and depth < 4:
                walk(value[0], f"{path}[0]", depth + 1)

    walk(session)
    top_keys = ", ".join(sorted(str(key) for key in session.keys()))
    if not matches:
        matches.append("No lap/phase/split/segment/pause/zone/route/sample keys found.")
    return f"Top keys: {top_keys or '-'}\nCandidates:\n" + "\n".join(matches[:80])


def _polar_activity_debug_summary(raw):
    if not isinstance(raw, dict):
        return "Watch debug: raw activity is not an object."
    top_keys = sorted(str(key) for key in raw.keys())
    samples = raw.get("samples") if isinstance(raw.get("samples"), list) else []
    sample_bits = []
    for sample in samples:
        if not isinstance(sample, dict):
            continue
        sample_type = _polar_sample_type(sample) or "?"
        values = _polar_sample_values(sample)
        sample_bits.append(f"{sample_type}({len(values)})")

    interesting = []
    for key in [
        "laps", "manual_laps", "manual-laps", "automatic_laps", "automatic-laps",
        "phases", "segments", "split_times", "split-times", "zones", "heart_rate_zones",
        "route", "samples",
    ]:
        if key not in raw:
            continue
        value = raw.get(key)
        if isinstance(value, list):
            interesting.append(f"{key}: list({len(value)})")
        elif isinstance(value, dict):
            interesting.append(f"{key}: dict({len(value)})")
        elif value is None:
            interesting.append(f"{key}: null")
        else:
            interesting.append(f"{key}: {type(value).__name__}")

    compact_keys = ", ".join(top_keys[:40])
    if len(top_keys) > 40:
        compact_keys += f", +{len(top_keys) - 40} more"
    return (
        "Watch debug:\n"
        f"top keys: {compact_keys or '-'}\n"
        f"samples: {', '.join(sample_bits) if sample_bits else 'not found'}\n"
        f"lap/phase candidates: {', '.join(interesting) if interesting else 'not found'}"
    )


def _watch_plan_is_clear_mismatch(plan_text, activities, suggestion):
    """Only flag differences that are large enough to be unambiguous."""
    if not plan_text or not activities:
        return False
    suggestion = suggestion or {}
    if suggestion.get("mode") in {"structured_unmatched", "unclear"}:
        return True
    try:
        confidence = float(suggestion.get("confidence"))
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None and confidence < 0.35:
        return True
    structure = _planned_interval_structure(plan_text)
    if structure:
        expected_reps = int(structure.get("reps_total") or 0)
        detected_reps = len(suggestion.get("splits") or [])
        if expected_reps and detected_reps:
            allowed_difference = max(1, round(expected_reps * 0.35))
            if abs(expected_reps - detected_reps) > allowed_difference:
                return True
    distance_spec = _planned_single_distance_spec(plan_text)
    if distance_spec:
        planned_m = float(distance_spec.get("distance_m") or 0)
        measured = [float(item.get("distance_m") or 0) for item in activities]
        measured = [value for value in measured if value > 0]
        if planned_m > 0 and measured:
            closest_m = min(measured, key=lambda value: abs(value - planned_m))
            if abs(closest_m - planned_m) / max(closest_m, planned_m) > 0.4:
                return True
    return False


def _watch_activities_for_plan(plan_text, activities):
    """Keep another sport on the same day out of the plan interpretation."""
    activities = list(activities or [])
    if not activities:
        return []
    text = str(plan_text or "").lower()
    cycling_planned = any(term in text for term in ("cycling", "bike", "biking", "fiets", "fietsen"))

    def sport(activity):
        return str(activity.get("sport") or "").upper()

    if cycling_planned:
        selected = [activity for activity in activities if any(term in sport(activity) for term in ("CYCL", "BIKE"))]
    else:
        selected = [activity for activity in activities if any(term in sport(activity) for term in ("RUN", "JOG"))]
    return selected or activities


def _watch_v4_sessions_for_plan(plan_text, sessions):
    sessions = list(sessions or [])
    if not sessions:
        return []
    text = str(plan_text or "").lower()
    cycling_planned = any(term in text for term in ("cycling", "bike", "biking", "fiets", "fietsen"))

    def sport(session):
        return str(
            session.get("sport") or session.get("sportId") or session.get("sport-id")
            or session.get("detailedSportInfo") or session.get("detailed-sport-info") or ""
        ).upper()

    if cycling_planned:
        selected = [session for session in sessions if any(term in sport(session) for term in ("CYCL", "BIKE"))]
    else:
        selected = [session for session in sessions if any(term in sport(session) for term in ("RUN", "JOG"))]
    return selected or sessions


def _watch_quantile(values, fraction):
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def _watch_pace_pattern_suggestion(activity, athlete=None):
    """Detect sustained faster sections from the raw one-second speed curve."""
    raw = activity.get("raw") or {}
    speed_sample = _polar_sample_map(raw).get("1")
    if not speed_sample:
        return None
    rate = _polar_sample_rate(speed_sample)
    raw_speeds = _polar_sample_values(speed_sample)
    speeds = []
    last = 0.0
    for value in raw_speeds:
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = last
        if value < 0 or value > 40:
            value = last
        speeds.append(value)
        last = value
    if len(speeds) < 120:
        return None

    # An 11-second moving average removes brief GPS spikes without erasing a
    # 20-30 second acceleration such as a fast 100 metres.
    radius = max(2, round(5 / rate))
    prefix = [0.0]
    for speed in speeds:
        prefix.append(prefix[-1] + speed)
    smooth = []
    for index in range(len(speeds)):
        start = max(0, index - radius)
        end = min(len(speeds), index + radius + 1)
        smooth.append((prefix[end] - prefix[start]) / max(1, end - start))

    moving = [speed for speed in smooth if speed >= 4]
    if len(moving) < 120:
        return None
    easy_speed = _watch_quantile(moving, 0.3)
    fast_speed = _watch_quantile(moving, 0.9)
    separation = fast_speed - easy_speed
    if separation < max(1.5, easy_speed * 0.12):
        return None
    threshold = easy_speed + separation * 0.58

    runs = []
    run_start = None
    for index, speed in enumerate(smooth + [0.0]):
        is_fast = index < len(smooth) and speed >= threshold
        if is_fast and run_start is None:
            run_start = index
        elif not is_fast and run_start is not None:
            runs.append([run_start, index])
            run_start = None

    # Join very short threshold dips within one acceleration.
    merged = []
    max_gap = max(1, round(10 / rate))
    for start, end in runs:
        if merged and start - merged[-1][1] <= max_gap:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    min_points = max(1, round(12 / rate))
    max_points = max(1, round(8 * 60 / rate))
    fast_runs = [(start, end) for start, end in merged if min_points <= end - start <= max_points]
    if not 3 <= len(fast_runs) <= 30:
        return None

    def block(label, start, end):
        duration_s = max(rate, (end - start) * rate)
        distance_m = sum(max(0.0, speed) * 1000.0 / 3600.0 * rate for speed in speeds[start:end])
        return {
            "label": label,
            "distance_m": round(distance_m),
            "duration": _format_seconds_hms(round(duration_s)),
            "duration_s": duration_s,
            "pace": _format_pace(duration_s, distance_m) if distance_m > 0 else "",
        }

    fast_blocks = [block(f"Fast {index}", start, end) for index, (start, end) in enumerate(fast_runs, 1)]
    recovery_blocks = [
        block(f"Recovery {index}", fast_runs[index - 1][1], fast_runs[index][0])
        for index in range(1, len(fast_runs))
        if fast_runs[index][0] > fast_runs[index - 1][1]
    ]
    fast_distances = [item["distance_m"] for item in fast_blocks]
    fast_durations = [item["duration_s"] for item in fast_blocks]
    recovery_distances = [item["distance_m"] for item in recovery_blocks]
    median_fast_m = _watch_quantile(fast_distances, 0.5)
    median_fast_s = _watch_quantile(fast_durations, 0.5)
    median_recovery_m = _watch_quantile(recovery_distances, 0.5) if recovery_distances else 0
    fast_distance_spread = (
        _watch_quantile(fast_distances, 0.8) - _watch_quantile(fast_distances, 0.2)
    ) / max(1, median_fast_m)
    fast_duration_spread = (
        _watch_quantile(fast_durations, 0.8) - _watch_quantile(fast_durations, 0.2)
    ) / max(1, median_fast_s)
    recovery_spread = 0.0
    if len(recovery_distances) >= 3:
        recovery_spread = (
            _watch_quantile(recovery_distances, 0.8) - _watch_quantile(recovery_distances, 0.2)
        ) / max(1, median_recovery_m)

    # A real repeating fartlek may vary slightly, but a collection ranging
    # from a few seconds to several minutes is ordinary pace variation rather
    # than a reconstructable workout structure.
    if fast_distance_spread > 0.65 or fast_duration_spread > 0.65 or recovery_spread > 1.0:
        return None
    confidence = 0.76 if max(fast_distance_spread, fast_duration_spread) <= 0.35 else 0.62
    summary = f"Detected {len(fast_blocks)} sustained faster sections of about {round(median_fast_m)} m / {_format_seconds_hms(round(median_fast_s))}"
    if median_recovery_m:
        summary += f", with about {round(median_recovery_m)} m recovery between them"
    summary += ". Reconstructed from pace changes; review before use."
    return {
        "mode": "alternative_pace_pattern",
        "activity_id": activity.get("id") or "alternative-watch-pattern",
        "title": "Alternative plan from pace pattern",
        "summary": summary,
        "splits": fast_blocks,
        # Only the faster sections are displayed; totals over just these
        # sections would look like totals for the complete workout.
        "zone_totals": "",
        "confidence": confidence,
        "alternative": True,
        "ai": False,
    }


def _build_alternative_watch_suggestion(activities, v4_sessions=None, athlete=None):
    """Reconstruct a workout concept from watch data, without using the plan."""
    suggestion = _build_polar_v4_lap_suggestion("", v4_sessions or [], athlete=athlete)
    if suggestion:
        suggestion.update({
            "mode": "alternative_reconstruction", "title": "Alternative plan from watch laps",
            "summary": "Reconstructed from Polar manual laps. Review the blocks before using this suggestion.",
            "confidence": 0.85, "alternative": True,
        })
        return suggestion
    patterns = [
        pattern for pattern in (
            _watch_pace_pattern_suggestion(activity, athlete=athlete)
            for activity in activities or []
        ) if pattern
    ]
    if patterns:
        return max(patterns, key=lambda item: (item.get("confidence") or 0, len(item.get("splits") or [])))
    candidates = []
    for activity in activities or []:
        split_info = _polar_exercise_splits(activity.get("raw") or {})
        splits = split_info.get("splits") or []
        # AccessLink distance/speed samples are converted to automatic kilometre
        # splits. Those are useful for analysis, but do not describe workout
        # blocks and must not be presented as a reconstructed plan.
        source = split_info.get("source") or ""
        reliable_splits = splits if source not in {"distance samples", "speed samples", "route"} else []
        candidates.append((len(reliable_splits), float(activity.get("distance_m") or 0), activity, reliable_splits, source))
    if not candidates:
        return None
    _count, _distance, activity, splits, source = max(candidates, key=lambda item: (item[0], item[1]))
    if not splits:
        distance_m = float(activity.get("distance_m") or 0)
        duration_s = float(activity.get("duration_seconds") or 0)
        if distance_m <= 0 or duration_s <= 0:
            return None
        splits = [{"label": "Continuous block", "distance_m": round(distance_m),
                   "duration": _format_seconds_hms(round(duration_s)), "duration_s": duration_s,
                   "pace": _format_pace(duration_s, distance_m)}]
        source, confidence = "activity total (no reliable lap structure found)", 0.35
    else:
        confidence = 0.75 if len(splits) >= 3 else 0.6
    total_m = sum(float(split.get("distance_m") or 0) for split in splits)
    total_s = sum(float(split.get("duration_s") or 0) for split in splits)
    summary = f"Reconstructed {len(splits)} block{'s' if len(splits) != 1 else ''} from {source or 'watch data'}"
    if total_m > 0 and total_s > 0:
        summary += f" | {total_m / 1000.0:.2f} km in {_format_seconds_hms(round(total_s))}"
    summary += ". Review the blocks before using this suggestion."
    return {"mode": "alternative_reconstruction", "activity_id": activity.get("id") or "alternative-watch-reconstruction",
            "title": "Alternative plan from watch data", "summary": summary, "splits": splits,
            "zone_totals": _watch_zone_totals_summary(athlete, splits) if athlete else "",
            "confidence": confidence, "alternative": True, "ai": False}


@login_required
@require_GET
def polar_activity_suggestions_view(request):
    athlete_id = (request.GET.get("athlete") or "").strip()
    day = (request.GET.get("date") or "").strip()
    planned_text = (request.GET.get("planned") or "").strip()
    alternative_requested = request.GET.get("alternative") == "1"
    try:
        target_date = date.fromisoformat(day)
    except Exception:
        return JsonResponse({"ok": False, "message": "Invalid date.", "activities": []}, status=400)

    athlete, connection = _polar_connection_for_athlete_request(request, athlete_id)
    if not athlete:
        return JsonResponse({"ok": False, "message": "Athlete not found.", "activities": []}, status=404)
    if not _polar_access_allowed(request, athlete):
        return JsonResponse({"ok": False, "message": "Polar access is disabled for this athlete.", "activities": []}, status=403)
    if not connection or not connection.access_token:
        return JsonResponse({"ok": False, "message": "No watch is connected for this athlete.", "activities": []})

    url = _polar_exercises_url(include_detail=True)
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {connection.access_token}",
    }
    try:
        status, payload = _polar_json_request(url, method="GET", headers=headers)
    except RuntimeError as exc:
        return JsonResponse({"ok": False, "message": f"Watch sync failed: {exc}", "activities": []})

    if status >= 400:
        polar_message = ""
        if isinstance(payload, dict):
            polar_message = payload.get("error_description") or payload.get("error") or ""
        message = f"Watch sync failed with status {status}."
        if polar_message:
            message = f"{message} {polar_message}"
        return JsonResponse({"ok": False, "message": message, "activities": []})

    activities = []
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            start_time = str(item.get("start_time") or "")
            if start_time[:10] != target_date.isoformat():
                continue
            duration_s = _polar_duration_seconds(item.get("duration") or "")
            distance_m = item.get("distance")
            try:
                distance_m = float(distance_m) if distance_m is not None else None
            except (TypeError, ValueError):
                distance_m = None
            heart_rate = item.get("heart_rate") if isinstance(item.get("heart_rate"), dict) else {}
            activities.append({
                "id": item.get("id") or "",
                "start_time": start_time,
                "sport": item.get("sport") or item.get("detailed_sport_info") or "",
                "duration": item.get("duration") or "",
                "duration_seconds": duration_s,
                "duration_label": _format_seconds_hms(duration_s),
                "distance_m": distance_m,
                "distance_km": round(distance_m / 1000.0, 2) if distance_m is not None else None,
                "avg_hr": heart_rate.get("average"),
                "max_hr": heart_rate.get("maximum"),
                "calories": item.get("calories"),
                "running_index": item.get("running_index"),
                "raw": item,
            })

    activities.sort(key=lambda item: item.get("start_time") or "")
    analysis_activities = _watch_activities_for_plan(planned_text, activities)
    v4_sessions, v4_status = _polar_v4_sessions_for_day(connection, target_date)
    analysis_v4_sessions = _watch_v4_sessions_for_plan(planned_text, v4_sessions)
    # v4 samples use a different response shape.  Normalize them into the
    # same activity format as the older AccessLink endpoint so the existing
    # structured matcher and AI prompt can use the higher-resolution curve.
    v4_sample_activities = _polar_v4_sample_activities(analysis_v4_sessions)
    if v4_sample_activities:
        # Prefer the v4 representation when available; combining it with the
        # older endpoint would analyze the same workout twice.
        analysis_activities = _watch_activities_for_plan(planned_text, v4_sample_activities)
    v4_plan_suggestion = _build_polar_v4_lap_suggestion(planned_text, analysis_v4_sessions, athlete=athlete)
    if alternative_requested:
        alternative_suggestion = _build_alternative_watch_suggestion(
            analysis_activities, v4_sessions=analysis_v4_sessions, athlete=athlete
        )
        return JsonResponse({
            "ok": bool(alternative_suggestion),
            "message": "" if alternative_suggestion else "The watch data was not detailed enough to reconstruct an alternative plan.",
            "alternative_suggestion": alternative_suggestion,
            "activities": [],
        })
    if not activities and not v4_plan_suggestion and not v4_sample_activities:
        return JsonResponse({
            "ok": True,
            "message": v4_status or "No watch activities found for this day.",
            "activities": [],
        })
    plan_suggestion = None
    ai_status = ""
    if planned_text:
        if _should_use_direct_distance_splits(planned_text, analysis_activities):
            plan_suggestion = _build_plan_watch_suggestion(planned_text, analysis_activities, athlete=athlete)
            ai_status = "Mila direct distance split analysis created."
        if not plan_suggestion:
            plan_suggestion, ai_status = _build_ai_watch_suggestion(planned_text, analysis_activities, athlete=athlete)
        if not plan_suggestion:
            plan_suggestion = _build_plan_watch_suggestion(planned_text, analysis_activities, athlete=athlete)
    plan_mismatch = _watch_plan_is_clear_mismatch(planned_text, analysis_activities, plan_suggestion)
    if plan_mismatch and plan_suggestion:
        plan_suggestion["plan_mismatch"] = True
        plan_suggestion["title"] = "❌ " + str(plan_suggestion.get("title") or "Plan mismatch")
    response_activities = []
    for activity in activities:
        cleaned = dict(activity)
        cleaned.pop("raw", None)
        response_activities.append(cleaned)
    watch_debug = [_polar_activity_debug_summary(activity.get("raw") or {}) for activity in activities[:3]]
    if v4_status and activities:
        watch_debug.append(f"Polar v4: {v4_status}")
    return JsonResponse({
        "ok": True,
        "message": "",
        "activities": response_activities,
        "v4_plan_suggestion": v4_plan_suggestion,
        "plan_suggestion": plan_suggestion,
        "ai_status": ai_status,
        "plan_mismatch": plan_mismatch,
        "mismatch_message": "❌ Watch data does not match the planned training closely enough.",
        "watch_debug": watch_debug,
    })


@login_required
@require_GET
def polar_type_a_ayc_view(request):
    """Return the same Type A Polar output used by Polar Integration for AYC."""
    athlete_id = (request.GET.get("athlete") or "").strip()
    day = (request.GET.get("date") or "").strip()
    try:
        target_date = date.fromisoformat(day)
    except ValueError:
        return JsonResponse({"ok": False, "message": "Invalid date."}, status=400)

    athlete, connection = _polar_connection_for_athlete_request(request, athlete_id)
    if not athlete:
        return JsonResponse({"ok": False, "message": "Athlete not found."}, status=404)
    if not _polar_access_allowed(request, athlete):
        return JsonResponse({"ok": False, "message": "Polar access is disabled for this athlete."}, status=403)
    if not connection or not connection.v4_access_token:
        return JsonResponse({"ok": False, "message": "No Polar v4 connection for this athlete."})

    sessions, status_message = _polar_v4_sessions_for_day(connection, target_date)
    if status_message:
        return JsonResponse({"ok": False, "message": status_message})
    from .polar_raw import translate, translate_model_b
    model = (request.GET.get("model") or "A").strip().upper()
    if model not in {"A", "B"}:
        model = "A"
    results = translate(sessions, 5, "A", athlete) if model == "A" else translate_model_b(sessions, 5, athlete)
    return JsonResponse({
        "ok": True,
        "message": "" if results else "No Polar training found for this day.",
        "results": results,
        "model": model,
    })


@login_required
@require_http_methods(["GET", "POST"])
def garmin_type_c_ayc_view(request, model="C"):
    """Use this athlete's saved Garmin FIT laps with Watch B's matcher."""
    athlete_id = (request.GET.get("athlete") or "").strip()
    day = (request.GET.get("date") or "").strip()
    try:
        target_date = date.fromisoformat(day)
    except ValueError:
        return JsonResponse({"ok": False, "message": "Invalid date.", "results": []}, status=400)

    athlete = None
    if athlete_id.isdigit():
        if request.user.is_staff or request.user.is_superuser:
            athlete = _filter_owned(Athlete.objects.all(), request).filter(id=int(athlete_id)).first()
        else:
            own_athlete = _athlete_for_user(request.user)
            if own_athlete and own_athlete.id == int(athlete_id):
                athlete = own_athlete
    if not athlete:
        return JsonResponse({"ok": False, "message": "Athlete not found.", "results": []}, status=404)

    from .athlete_identity import _is_ayc_coach_user
    show_diagnostics = _is_ayc_coach_user(request.user)
    suggestion = request.GET.get('suggestion', '').strip()
    chat_messages = None
    chat_input = request.POST.get('chat') if request.method == 'POST' else request.GET.get('chat')
    if chat_input:
        try:
            raw = chat_input
            if len(raw) > 10000:
                raise ValueError
            chat_messages = json.loads(raw)
            if (not isinstance(chat_messages, list) or not 1 <= len(chat_messages) <= 12
                    or any(not isinstance(m, dict) or m.get('role') not in ('user','assistant')
                           or not isinstance(m.get('content'), str) or not 1 <= len(m['content']) <= 1500
                           for m in chat_messages) or chat_messages[-1]['role'] != 'user'):
                raise ValueError
            chat_messages = [{k:m[k] for k in ('role','content')} for m in chat_messages]
        except (ValueError, TypeError, KeyError):
            return JsonResponse({'ok':False,'message':'Please send a shorter message.','results':[]},status=400)
    guided = bool(suggestion or chat_messages)
    from core.watch_alternatives import requested_time_reps
    from core.watch_processing import match_mixed_distance_chat, mixed_distance_chat_request
    from core.watch_distance_sequence import apply_distance_sequence, requested_distance_sequence
    confirmation_scope = [request.user.pk, athlete.pk, day, model,
                          request.GET.get('suggestion_session')]
    stored_confirmation = request.session.get('watch_time_confirmation') or {}
    confirmation_token = request.POST.get('time_confirmation', '')
    if (chat_messages and re.fullmatch(r"(?:ja|yes|zeker|ok)[.!]?",
            chat_messages[-1]['content'].strip(), re.I)
            and stored_confirmation.get('scope') == confirmation_scope):
        # Also support pages opened before the confirmation buttons were deployed.
        chat_messages[-1] = {'role':'user', 'content':stored_confirmation['request']}
        confirmation_token = confirmation_token or stored_confirmation['token']
    elif chat_messages and not confirmation_token:
        request.session.pop('watch_time_confirmation', None)
    local_time_request = requested_time_reps(chat_messages)
    chat_text = chat_messages[-1]['content'] if chat_messages else ''
    local_mixed_request = mixed_distance_chat_request(chat_text)
    local_distance_sequence = requested_distance_sequence(chat_text)
    local_request = local_time_request or local_mixed_request or local_distance_sequence
    requested_structure = None
    if suggestion:
        from core.watch_ai_structure import parse_structure_suggestion
        try:
            requested_structure = parse_structure_suggestion(suggestion)
        except ValueError as exc:
            return JsonResponse({'ok':False, 'message':str(exc), 'results':[]}, status=400)
    day_start = timezone.make_aware(datetime.combine(target_date, time.min), timezone.get_current_timezone())
    day_end = day_start + timedelta(days=1)
    saved_activities = list(GarminActivity.objects.filter(
        athlete=athlete,
        activity_start__gte=day_start,
        activity_start__lt=day_end,
    ).only("id", "activity_start", "original_filename", "parsed_data", "raw_file").order_by("activity_start", "id"))
    from core.models import GarminActivitySummary
    from types import SimpleNamespace
    from .polar_raw import duration as watch_duration
    from core.watch_alternative import alternative_part
    summary_results = []
    uploaded_activities = tuple(saved_activities)
    for received in GarminActivitySummary.objects.filter(athlete=athlete, activity_date=target_date).order_by("activity_start", "id"):
        # Prefer full FIT data when the same recording was also uploaded manually.
        if any(saved.activity_start and abs((saved.activity_start - received.activity_start).total_seconds()) < 1
               and received.distance_m is not None
               and (saved.parsed_data or {}).get("total_distance_m") is not None
               and abs(float(saved.parsed_data["total_distance_m"]) - received.distance_m) <= 1
               for saved in uploaded_activities):
            continue
        parsed = received.analysis_data or {}
        alt_part = alternative_part(athlete, parsed.get('activity_metrics') or {}, received.duration_s,
                                    parsed.get('laps') if isinstance(parsed.get('laps'), list) else None)
        if alt_part is not None:
            if parsed.get('lap_data_status') in {
                    'timer_data_unavailable', 'inconsistent_timer_total', 'incomplete_lap_coverage'}:
                alt_part['analysis_note'] += (
                    ' Recorded laps could not be verified: timer data or lap coverage is incomplete.'
                    ' Only the activity total is offered; no interval structure is inferred.')
                alt_part['alternative_laps'] = []
            summary_results.append({
                'name': f'Garmin activity {received.activity_id}',
                'garmin_attributions': [garmin_label(received.device_name)],
                'activity_metrics': parsed.get('activity_metrics', {}),
                'start': timezone.localtime(received.activity_start).isoformat(),
                'distance': f'{received.distance_m:g}' if received.distance_m is not None else 'NA',
                'duration': watch_duration(received.duration_s * 1000) if received.duration_s is not None else 'NA',
                'parts': [alt_part],
            })
            continue  # Non-running distance must never enter running recognition/loads.
        has_distance_laps = any(isinstance(lap, dict) and lap.get('distance') is not None
                                for lap in (parsed.get('laps') or []))
        if parsed.get("laps") and (parsed.get("total_distance_m") is not None or has_distance_laps):
            # Older stored details lack total_timer_s; retain the received
            # Garmin summary duration without modifying the stored payload.
            if parsed.get('total_timer_s') is None and received.duration_s is not None:
                parsed = dict(parsed, total_timer_s=received.duration_s)
                if len(parsed['laps']) == 1 and parsed['laps'][0].get('timer_time') is None:
                    original = parsed['laps'][0]
                    wall = original.get('elapsed_time')
                    if isinstance(wall,(int,float)) and 0 < received.duration_s <= wall:
                        parsed['laps'] = [dict(original,timer_time=received.duration_s,
                            paused_time=wall-received.duration_s)]
            saved_activities.append(SimpleNamespace(activity_start=received.activity_start,
                original_filename=f"Garmin activity {received.activity_id}", parsed_data=parsed, raw_file=b"",
                garmin_attribution=garmin_label(received.device_name)))
        else:
            if parsed:
                detail_message = "Activity Details have been received, but usable lap data is missing."
                if parsed.get("lap_data_status") == "no_lap_markers":
                    detail_message = "Activity Details have been received. Garmin supplied no recorded lap boundaries for this activity."
                elif parsed.get("lap_data_status") in {"missing_distance", "available_time_only"}:
                    detail_message = "Garmin supplied no total distance. For an indoor or non-running activity this can be normal. Available activity and heart-rate measurements are shown above; no running distance is estimated."
                    if not parsed.get('activity_metrics'):
                        detail_message += " No sport/heart-rate measurements are stored for this delivery. Resend Activity Details or upload the original FIT file to inspect those measurements."
                elif parsed.get("lap_data_status") == "incomplete_lap_coverage":
                    detail_message = "Activity Details have been received, but the measured samples do not cover all lap boundaries. No incomplete workout analysis is offered."
                if parsed.get("details_received_at"):
                    detail_message += " Last detail delivery: " + str(parsed["details_received_at"]) + "."
                detail_status = "details_without_usable_laps"
            else:
                detail_message = "Only the activity summary is stored for this recording. No Activity Details have been stored yet, including after any resend request."
                detail_status = "summary_only"
            summary_results.append({"name": f"Garmin activity {received.activity_id}",
                "garmin_attributions": [garmin_label(received.device_name)],
                "detail_status": detail_status,
                "activity_metrics": parsed.get("activity_metrics",{}),
                "start": timezone.localtime(received.activity_start).isoformat(),
                "distance": f"{received.distance_m:g}" if received.distance_m is not None else "NA",
                "duration": watch_duration(received.duration_s * 1000) if received.duration_s is not None else "NA",
                "parts": [{"description_label": "Activity summary",
                           "description": detail_message,
                           "manual": [], "auto": []}]})
    sessions = []
    session_exercises = []
    for saved in saved_activities:
        parsed = saved.parsed_data if isinstance(saved.parsed_data, dict) else {}
        session_data = parsed.get("session") if isinstance(parsed.get("session"), dict) else {}
        # Older FIT previews retained Session.sport under its raw field number.
        is_fit_cycling = session_data.get("field_5") == 2 or str(session_data.get("sport", "")).upper() == "CYCLING"
        human = parsed.get("human") if isinstance(parsed.get("human"), dict) else {}
        laps = parsed.get("laps") if isinstance(parsed.get("laps"), list) else []
        heart_rate_samples = parsed.get("heart_rate_samples") if isinstance(parsed.get("heart_rate_samples"), list) else []
        if is_fit_cycling and not parsed.get("power_fields_v2"):
            # Earlier FIT readers decoded cadence as session power.
            session_data = {k: v for k, v in session_data.items() if k not in ("avg_power", "max_power")}
        if (not heart_rate_samples or (is_fit_cycling and not parsed.get("power_fields_v2"))) and saved.raw_file:
            try:
                _, fit_raw = fit_bytes_from_upload(saved.original_filename, saved.raw_file)
                reparsed = parse_fit(fit_raw)
                heart_rate_samples = reparsed.get("heart_rate_samples") or []
                if is_fit_cycling:
                    session_data.update(reparsed.get("session") or {})
                if not laps or is_fit_cycling:
                    laps = reparsed.get("laps") or []
            except (ValueError, OSError, struct.error):
                pass
        polar_laps = []
        elapsed_ms = 0
        for lap in laps:
            if not isinstance(lap, dict):
                continue
            distance_m = lap.get("distance") if not is_fit_cycling else 0
            duration_s = lap.get("elapsed_time") or lap.get("timer_time")
            try:
                distance_m = float(distance_m)
                duration_s = float(duration_s)
            except (TypeError, ValueError):
                continue
            if distance_m < 0 or duration_s <= 0:
                continue
            wall_duration_ms = round(duration_s * 1000)
            timer_s = lap.get('timer_time')
            if isinstance(timer_s, (int,float)) and not isinstance(timer_s,bool) and math.isfinite(timer_s) and 0 < timer_s <= duration_s:
                active_s = timer_s
            else:
                active_s = duration_s
            duration_ms = round(active_s * 1000)
            elapsed_ms += wall_duration_ms
            normalized_lap = {
                "distanceMeters": distance_m,
                "durationMillis": duration_ms,
                "splitTimeMillis": elapsed_ms,
                **({k: lap[k] for k in ("avg_power", "max_power") if k in lap} if is_fit_cycling else {}),
                "elapsedDurationMillis": wall_duration_ms,
            }
            for source_key, target_key in (("timer_time", "timerDurationMillis"),
                                           ("moving_time", "movingDurationMillis"),
                                           ("paused_time", "pausedDurationMillis")):
                value = lap.get(source_key)
                if isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= duration_s:
                    normalized_lap[target_key] = round(value * 1000)
            if "timerDurationMillis" in normalized_lap:
                normalized_lap["pausedDurationMillis"] = max(0, wall_duration_ms - normalized_lap["timerDurationMillis"])
            if lap.get("lap_trigger") is not None:
                normalized_lap["lapTrigger"] = lap["lap_trigger"]
            if lap.get("intensity") is not None:
                normalized_lap["lapIntensity"] = lap["intensity"]
            if lap.get("avg_heart_rate") is not None:
                normalized_lap["heartRate"] = lap["avg_heart_rate"]
            lap_start = lap.get("start_time")
            if heart_rate_samples:
                try:
                    if lap_start:
                        lap_start = datetime.fromisoformat(str(lap_start).replace("Z", "+00:00"))
                    elif saved.activity_start:
                        # Some FIT files omit lap.start_time. Anchor the lap to
                        # the saved activity start plus preceding lap durations
                        # so its record-level HR samples still map to this lap.
                        lap_start = saved.activity_start + timedelta(milliseconds=elapsed_ms - wall_duration_ms)
                    else:
                        lap_start = None
                    lap_samples = []
                    for sample in heart_rate_samples if lap_start else []:
                        if not isinstance(sample, dict) or sample.get("timestamp") is None:
                            continue
                        try:
                            sample_time = datetime.fromisoformat(str(sample["timestamp"]).replace("Z", "+00:00"))
                            offset_ms = round((sample_time - lap_start).total_seconds() * 1000)
                            if 0 <= offset_ms < wall_duration_ms and sample.get("heart_rate") is not None:
                                lap_samples.append({
                                    "timeMillis": elapsed_ms - wall_duration_ms + offset_ms,
                                    "heartRate": sample["heart_rate"],
                                })
                        except (TypeError, ValueError):
                            continue
                    normalized_lap["heartRateSamples"] = lap_samples
                except (TypeError, ValueError):
                    pass
            polar_laps.append(normalized_lap)
        if not polar_laps and not is_fit_cycling:
            continue
        distance_m = session_data.get("total_distance") or parsed.get("total_distance_m")
        elapsed_s = session_data.get("total_elapsed_time") or parsed.get("total_elapsed_s")
        if distance_m is None:
            distance_m = sum(lap["distanceMeters"] for lap in polar_laps)
        if elapsed_s is None:
            elapsed_s = sum(lap["durationMillis"] for lap in polar_laps) / 1000
        timer_s = session_data.get('total_timer_time') or parsed.get('total_timer_s')
        if isinstance(timer_s,(int,float)) and not isinstance(timer_s,bool) and math.isfinite(timer_s) and 0 < timer_s <= float(elapsed_s):
            active_s = timer_s
        else:
            active_s = sum(lap['durationMillis'] for lap in polar_laps) / 1000
        activity_start = saved.activity_start
        if activity_start:
            activity_start = timezone.localtime(activity_start).isoformat()
        garmin_attribution = getattr(saved, "garmin_attribution", "") or fit_garmin_label(
            parsed.get("file_id"), parsed.get("coros_mcp_label"),
        )
        garmin_attributions = [garmin_attribution] if garmin_attribution else []
        if is_fit_cycling:
            from .polar_raw import lap_rows, number
            from core.cycling_power import power_fields
            metrics = {"sport": "CYCLING", "average_hr": session_data.get("avg_heart_rate"), **power_fields(session_data)}
            measured_laps = [
                {"elapsed_time": lap["elapsedDurationMillis"] / 1000,
                 "avg_heart_rate": number(row["average_hr"]), "hr_tail": row["hr_tail"],
                 "timer_time": lap["durationMillis"] / 1000, **power_fields(lap)}
                for lap, row in zip(polar_laps, lap_rows(polar_laps))
            ]
            summary_results.append({
                "is_fit_upload": isinstance(saved, GarminActivity),
                "garmin_attributions": garmin_attributions,
                "name": saved.original_filename or "FIT activity",
                "start": activity_start or human.get("activity_start", ""),
                "distance": f"{float(distance_m):g}",
                "duration": watch_duration(float(elapsed_s) * 1000),
                "activity_metrics": metrics,
                "parts": [alternative_part(athlete, metrics, elapsed_s, measured_laps)],
            })
            continue
        session = {
            "is_fit_upload": isinstance(saved, GarminActivity),
            "garmin_attributions": garmin_attributions,
            "name": saved.original_filename or "Garmin activity",
            "startTime": activity_start or human.get("activity_start", ""),
            "distanceMeters": distance_m,
            "durationMillis": active_s * 1000,
            "elapsedDurationMillis": float(elapsed_s) * 1000,
            "laps": {"laps": polar_laps},
        }
        sessions.append(session)
        session_exercises.append(session)

    if not sessions:
        return JsonResponse({
            "ok": True,
            "message": "" if summary_results else "No Garmin activities found for this day.",
            "results": summary_results,
            "model": model,
        })

    if chat_messages and not local_mixed_request and not local_distance_sequence:
        selected_session = next((s for s in sessions if s.get('startTime','') == request.GET.get('suggestion_session')),None)
        if selected_session:
            from core.views.garmin import ai_allowed, fit_ai_allowed
            permitted = fit_ai_allowed(athlete) if selected_session.get('is_fit_upload') else ai_allowed(athlete)
            if permitted:
                from copy import copy
                from django.http import QueryDict
                from django.core.cache import cache
                import hashlib
                key = 'watch-edit:' + hashlib.sha256(str((request.user.pk,athlete.pk,day,model,
                    selected_session['startTime'])).encode()).hexdigest()
                baseline = cache.get(key) if len(chat_messages) > 1 else None
                if baseline is None and any(m['role'] == 'assistant' and 'Validated proposal:' in m['content'] for m in chat_messages):
                    return JsonResponse({'ok':False,'results':[], 'message':
                        'The previous preview is no longer available for a safe partial edit. Reopen Garmin to start again.'})
                if baseline is None:
                    measured_request = copy(request)
                    measured_request.method = 'GET'
                    measured_request.GET = request.GET.copy()
                    measured_request.GET.pop('chat',None)
                    measured_request.GET.pop('suggestion',None)
                    measured_request.GET['preview'] = 'measured'
                    measured_request.POST = QueryDict('')
                    measured = json.loads(garmin_type_c_ayc_view(measured_request,model=model).content)
                    baseline = next((r for r in measured.get('results',[]) if r.get('start') == selected_session['startTime']),None)
                if baseline and len(baseline.get('parts',[])) == 1:
                    from core.watch_distance_edit import propose_distance_edit
                    edited = propose_distance_edit(baseline['parts'][0],chat_messages)
                    if edited and edited.get('distance_edit_rejected'):
                        return JsonResponse({'ok':False,'results':[],
                            'message':'The requested distance does not fit the existing repetitions. No laps or other blocks were changed.'})
                    if edited:
                        from copy import deepcopy
                        result = deepcopy(baseline)
                        result['parts'] = [edited]
                        cache.set(key,result,timeout=900)
                        return JsonResponse({'ok':True,'results':[result],'model':model,'message':''})

    from .polar_raw import translate_model_b, type_a_watch_loads, lap_zone_paces
    from core.views.garmin import ai_allowed, fit_ai_allowed
    from core.watch_ai_structure import apply_lap_structure, infer_easy_run_with_strides, infer_lap_structure
    results = []
    for session in sessions:
        allowed = fit_ai_allowed(athlete) if session.get('is_fit_upload') else ai_allowed(athlete)
        if guided and session.get('startTime', '') != request.GET.get('suggestion_session'):
            continue
        if guided and not allowed and not local_request:
            return JsonResponse({'ok':False, 'message':'AI permission is required to check a suggestion.', 'results':[]}, status=403)
        quick_preview = request.GET.get('preview') == 'measured'
        measured_structure = None
        if not guided:
            raw_laps = (session.get('laps') or {}).get('laps') or []
            facts = []
            for index, lap in enumerate(raw_laps, 1):
                meters, millis = lap['distanceMeters'], lap['durationMillis']
                facts.append({'lap':index, 'distance_m':meters, 'duration_s':millis / 1000,
                              'zone':lap_zone_paces(meters, millis, athlete)[0],
                              'lap_intensity':lap.get('lapIntensity'),
                              'paused_s':(lap.get('pausedDurationMillis') or 0) / 1000})
            measured_structure = infer_easy_run_with_strides(facts)
        translated = translate_model_b([session], 5, athlete,
            allow_ai=allowed and not quick_preview and not measured_structure and not local_request,
            allow_lap_structure=True, requested_structure=requested_structure, chat_messages=chat_messages)
        if measured_structure or (allowed and quick_preview):
            for item in translated:
                for part in item.get('parts') or []:
                    if measured_structure:
                        part['validated_lap_structure'] = measured_structure
                        part['ai_structure_status'] = 'measured_structure'
                    else:
                        part['ai_structure_status'] = 'pending'
        if guided:
            parts = [p for item in translated for p in item.get('parts', [])]
            if not local_request and (not parts or any(not p.get('validated_lap_structure') for p in parts)):
                reason = next((p.get('ai_structure_reason') for p in parts if p.get('ai_structure_reason')), '')
                message = 'No matching structure could be confirmed.'
                if show_diagnostics and reason:
                    message += ' ' + reason
                return JsonResponse({'ok':False, 'message':message, 'chat_reply': next((p.get('chat_reply') for p in parts if p.get('chat_reply')), ''), 'results':[]})
        results.extend(translated)
    matched_sessions = [s for s in session_exercises if not guided or s.get('startTime', '') == request.GET.get('suggestion_session')]
    for session, result in zip(matched_sessions, results):
        result["is_fit_upload"] = bool(session.get("is_fit_upload"))
        result["garmin_attributions"] = session["garmin_attributions"]
        for part in result.get("parts") or []:
            watch_loads = type_a_watch_loads(session, athlete)
            facts = [{'lap':index, 'distance_m':load['meters'], 'duration_s':load['seconds'],
                      'zone':'Z'+str(load.get('zone') or '')} for index, load in enumerate(watch_loads, 1)]
            structure = part.pop("validated_lap_structure", None) or infer_lap_structure(facts, rep_zone=lambda m, s: lap_zone_paces(m, s * 1000, athlete)[0])
            if structure and apply_lap_structure(part, watch_loads, structure):
                continue
            from core.watch_hr_structure import apply_hr_distance_structure
            if apply_hr_distance_structure(part, watch_loads, athlete):
                continue
            fields = part.get("training_fields") if isinstance(part.get("training_fields"), dict) else {}
            # Watch B's text recognizer and Type A's load classifier use
            # different WU heuristics. For Watch C, the recognized training
            # fields are authoritative: if it says "WU: none", do not retain
            # an independently inferred WU segment in the saved lap loads.
            if not str(fields.get("wu") or "").strip():
                for load in watch_loads:
                    if load.get("segment") == "WU":
                        load["segment"] = "CORE"
            from core.watch_processing import align_watch_loads, preserve_long_main_laps
            watch_loads = align_watch_loads(watch_loads, fields.get("wu", ""), fields.get("cd", ""))
            fields = preserve_long_main_laps(fields, watch_loads)
            part["training_fields"] = fields
            if fields.get("main"):
                part["description"] = f"WU: {fields.get('wu') or 'none'} · Main: {fields['main']} · CD: {fields.get('cd') or 'none'}"
            part["watch_loads"] = watch_loads
            # Detect half-lap recording directly from the measured Garmin/Coros
            # laps. This deliberately runs before the zone-based ordering layer:
            # a watch can label every lap Z1 when the athlete has no usable pace
            # zones, while the 500 m + 500 m + recovery structure is still clear.
            raw_laps = (session.get("laps") or {}).get("laps") or []
            from .polar_raw import _short_sets_structure, _mixed_short_structure, _km_timed_structure, type_a_training_fields
            structured = (_short_sets_structure(raw_laps, athlete) or _mixed_short_structure(raw_laps, athlete)
                          or _km_timed_structure(raw_laps, athlete))
            if structured:
                part["description"] = structured["description"]
                part["training_fields"] = type_a_training_fields(structured["description"])
                for index, load in enumerate(watch_loads):
                    load["segment"] = ("WU" if index < structured.get("wu_end", 0) else
                                       "CD" if index >= structured["cooldown_start"] else "CORE")
                    if "work_indices" in structured and load["segment"] == "CORE":
                        load["work_rep"] = index in structured["work_indices"] or float(load.get("meters") or 0) >= 800
                        if index in structured.get("work_distances", {}):
                            load["nominal_rep_m"] = structured["work_distances"][index]
                continue
            main_before = fields.get("main", "")
            source_candidate = _watch_c_merge_half_laps_from_raw(main_before, raw_laps)
            # The translated Garmin C result is the exact lap list shown in the
            # popup and uses HH:MM:SS.mmm strings.
            display_candidate = _watch_c_merge_half_laps_from_raw(
                main_before, part.get("manual") or []
            )
            raw_merged_main = source_candidate or display_candidate
            if raw_merged_main:
                final_main = raw_merged_main
            else:
                ordered_main = _watch_c_order_main_by_laps(
                    fields.get("main", ""), watch_loads, fields.get("cd", "")
                )
                main_text = ordered_main if ordered_main is not None else str(fields.get("main", ""))
                merged_main = _watch_c_merge_same_distance_sequence(main_text, watch_loads)
                final_main = merged_main or main_text
                # Several zone/recovery groups may first collapse to one half-lap
                # sequence. Validate that sequence against the measured laps too.
                final_main = (_watch_c_merge_half_laps_from_raw(final_main, raw_laps)
                              or _watch_c_merge_half_laps_from_raw(final_main, part.get("manual") or [])
                              or final_main)
            if final_main != str(fields.get("main", "")):
                fields["main"] = final_main
                part["training_fields"] = fields
                description_parts = str(part.get("description") or "").split(" · ")
                part["description"] = " · ".join(
                    f"Main: {final_main}" if text.startswith("Main:") else text
                    for text in description_parts
                )
            if request.GET.get("debug") == "1" and (request.user.is_staff or request.user.is_superuser):
                part["_watch_c_debug"] = {
                    "version": "half-lap-v3",
                    "main_before": main_before,
                    "source_lap_count": len(raw_laps),
                    "display_lap_count": len(part.get("manual") or []),
                    "source_candidate": source_candidate,
                    "display_candidate": display_candidate,
                    "final_main": final_main,
                }
    from core.watch_alternatives import add_training_alternatives, prefer_explicit_time_request
    add_training_alternatives(results)
    if local_distance_sequence:
        parts = [part for result in results for part in result.get('parts', [])]
        selected = apply_distance_sequence(parts[0], local_distance_sequence,
            lambda m,s: lap_zone_paces(m, s * 1000, athlete)[0]) if len(parts) == 1 else None
        if not selected:
            return JsonResponse({'ok':False, 'results':[],
                'message':'The complete distance sequence could not be matched uniquely to the measured laps.'})
        parts[0].clear()
        parts[0].update(selected)
    if local_mixed_request:
        from core.watch_ai_structure import description

        parts = [part for result in results for part in result.get('parts', [])]
        mixed = match_mixed_distance_chat(local_mixed_request, parts[0]) if len(parts) == 1 else None
        if not mixed:
            return JsonResponse({'ok':False, 'message':'No matching structure could be confirmed.',
                'chat_reply':'The measured laps do not confirm that sequence of distances.',
                'results':[]})
        part = parts[0]
        part['training_fields']['main'] = mixed
        part['description'] = description(part['training_fields'])
        part['ai_structure_status'] = 'measured_structure'
        part['chat_reply'] = 'De gemeten laps bevestigen deze afstandsvolgorde.'
        part.pop('training_alternatives', None)
    local_time_selected = prefer_explicit_time_request(results, chat_messages)
    if local_time_request and not local_time_selected:
        from django.core import signing
        import hashlib
        from core.watch_alternatives import time_request_with_outlier

        parts = [part for result in results for part in result.get('parts', [])]
        outlier = time_request_with_outlier(parts[0], chat_messages) if len(parts) == 1 else None
        if outlier:
            candidate, question = outlier
            fingerprint = hashlib.sha256(json.dumps(
                {"loads":parts[0].get("watch_loads"), "fields":parts[0].get("training_fields")},
                sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            confirmation_data = [request.user.pk, athlete.pk, day, model,
                                 request.GET.get('suggestion_session'), list(local_time_request), fingerprint]
            token = confirmation_token
            if token:
                try:
                    confirmed = signing.loads(token, salt='watch-time-outlier', max_age=600)
                except signing.BadSignature:
                    confirmed = None
                if confirmed != confirmation_data:
                    return JsonResponse({'ok':False, 'results':[],
                        'message':'This confirmation has expired or the measured activity has changed. Send the suggestion again.'}, status=400)
                parts[0].clear()
                parts[0].update(candidate)
                request.session.pop('watch_time_confirmation', None)
            else:
                token = signing.dumps(confirmation_data, salt='watch-time-outlier')
                request.session['watch_time_confirmation'] = {
                    'scope':confirmation_scope, 'request':chat_text, 'token':token}
                return JsonResponse({'ok':False, 'message':'', 'chat_reply':question, 'results':[],
                    'confirmation_required':{
                        'token':token,
                        'request':chat_text, 'label':f"Yes, use {local_time_request[0]}×{local_time_request[1]}'"}})
        else:
            return JsonResponse({'ok':False, 'message':'No matching structure could be confirmed.',
                'chat_reply':'The measured laps do not confirm that exact number and duration of repetitions.',
                'results':[]})
    for result in results:
        for part in result.get('parts') or []:
            review = part.pop('review_lap_structure',None)
            if review:
                from copy import deepcopy
                candidate = {}
                from core.watch_ai_structure import apply_lap_structure
                if apply_lap_structure(candidate,deepcopy(part.get('watch_loads') or []),review):
                    options = part.get('training_alternatives') or [dict(
                        label='Current result', training_fields=part.get('training_fields'),
                        description=part.get('description'),watch_loads=part.get('watch_loads'))]
                    options.append(dict(label='AI proposal — review',requires_review=True,
                        **{key:candidate[key] for key in ('training_fields','description','watch_loads')}))
                    part['training_alternatives'] = options
    if model == "D":
        from core.garmin_d import apply_garmin_d
        results = apply_garmin_d(results, athlete)
    if guided and not results:
        return JsonResponse({'ok':False, 'message':'Activity not found. Reopen Garmin and try again.', 'results':[]})
    for result in results:
        for part in result.get('parts') or []:
            warmup_text = str((part.get('training_fields') or {}).get('wu') or '')
            if re.search(r"\bz2\b", warmup_text, re.I):
                part['ai_structure_warning'] = 'Warmup contains Z2 running. Check whether these laps belong in Main.'
            if not show_diagnostics:
                part.pop('ai_structure_reason', None)
                part.pop('ai_structure_model', None)
                part.pop('ai_structure_warning', None)
                part.pop('analysis_note', None)
    results.extend(summary_results)
    for result in results:
        if result.get("garmin_attributions"):
            for part in result.get("parts", []):
                for load in part.get("watch_loads") or []:
                    load["garmin_attributions"] = result["garmin_attributions"]
    results.sort(key=lambda result: str(result.get("start") or ""))
    return JsonResponse({
        "ok": True,
        "message": "" if results else "No Garmin activities found for this day.",
        "results": results,
        "model": model,
    })


@login_required
def garmin_type_d_ayc_view(request):
    return garmin_type_c_ayc_view(request, model="D")


def _watch_c_merge_half_laps_from_raw(main_text, raw_laps):
    """Merge a measured half-lap pattern without relying on pace-zone labels."""
    pattern = re.compile(
        r"^(\d+)\s*[x×]\s*(\d+)\s*m\s+(Z[0-5](?:>Z[0-5])?)"
        r"(?:\s+\([^)]*\))?(?:\s+p\d+)?$",
        re.IGNORECASE,
    )
    pieces = [piece.strip() for piece in str(main_text or "").split("+")]
    if len(pieces) > 1:
        groups = [pattern.fullmatch(piece) for piece in pieces]
        if all(groups) and len({group.group(2) for group in groups}) == 1:
            zones = [int(zone) for group in groups for zone in re.findall(r"\d", group.group(3))]
            zone = f"Z{min(zones)}" if min(zones) == max(zones) else f"Z{min(zones)}>Z{max(zones)}"
            main_text = f"{sum(int(group.group(1)) for group in groups)}×{groups[0].group(2)} m {zone}"
    match = pattern.fullmatch(str(main_text or "").strip())
    if not match:
        return ""
    expected_count = int(match.group(1))
    half_distance = int(match.group(2))
    if expected_count < 6 or expected_count % 2 or not 350 <= half_distance <= 800:
        return ""

    def seconds_value(lap):
        duration_ms = lap.get("durationMillis")
        if duration_ms not in (None, ""):
            return float(duration_ms) / 1000.0
        raw_value = lap.get("elapsed_time") or lap.get("timer_time") or lap.get("duration")
        if raw_value in (None, ""):
            return 0.0
        if isinstance(raw_value, (int, float)):
            return float(raw_value)
        text = str(raw_value).strip()
        if ":" not in text:
            return float(text)
        parts = text.split(":")
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return float(hours) * 3600 + float(minutes) * 60 + float(seconds)
        if len(parts) == 2:
            minutes, seconds = parts
            return float(minutes) * 60 + float(seconds)
        return 0.0

    rows = []
    for position, lap in enumerate(raw_laps or [], 1):
        try:
            distance = float(lap.get("distanceMeters", lap.get("distance")) or 0)
            seconds = seconds_value(lap)
        except (TypeError, ValueError, AttributeError):
            continue
        if distance > 0 and seconds > 0:
            rows.append({"index": position, "meters": distance, "seconds": seconds})

    tolerance = max(75, half_distance * 0.12)
    work = [row for row in rows if abs(row["meters"] - half_distance) <= tolerance]
    if len(work) != expected_count:
        return ""

    pairs = []
    recoveries = []
    for offset in range(0, len(work), 2):
        first, second = work[offset:offset + 2]
        if second["index"] != first["index"] + 1:
            return ""
        if pairs:
            between = [
                row for row in rows
                if pairs[-1][1]["index"] < row["index"] < first["index"]
            ]
            if not between or any(row["meters"] > max(300, half_distance * 0.6) for row in between):
                return ""
            recoveries.append(sum(row["seconds"] for row in between))
        pairs.append((first, second))

    if len(recoveries) < max(2, len(pairs) - 2):
        return ""
    pair_distances = [first["meters"] + second["meters"] for first, second in pairs]
    full_distance = int(math.floor((sum(pair_distances) / len(pair_distances)) / 50 + 0.5) * 50)
    if full_distance < 700 or any(
        abs(distance - full_distance) > max(75, full_distance * 0.08)
        for distance in pair_distances
    ):
        return ""

    work_seconds = sum(row["seconds"] for pair in pairs for row in pair)
    work_meters = sum(pair_distances)
    pace_label = _format_pace(work_seconds, work_meters).replace("/km", "")
    recovery_label = int(math.floor(sum(recoveries) / len(recoveries) + 0.5))
    return f"{len(pairs)}×{full_distance} m {match.group(3).upper()} ({pace_label}) p{recovery_label}"


def _watch_c_order_main_by_laps(main_text, watch_loads, cd_text=""):
    """Align simple Watch C Main segments with measured lap order and counts."""
    from core.watch_processing import match_repeating_distance_sets

    mixed = match_repeating_distance_sets(main_text, watch_loads)
    if mixed:
        return mixed[0]
    segments = [segment.strip() for segment in str(main_text or "").split("+")]
    segment_pattern = re.compile(
        r"^(?:(\d+)\s*[x×]\s*)?(\d+)\s*m\s+(Z[0-5](?:>Z[0-5])?)"
        r"(?:\s+(\([^)]*\)))?(?:\s+(p\d+))?$",
        re.IGNORECASE,
    )
    parsed = []
    for text in segments:
        match = segment_pattern.fullmatch(text)
        if not match:
            return None
        parsed.append({
            "count": int(match.group(1) or 1),
            "original_count": int(match.group(1) or 1),
            "distance": int(match.group(2)),
            "zone": match.group(3).upper(),
            "original_zone": match.group(3).upper(),
            "pace": match.group(4) or "",
            "recovery": match.group(5) or "",
        })
    def zone_numbers(zone_label):
        return [int(value) for value in re.findall(r"Z([0-5])", zone_label)]

    def load_matches(item, load, *, allow_zone_mismatch=False):
        try:
            distance_m = float(load.get("meters", load.get("distance_m")) or 0)
            zone = int(load.get("zone") or 0)
            seconds = float(load.get("seconds") or 0)
        except (TypeError, ValueError, AttributeError):
            return False
        zones = zone_numbers(item["zone"])
        if not zones:
            return False
        return (
            (zone >= 2 or (allow_zone_mismatch and str(load.get("segment") or "").upper() == "CD"))
            and seconds > 0
            and (allow_zone_mismatch or min(zones) <= zone <= max(zones))
            and abs(distance_m - item["distance"]) <= max(75, item["distance"] * 0.08)
        )

    changed = False
    # A trailing easy lap may be classified as CD by the watch-load parser
    # and also included in the AI's Main. Prefer the explicit CD classification.
    if str(cd_text or "").strip():
        retained = []
        for item in parsed:
            if zone_numbers(item["zone"]) not in ([0], [1]):
                retained.append(item)
                continue
            cd_matches = [
                load for load in watch_loads or []
                if str(load.get("segment") or "").upper() == "CD"
                and load_matches(item, load, allow_zone_mismatch=True)
            ]
            if len(cd_matches) >= item["count"]:
                changed = True
            else:
                retained.append(item)
        parsed = retained
    if not parsed:
        return "" if changed else None

    # If a single AI segment represents one distance/zone but the laps show
    # multiple matching work reps, restore that measured repetition count.
    for index, item in enumerate(parsed):
        has_same_distance_sibling = any(
            other["distance"] == item["distance"]
            for other_index, other in enumerate(parsed)
            if other_index != index
        )
        if has_same_distance_sibling:
            continue
        observed = sum(
            1 for load in watch_loads or []
            if str(load.get("segment") or "").upper() not in {"WU", "CD"}
            and load_matches(item, load, allow_zone_mismatch=True)
        )
        if observed > item["count"]:
            item["count"] = observed
            changed = True

    used_load_indexes = set()
    for item in parsed:
        item["first_lap"] = None
        matches = [
            index for index, load in enumerate(watch_loads or [])
            if index not in used_load_indexes
            and str(load.get("segment") or "").upper() not in {"WU", "CD"}
            and load_matches(
                item,
                load,
                allow_zone_mismatch=not any(
                    other is not item and other["distance"] == item["distance"]
                    for other in parsed
                ),
            )
        ]
        if len(matches) < item["count"]:
            return None
        selected = matches[:item["count"]]
        used_load_indexes.update(selected)
        item["first_lap"] = selected[0]
        measured_zones = []
        for index in selected:
            try:
                measured_zone = int((watch_loads[index] or {}).get("zone") or 0)
            except (TypeError, ValueError, AttributeError):
                measured_zone = 0
            if measured_zone >= 2:
                measured_zones.append(measured_zone)
        if measured_zones:
            zone_label = (
                f"Z{min(measured_zones)}>Z{max(measured_zones)}"
                if min(measured_zones) != max(measured_zones)
                else f"Z{measured_zones[0]}"
            )
            if zone_label != item["zone"]:
                item["zone"] = zone_label
                changed = True

    ordered = sorted(parsed, key=lambda item: item["first_lap"])
    changed = changed or any(item is not parsed[index] for index, item in enumerate(ordered))
    changed = changed or any(
        item["count"] != item["original_count"] or item["zone"] != item["original_zone"]
        for item in parsed
    )
    if not changed:
        return None
    formatted = []
    for item in ordered:
        prefix = f"{item['count']}×" if item["count"] > 1 else ""
        formatted.append(
            f"{prefix}{item['distance']} m {item['zone']}"
            f"{(' ' + item['pace']) if item['pace'] else ''}"
            f"{(' ' + item['recovery']) if item['recovery'] else ''}"
        )
    return " + ".join(formatted)


def _watch_c_merge_same_distance_sequence(main_text, watch_loads):
    """Compact adjacent equal-distance Watch C segments into measured rep sets."""
    segments = [segment.strip() for segment in str(main_text or "").split("+")]
    if len(segments) == 1:
        # Some watches split one uninterrupted 1000 m effort into two adjacent
        # 500 m laps, then record an easy recovery lap. Model B sees 24 × 500 m;
        # the repeated 500,500,easy pattern is stronger evidence for 12 × 1000 m.
        single_pattern = re.compile(
            r"^(?:(\d+)\s*[x×]\s*)?(\d+)\s*m\s+(Z[0-5](?:>Z[0-5])?)"
            r"(?:\s+\([^)]*\))?(?:\s+p\d+)?$",
            re.IGNORECASE,
        )
        match = single_pattern.fullmatch(segments[0])
        if not match:
            return ""
        expected_count = int(match.group(1) or 1)
        lap_distance = int(match.group(2))
        if expected_count < 6 or expected_count % 2 or not 350 <= lap_distance <= 800:
            return ""

        candidates = []
        for load_position, load in enumerate(watch_loads or [], 1):
            try:
                distance = float(load.get("meters", load.get("distance_m")) or 0)
                seconds = float(load.get("seconds") or 0)
                zone = int(load.get("zone") or 0)
                # type_a_watch_loads() preserves lap order but does not add an
                # index. Use the position in that ordered list as the fallback.
                index = int(load.get("index") or load_position)
            except (TypeError, ValueError, AttributeError):
                continue
            if (
                str(load.get("segment") or "CORE").upper() not in {"WU", "CD"}
                and 0 <= zone <= 6
                and seconds > 0
                and index > 0
                and abs(distance - lap_distance) <= max(75, lap_distance * 0.12)
            ):
                candidates.append({"index": index, "meters": distance, "seconds": seconds, "zone": zone})
        candidates.sort(key=lambda item: item["index"])
        if len(candidates) != expected_count:
            return ""

        pairs = []
        recovery_seconds = []
        for offset in range(0, len(candidates), 2):
            first, second = candidates[offset:offset + 2]
            if second["index"] != first["index"] + 1:
                return ""
            pairs.append((first, second))
            if offset:
                previous_pair_end = pairs[-2][1]["index"]
                easy_laps = []
                for load_position, load in enumerate(watch_loads or [], 1):
                    try:
                        load_index = int(load.get("index") or load_position)
                        distance = float(load.get("meters", load.get("distance_m")) or 0)
                        seconds = float(load.get("seconds") or 0)
                    except (TypeError, ValueError, AttributeError):
                        continue
                    if (
                        previous_pair_end < load_index < first["index"]
                        and seconds > 0
                        and 0 < distance <= max(300, lap_distance * 0.6)
                        and str(load.get("segment") or "CORE").upper() not in {"WU", "CD"}
                    ):
                        easy_laps.append(load)
                if easy_laps:
                    recovery_seconds.append(sum(float(load.get("seconds") or 0) for load in easy_laps))

        # Require repeated recoveries between paired efforts. Without them,
        # adjacent laps could simply be a continuous run rather than 1000 m reps.
        if len(recovery_seconds) < max(2, len(pairs) - 2):
            return ""

        paired_distances = [sum(item["meters"] for item in pair) for pair in pairs]
        pair_distance = int(math.floor((sum(paired_distances) / len(paired_distances)) / 50 + 0.5) * 50)
        if pair_distance < 700 or any(abs(distance - pair_distance) > max(75, pair_distance * 0.08) for distance in paired_distances):
            return ""
        all_work = [item for pair in pairs for item in pair]
        # Type B's zone range is the training interpretation. Type A's lap
        # pace classification can differ by one zone around boundaries and
        # should not prevent this structural half-lap merge.
        zone_label = match.group(3).upper()
        pace_label = _format_pace(
            sum(item["seconds"] for item in all_work),
            sum(item["meters"] for item in all_work),
        ).replace("/km", "")
        recovery_label = int(math.floor(sum(recovery_seconds) / len(recovery_seconds) + 0.5))
        return f"{len(pairs)}×{pair_distance} m {zone_label} ({pace_label}) p{recovery_label}"

    if len(segments) < 2:
        return ""
    parsed_segments = []
    segment_pattern = re.compile(
        r"^(?:(\d+)\s*[x×]\s*)?(\d+)\s*m\s+(Z[0-5](?:>Z[0-5])?)"
        r"(?:\s+\([^)]*\))?(?:\s+p\d+)?$",
        re.IGNORECASE,
    )
    for segment in segments:
        match = segment_pattern.fullmatch(segment)
        if not match:
            return ""
        parsed_segments.append({
            "count": int(match.group(1) or 1),
            "distance": int(match.group(2)),
            "zone": match.group(3).upper(),
            "original": segment,
        })

    loads = []
    for index, load in enumerate(watch_loads or []):
        try:
            distance_m = float(load.get("meters", load.get("distance_m")) or 0)
            zone = int(load.get("zone") or 0)
            seconds = float(load.get("seconds") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if seconds > 0 and str(load.get("segment") or "CORE").upper() not in {"WU", "CD"}:
            loads.append({"index": index, "meters": distance_m, "seconds": seconds, "zone": zone})

    def merge_run(run):
        target_distance = run[0]["distance"]
        expected_count = sum(item["count"] for item in run)
        allowed_zones = set()
        for item in run:
            zone_numbers = [int(number) for number in re.findall(r"\d", item["zone"])]
            if zone_numbers:
                allowed_zones.update(range(min(zone_numbers), max(zone_numbers) + 1))
        matching = [
            item for item in loads
            if item["zone"] in allowed_zones
            and abs(item["meters"] - target_distance) <= max(25, target_distance * 0.12)
        ]
        if len(matching) != expected_count:
            return None

        zones = sorted({item["zone"] for item in matching})
        if not zones:
            return None
        zone_label = f"Z{zones[0]}" if zones[0] == zones[-1] else f"Z{zones[0]}>Z{zones[-1]}"
        total_distance = sum(item["meters"] for item in matching)
        total_seconds = sum(item["seconds"] for item in matching)
        pace_label = _format_pace(total_seconds, total_distance).replace("/km", "")
        pace_suffix = f" ({pace_label})" if pace_label else ""

        return f"{expected_count}×{target_distance} m {zone_label}{pace_suffix}"

    output = []
    changed = False
    cursor = 0
    while cursor < len(parsed_segments):
        end = cursor + 1
        while end < len(parsed_segments) and parsed_segments[end]["distance"] == parsed_segments[cursor]["distance"]:
            end += 1
        run = parsed_segments[cursor:end]
        if len(run) > 1:
            merged = merge_run(run)
            if merged:
                output.append(merged)
                changed = True
            else:
                output.extend(item["original"] for item in run)
        else:
            output.append(run[0]["original"])
        cursor = end
    return " + ".join(output) if changed else ""


@login_required
@require_GET
def coach_console_view(request):
    return redirect("planning_overview")


@login_required
@require_http_methods(["GET", "POST"])
def planning_overview_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    is_trainer_user = bool(request.user.is_staff or request.user.is_superuser)
    coach_tools_only = is_coach_tools_only_user(request.user)
    if request.method == 'POST':
        if not is_trainer_user or coach_tools_only:
            return HttpResponseForbidden('Only coaches can change coach view.')
        _set_active_coach_user(request, request.POST.get('coach_view_owner'))
        return redirect('planning_overview')
    athlete_can_view_year_planner = bool(
        is_athlete_user
        and athlete
        and (
            getattr(athlete, "year_planner_training_enabled", False)
            or getattr(athlete, "year_planner_whereabouts_enabled", False)
        )
    )
    athlete_can_view_detailed_camps = bool(
        is_athlete_user
        and athlete
        and getattr(athlete, "year_planner_whereabouts_enabled", False)
    )
    groups = Group.objects.none() if is_athlete_user else _filter_owned(Group.objects.order_by("name"), request)
    active_coach = _active_coach_user(request) if not is_athlete_user else None
    detailed_camps_enabled = False
    focus_points_enabled = False
    if is_athlete_user and athlete:
        focus_points_enabled = bool(getattr(athlete, "see_desired_improvement_points", False))
    if active_coach:
        coach_settings = CoachSettings.objects.filter(
            user=active_coach,
        ).first()
        detailed_camps_enabled = bool(coach_settings and coach_settings.detailed_camps_enabled)
        focus_points_enabled = bool(coach_settings and coach_settings.focus_points_enabled)
    evaluation_owner = athlete.owner if is_athlete_user else active_coach
    evaluation_settings = CoachSettings.objects.filter(user=evaluation_owner).first()
    evaluations_enabled = (not is_coach_tools_only_user(request.user)
                           and getattr(evaluation_settings, 'evaluations_enabled', True))
    from core.views.garmin import configured as garmin_configured, ai_allowed as garmin_ai_allowed, fit_ai_allowed
    from core.models import GarminConnection, OuraConnection
    garmin_connection = GarminConnection.objects.filter(athlete=athlete).first() if is_athlete_user else None
    oura_connection = OuraConnection.objects.filter(athlete=athlete).first() if is_athlete_user else None
    template = "core/athlete_hardware.html" if is_athlete_user and request.GET.get("section") == "hardware" else "core/planning.html"
    if is_trainer_user and not coach_tools_only and request.GET.get('section') == 'standards':
        template = 'core/standard_trainings.html'
    return render(request, template, {
        "coach_tools_only": coach_tools_only,
        "coach_view_options": _coach_view_options(request.user) if is_trainer_user else [],
        "active_coach": active_coach,
        "active_coach_access_label": _active_coach_access_label(request) if is_trainer_user else 'own',
        "current_athlete": athlete,
        "polar_enabled": bool(is_athlete_user and athlete.polar_enabled),
        "garmin_upload_athlete_count": int(bool(is_athlete_user and athlete.garmin_fit_upload_enabled)),
        "garmin_connection_enabled": bool(is_athlete_user and athlete.garmin_connection_enabled),
        "garmin_tile_visible": bool(is_athlete_user and (athlete.garmin_connection_enabled or athlete.garmin_ai_withdrawn_at)),
        "garmin_ai_allowed": garmin_ai_allowed(athlete) if is_athlete_user else False,
        "garmin_connection": garmin_connection,
        "garmin_configured": garmin_configured(),
        "garmin_status": request.GET.get('garmin', ''),
        "oura_connection_enabled": bool(is_athlete_user and athlete.oura_connection_enabled),
        "coros_connection_enabled": bool(is_athlete_user and athlete.coros_connection_enabled),
        "fit_ai_allowed": fit_ai_allowed(athlete) if is_athlete_user else False,
        "mysasy_connection_enabled": bool(is_athlete_user and athlete.mysasy_connection_enabled),
        "oura_connection": oura_connection,
        "oura_configured": bool(settings.OURA_CLIENT_ID and settings.OURA_CLIENT_SECRET and settings.OURA_REDIRECT_URI),
        "oura_status": request.GET.get("oura", ""),
        "recent_feature_count": NewFeature.objects.filter(created_at__gte=timezone.now() - timedelta(days=14)).count(),
        "is_product_admin": _is_product_admin(request.user),
        "groups": groups,
        "today": date.today(),
        "is_athlete_user": is_athlete_user,
        "athlete_can_view_year_planner": athlete_can_view_year_planner,
        "own_stats_athlete_id": athlete.pk if is_athlete_user else None,
        "athlete_can_view_detailed_camps": athlete_can_view_detailed_camps,
        "detailed_camps_enabled": detailed_camps_enabled,
        "focus_points_enabled": focus_points_enabled,
        "evaluations_enabled": evaluations_enabled,
        "is_trainer_user": bool(request.user.is_staff or request.user.is_superuser),
        "under_dev_enabled": bool(not is_athlete_user and evaluation_settings and evaluation_settings.under_dev_enabled),
    })


@login_required
@require_http_methods(["GET", "POST"])
def focus_points_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_coach_tools_only_user(request.user):
        return redirect("planning_overview")

    active_coach = athlete.owner if is_athlete_user else _active_coach_user(request)
    if is_athlete_user:
        if not getattr(athlete, "see_desired_improvement_points", False):
            return redirect("planning_overview")
        athletes = [athlete]
    else:
        if not CoachSettings.objects.filter(user=active_coach, focus_points_enabled=True).exists():
            return redirect("planning_overview")
        athletes = list(_filter_owned(
            Athlete.objects.select_related("owner"),
            request,
        ).order_by(Lower("name"), "id"))
    athlete_by_id = {item.id: item for item in athletes}
    selected_id = (request.POST.get("athlete_id") or request.GET.get("athlete") or "").strip()
    selected_athlete = athlete_by_id.get(int(selected_id)) if selected_id.isdigit() else None
    if selected_athlete is None and athletes:
        selected_athlete = athletes[0]

    can_edit = not is_athlete_user and _active_coach_access_label(request) != "view"
    can_edit_athlete_comment = is_athlete_user or can_edit
    if request.method == "POST":
        action = (request.POST.get("action") or "comment").strip()
        if is_athlete_user and action != "athlete_comment":
            return HttpResponseForbidden("Athletes can only change their own comments.")
        if not is_athlete_user and not can_edit:
            return HttpResponseForbidden("View-only coach access cannot change focus points.")
        if not selected_athlete:
            return HttpResponseForbidden("Choose an accessible athlete.")

        if action == "toggle_plan_visibility":
            if is_athlete_user or not can_edit:
                return HttpResponseForbidden("Only an editable coach can change Plan visibility.")
            selected_athlete.show_plan_to_athlete = request.POST.get("show_to_athlete") == "on"
            selected_athlete.save(update_fields=["show_plan_to_athlete"])
            return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

        point_key = (request.POST.get("point_key") or "").strip()
        focus_point_keys = {
            "endurance_z1_z3", "endurance_z4_z5", "speed", "race_technique",
            "races_tactics", "recovery_capacity", "injuries", "life_balance",
            "coach_collaboration", "other_1", "other_2", "other_3",
        }
        if action == "athlete_comment":
            if point_key not in focus_point_keys:
                return HttpResponseForbidden("Invalid focus point.")
            comment_text = (request.POST.get("comment") or "").strip()
            AthleteFocusPoint.objects.update_or_create(
                athlete=selected_athlete,
                point_key=point_key,
                defaults={"athlete_comment": comment_text},
            )
            return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

        if action == "import_comments":
            uploaded_file = request.FILES.get("comments_workbook")
            if uploaded_file is None:
                query = urlencode({
                    "athlete": selected_athlete.id,
                    "import_error": "Choose an Excel workbook to import.",
                })
                return redirect(f"{reverse('focus_points')}?{query}")
            if request.POST.get("confirm_replace") != "on":
                query = urlencode({
                    "athlete": selected_athlete.id,
                    "import_error": "Confirm that your existing comments may be replaced.",
                })
                return redirect(f"{reverse('focus_points')}?{query}")
            try:
                _, imported_rows = parse_focus_point_comments_workbook(uploaded_file)
                athletes_by_name = {}
                for accessible_athlete in athletes:
                    athletes_by_name.setdefault(normalize_athlete_name(accessible_athlete.name), []).append(
                        accessible_athlete
                    )

                resolved_rows = []
                seen_athletes = set()
                unmatched_names = []
                duplicate_names = []
                for row in imported_rows:
                    matches = athletes_by_name.get(normalize_athlete_name(row["athlete_name"]), [])
                    if not matches:
                        unmatched_names.append(row["athlete_name"])
                    elif len(matches) > 1:
                        duplicate_names.append(row["athlete_name"])
                    elif matches[0].id in seen_athletes:
                        duplicate_names.append(row["athlete_name"])
                    else:
                        seen_athletes.add(matches[0].id)
                        resolved_rows.append((matches[0], row["comments"]))

                if unmatched_names or duplicate_names:
                    details = []
                    if unmatched_names:
                        details.append("Not found among athletes you can access: " + ", ".join(unmatched_names[:8]))
                    if duplicate_names:
                        details.append("Duplicate or ambiguous athlete names: " + ", ".join(duplicate_names[:8]))
                    raise FocusPointImportError(" ".join(details))

                with transaction.atomic():
                    imported_comment_count = 0
                    for import_athlete, comments in resolved_rows:
                        for key, comment in comments.items():
                            if comment:
                                FocusPointComment.objects.update_or_create(
                                    athlete=import_athlete,
                                    coach=request.user,
                                    point_key=key,
                                    defaults={"comment": comment},
                                )
                                imported_comment_count += 1
                return redirect(
                    f"{reverse('focus_points')}?athlete={selected_athlete.id}"
                    f"&imported={len(resolved_rows)}&comments={imported_comment_count}"
                )
            except FocusPointImportError as exc:
                query = urlencode({"athlete": selected_athlete.id, "import_error": str(exc)})
                return redirect(f"{reverse('focus_points')}?{query}")

        if action == "shared_note":
            column = (request.POST.get("column") or "").strip()
            if point_key not in focus_point_keys or column not in {"plan", "progress"}:
                return HttpResponseForbidden("Invalid shared focus point note.")
            setting, _ = AthleteFocusPoint.objects.get_or_create(
                athlete=selected_athlete,
                point_key=point_key,
            )
            setattr(setting, f"{column}_text", (request.POST.get("comment") or "").strip())
            setting.save(update_fields=[f"{column}_text"])
            return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

        if point_key not in focus_point_keys:
            return HttpResponseForbidden("Invalid focus point.")

        if action == "priority":
            priority_value = (request.POST.get("priority") or "").strip()
            if point_key not in focus_point_keys or priority_value not in {"", "1", "2", "3"}:
                return HttpResponseForbidden("Invalid focus point priority.")
            with transaction.atomic():
                ranked_settings = list(
                    AthleteFocusPoint.objects.select_for_update().filter(
                        athlete=selected_athlete,
                        priority__isnull=False,
                    ).order_by("priority", "point_key")
                )
                target, _ = AthleteFocusPoint.objects.get_or_create(
                    athlete=selected_athlete,
                    point_key=point_key,
                )
                others = [setting for setting in ranked_settings if setting.point_key != point_key]
                slots = [None, None, None]
                if priority_value:
                    target_index = int(priority_value) - 1
                    for setting in others:
                        old_index = int(setting.priority) - 1
                        new_index = old_index + 1 if old_index >= target_index else old_index
                        if new_index < len(slots) and slots[new_index] is None:
                            slots[new_index] = setting
                    slots[target_index] = target
                else:
                    for index, setting in enumerate(others[:len(slots)]):
                        slots[index] = setting

                AthleteFocusPoint.objects.filter(athlete=selected_athlete).exclude(
                    priority__isnull=True
                ).update(priority=None)
                for index, setting in enumerate(slots):
                    if setting is not None:
                        AthleteFocusPoint.objects.filter(pk=setting.pk).update(priority=index + 1)
            return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

        if action == "label":
            custom_label_key = point_key in {"other_1", "other_2", "other_3"}
            if not custom_label_key:
                return HttpResponseForbidden("Only Other focus points can be renamed.")
            custom_label = (request.POST.get("custom_label") or "").strip()[:120]
            AthleteFocusPoint.objects.update_or_create(
                athlete=selected_athlete,
                point_key=point_key,
                defaults={"custom_label": custom_label},
            )
            return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

        if action != "comment":
            return HttpResponseForbidden("Invalid focus point action.")

        comment_text = (request.POST.get("comment") or "").strip()
        overwrite_all = request.POST.get("overwrite_all") == "on"
        with transaction.atomic():
            point_comments = FocusPointComment.objects.filter(
                athlete=selected_athlete,
                point_key=point_key,
            )
            if overwrite_all:
                point_comments.delete()
            if comment_text:
                FocusPointComment.objects.update_or_create(
                    athlete=selected_athlete,
                    point_key=point_key,
                    coach=request.user,
                    defaults={"comment": comment_text},
                )
            else:
                FocusPointComment.objects.filter(
                    athlete=selected_athlete,
                    point_key=point_key,
                    coach=request.user,
                ).delete()
        return redirect(f"{reverse('focus_points')}?athlete={selected_athlete.id}&saved=1")

    focus_points = [
        ("endurance_z1_z3", "Endurance Z1–Z3"),
        ("endurance_z4_z5", "Endurance Z4–Z5"),
        ("speed", "Speed"),
        ("race_technique", "Running technique at race distance"),
        ("races_tactics", "Races and tactics"),
        ("recovery_capacity", "Recovery capacity"),
        ("injuries", "Injuries"),
        ("life_balance", "Balance in daily life (study / training / work)"),
        ("coach_collaboration", "Coaching in collaboration with trainer"),
        ("other_1", "Other 1"),
        ("other_2", "Other 2"),
        ("other_3", "Other 3"),
    ]
    point_settings = {}
    if selected_athlete:
        point_settings = {
            setting.point_key: setting
            for setting in AthleteFocusPoint.objects.filter(athlete=selected_athlete)
        }
    comments_by_point = {key: [] for key, _ in focus_points}
    own_comments = {}
    if selected_athlete:
        comments = FocusPointComment.objects.filter(
            athlete=selected_athlete,
        ).select_related("coach").order_by("coach__id")
        for item in comments:
            from core.coach_identity import decorate_coach_comment
            decorate_coach_comment(item)
            comments_by_point.setdefault(item.point_key, []).append(item)
            if item.coach_id == request.user.id:
                own_comments[item.point_key] = item.comment

    focus_point_rows = []
    for key, default_label in focus_points:
        setting = point_settings.get(key)
        focus_point_rows.append({
            "key": key,
            "label": ((setting.custom_label.strip() if setting else "") or default_label),
            "custom_label": setting.custom_label if setting else "",
            "is_custom_label": key in {"other_1", "other_2", "other_3"},
            "comments": comments_by_point.get(key, []),
            "own_comment": own_comments.get(key, ""),
            "priority": setting.priority if setting else None,
            "plan_text": setting.plan_text if setting else "",
            "progress_text": setting.progress_text if setting else "",
            "athlete_comment": setting.athlete_comment if setting else "",
        })

    return render(request, "core/focus_points.html", {
        "athletes": athletes,
        "selected_athlete": selected_athlete,
        "focus_point_rows": focus_point_rows,
        "can_edit": can_edit,
        "can_edit_athlete_comment": can_edit_athlete_comment,
        "is_athlete_user": is_athlete_user,
        "show_plan_column": bool(
            selected_athlete
            and (not is_athlete_user or getattr(selected_athlete, "show_plan_to_athlete", False))
        ),
        "show_plan_to_athlete": bool(
            selected_athlete and getattr(selected_athlete, "show_plan_to_athlete", False)
        ),
        "saved": request.GET.get("saved") == "1",
        "imported_count": request.GET.get("imported", ""),
        "imported_comment_count": request.GET.get("comments", ""),
        "import_error": request.GET.get("import_error", ""),
    })


def _trainer_planning_qs(user_or_request):
    return _filter_owned(
        TrainingPlan.objects.filter(
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        ).select_related("owner"),
        user_or_request,
    )


@login_required
@require_http_methods(["GET", "POST"])
def trainer_planning_view(request):
    active_coach = _active_coach_user(request)
    errors = []
    form = {
        "name": "",
        "is_private": False,
    }

    if request.method == "POST":
        action = (request.POST.get("action") or "create").strip()

        form["name"] = (request.POST.get("name") or "").strip()
        form["is_private"] = (request.POST.get("is_private") == "on")

        if not form["name"]:
            errors.append("Name is required.")

        if not errors:
            try:
                plan = TrainingPlan.objects.create(
                    owner=active_coach,
                    name=form["name"],
                    plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
                    start_date=None,
                    end_date=None,
                    week_phases_enabled=False,
                    is_private=form["is_private"],
                )
            except IntegrityError:
                errors.append("Er bestaat al een planning met deze naam.")
            else:
                if (request.POST.get("next") or "").strip() == "overview":
                    return redirect("trainer_planning")
                return redirect("trainer_planning_detail", plan_id=plan.id)

    plannings = _trainer_planning_qs(request).order_by(Lower("name"))
    return render(
        request,
        "core/trainer_planning.html",
        {"plannings": plannings, "form": form, "errors": errors},
    )


@login_required
@require_http_methods(["POST"])
def trainer_planning_delete_view(request, plan_id: int):
    plan = get_object_or_404(_trainer_planning_qs(request), id=plan_id)
    plan.delete()
    return redirect("trainer_planning")


def _year_planner_scope_key(athlete_id, basis_plan_id=None):
    if athlete_id is not None:
        return f"athlete-{athlete_id}"
    if basis_plan_id is not None:
        return f"basis-plan-{basis_plan_id}"
    return ""


def _year_planner_coach_scope_key(coach_id):
    return f"coach-{coach_id}"


def _year_planner_coach_target(request, scope):
    match = re.fullmatch(r"coach-(\d+)", (scope or "").strip())
    if not match:
        raise ValueError("Invalid coach scope")
    coach_id = int(match.group(1))
    if coach_id not in _coach_view_owner_ids(request.user):
        raise LookupError("Coach not found")
    return get_user_model().objects.filter(id=coach_id).first()


def _can_manage_year_planner_coach_whereabouts(request, coach):
    if coach.id == request.user.id:
        return True
    return CoachAccess.objects.filter(
        owner=coach,
        grantee=request.user,
    ).exists()


def _year_planner_scope_target(request, scope):
    scope = (scope or "").strip()
    match = re.fullmatch(r"athlete-(\d+)", scope)
    if match:
        athlete_obj = _filter_owned(Athlete.objects.all(), request).filter(id=int(match.group(1))).first()
        if not athlete_obj:
            raise LookupError("Athlete not found")
        return athlete_obj, None
    match = re.fullmatch(r"basis-plan-(\d+)", scope)
    if match:
        basis_plan = _filter_owned(TrainingPlan.objects.filter(
            plan_kind__in=[TrainingPlan.PLAN_KIND_TRAINER, TrainingPlan.PLAN_KIND_YEAR_BASIS]), request).filter(id=int(match.group(1))).first()
        if not basis_plan:
            raise LookupError("Trainer planning not found")
        return None, basis_plan
    raise ValueError("Invalid scope")


def _year_planner_whereabout_scope_target(request, scope):
    try:
        athlete_obj, basis_plan = _year_planner_scope_target(request, scope)
        return athlete_obj, basis_plan, None
    except ValueError:
        coach = _year_planner_coach_target(request, scope)
        if not coach:
            raise LookupError("Coach not found")
        return None, None, coach


def _year_planner_scope_athlete(request, scope):
    athlete_obj, _ = _year_planner_scope_target(request, scope)
    return athlete_obj


def _year_planner_entry_payload(entry):
    return {
        "training": entry.training_type if entry else "",
    }


def _year_planner_attendances(athlete_ids, owner, start_date, end_date):
    return RaceAttendance.objects.filter(
        athlete_id__in=athlete_ids, race__owner=owner, race__date__lte=end_date,
    ).filter(Q(race__end_date__gte=start_date) | Q(race__end_date__isnull=True, race__date__gte=start_date)).select_related("race")


def _year_planner_selected_races(athlete_ids, owner, start_date, end_date):
    return (
        RaceEntry.objects.filter(
            athlete_id__in=athlete_ids,
            race_distance__race__owner=owner,
            race_distance__race__date__lte=end_date,
        )
        .filter(Q(race_distance__race__end_date__gte=start_date) | Q(race_distance__race__end_date__isnull=True, race_distance__race__date__gte=start_date))
        .filter(Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True))
        .select_related("race_distance__race")
        .order_by("race_distance__race__date", "race_distance__race__name", "race_distance__race_id")
    )


def _year_planner_championships(owner, start_date, end_date):
    return RaceEvent.objects.filter(
        owner=owner,
        race_type="championship",
        date__lte=end_date,
    ).filter(
        Q(end_date__gte=start_date)
        | Q(end_date__isnull=True, date__gte=start_date)
    ).order_by("date", "name", "id")


@login_required
@require_GET
def year_planner_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_athlete_user:
        athlete_can_view_training = bool(getattr(athlete, "year_planner_training_enabled", False))
        athlete_can_view_whereabouts = bool(getattr(athlete, "year_planner_whereabouts_enabled", False))
        if not athlete_can_view_training and not athlete_can_view_whereabouts:
            return redirect("planning_overview")
    else:
        athlete_can_view_training = True
        athlete_can_view_whereabouts = True

    today = date.today()
    try:
        year = int(request.GET.get("year") or today.year)
    except ValueError:
        year = today.year
    if year < 2000 or year > 2100:
        year = today.year

    period_mode = (request.GET.get("period") or "season").strip().lower()
    if period_mode not in {"season", "full", "outdoor", "indoor", "current_next"}:
        period_mode = "full"
    if period_mode == "season":
        period = {
            "start_date": date(year, 10, 1),
            "end_date": date(year + 1, 9, 30),
            "label": f"{year}/{str(year + 1)[-2:]}",
            "previous_year": year - 1,
            "next_year": year + 1,
        }
    else:
        period = _race_calendar_period_bounds(year, period_mode, today)
    start_date = period["start_date"]
    end_date = period["end_date"]
    days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]

    show_training = request.GET.get("show_training", "1") == "1"
    show_whereabouts = request.GET.get("show_whereabouts", "1") == "1"
    if is_athlete_user:
        show_training = show_training and athlete_can_view_training
        show_whereabouts = show_whereabouts and athlete_can_view_whereabouts
    if not show_training and not show_whereabouts:
        if is_athlete_user:
            show_training = athlete_can_view_training
            show_whereabouts = athlete_can_view_whereabouts
        else:
            show_training = True
            show_whereabouts = True

    zoom_mode = (request.GET.get("zoom") or "1").strip()
    if zoom_mode not in {"1", "3", "12"}:
        zoom_mode = "1"
    layout_mode = (request.GET.get("layout") or "stack").strip().lower()
    if layout_mode not in {"scroll", "stack"}:
        layout_mode = "stack"
    if is_athlete_user:
        athletes = [athlete]
        trainer_plans = []
        coach_options = []
    else:
        athletes = list(_filter_owned(Athlete.objects.order_by(Lower("name")), request))
        trainer_plans = list(_trainer_planning_qs(request).order_by(Lower("name")))
        coach_options = _coach_view_options(request.user)
    for plan in trainer_plans:
        plan.year_planner_filter_key = f"plan-{plan.id}"
    group_filter = (request.GET.get("athlete_group") or "all").strip()
    selected_filter_plan = None
    group_filtered_athlete_ids = {athlete_obj.id for athlete_obj in athletes}
    if is_athlete_user:
        group_filter = "all"
    elif group_filter.startswith("plan-"):
        raw_plan_id = group_filter.removeprefix("plan-")
        selected_filter_plan = next((plan for plan in trainer_plans if str(plan.id) == raw_plan_id), None)
        if selected_filter_plan:
            group_filtered_athlete_ids = set(
                AthleteBasePlanningSlot.objects
                .filter(
                    trainer_plan=selected_filter_plan,
                    block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
                    block__athlete__in=athletes,
                )
                .values_list("block__athlete_id", flat=True)
                .distinct()
            )
        else:
            group_filter = "all"
    else:
        group_filter = "all"

    show_basis = bool(
        not is_athlete_user
        and request.GET.get("basis", "0") == "1"
    )

    basis_plan = selected_filter_plan
    if show_basis and basis_plan is None:
        basis_owner = _active_coach_user(request)
        basis_name = f"Year Planner Basis All {basis_owner.pk}"
        if _active_coach_access_label(request) == 'view':
            basis_plan = TrainingPlan.objects.filter(owner=basis_owner, plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).first()
            if basis_plan is None:
                basis_plan = TrainingPlan(pk=-1, owner=basis_owner, name=basis_name, plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS)
        else:
            basis_plan, _ = TrainingPlan.objects.get_or_create(
                name=basis_name, owner=basis_owner, plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS,
                defaults={'week_phases_enabled': False},
            )

    requested_basis_ids = _clean_int_list(request.GET.getlist('basis_plans')) if not is_athlete_user and group_filter == 'all' else []
    extra_basis_plans = [plan for plan in trainer_plans if plan.id in requested_basis_ids]
    selected_basis_ids = [plan.id for plan in extra_basis_plans]
    basis_rows = []
    if show_basis:
        basis_rows.append((basis_plan, f"Basis - {selected_filter_plan.name if selected_filter_plan else 'All'}"))
    basis_rows.extend((plan, f"Basis - {plan.name}") for plan in extra_basis_plans)
    has_basis_rows = bool(basis_rows)

    visible_athletes = [athlete_obj for athlete_obj in athletes if athlete_obj.id in group_filtered_athlete_ids]
    if is_athlete_user:
        selected_ids = [athlete.id]
        selected_coach_ids = []
    else:
        athlete_ids = _clean_int_list(request.GET.getlist("athletes"))
        selected_ids = [athlete_id for athlete_id in athlete_ids if athlete_id in group_filtered_athlete_ids]
        available_coach_ids = {option["user"].id for option in coach_options}
        coach_ids = _clean_int_list(request.GET.getlist("coaches"))
        selected_coach_ids = [coach_id for coach_id in coach_ids if coach_id in available_coach_ids]

    selected_athletes = [a for a in visible_athletes if a.id in selected_ids]
    # Athlete Year Planner is strictly personal: no other athlete or coach
    # whereabouts are added to an athlete's rows.
    all_visible_athletes_selected = bool(visible_athletes) and set(selected_ids) == {a.id for a in visible_athletes}
    selected_coaches = [
        option for option in coach_options
        if option["user"].id in selected_coach_ids
    ]
    all_visible_coaches_selected = bool(coach_options) and set(selected_coach_ids) == {
        option["user"].id for option in coach_options
    }
    owner = athlete.owner if is_athlete_user and athlete.owner_id else _active_coach_user(request)
    race_days = {}
    basis_championships_by_day = {}
    if has_basis_rows and show_training:
        for championship in _year_planner_championships(owner, start_date, end_date):
            championship.selected_distances = []
            first_day = max(championship.date, start_date)
            last_day = min(championship.last_date, end_date)
            for offset in range((last_day - first_day).days + 1):
                basis_championships_by_day.setdefault(
                    first_day + timedelta(days=offset), []
                ).append(championship)
    selected_races = _year_planner_selected_races(selected_ids, owner, start_date, end_date)
    for race_entry in selected_races:
        race = race_entry.race_distance.race
        first_day = max(race.date, start_date)
        last_day = min(race.last_date, end_date)
        for offset in range((last_day - first_day).days + 1):
            day_races = race_days.setdefault((race_entry.athlete_id, first_day + timedelta(days=offset)), {})
            displayed_race = day_races.setdefault(race.id, race)
            if not hasattr(displayed_race, "selected_distances"):
                displayed_race.selected_distances = []
            distance_label = race_entry.race_distance.display_distance
            if distance_label not in displayed_race.selected_distances:
                displayed_race.selected_distances.append(distance_label)
    for attendance in _year_planner_attendances(selected_ids, owner, start_date, end_date):
        race = attendance.race
        first_day, last_day = max(race.date, start_date), min(race.last_date, end_date)
        for offset in range((last_day - first_day).days + 1):
            day_races = race_days.setdefault((attendance.athlete_id, first_day + timedelta(days=offset)), {})
            if race.id not in day_races:
                race.selected_distances = []
                day_races[race.id] = race
    entry_scope_filter = Q(athlete_id__in=selected_ids)
    if has_basis_rows:
        entry_scope_filter |= Q(athlete__isnull=True, basis_plan_id__in=[plan.id for plan, label in basis_rows])
    entries = (
        YearPlannerEntry.objects
        .filter(owner=owner, date__gte=start_date, date__lte=end_date)
        .filter(entry_scope_filter)
        .select_related("athlete")
    )
    entry_map = {
        (entry.athlete_id, entry.basis_plan_id, entry.date): entry
        for entry in entries
    }
    where_scope_filter = Q(athlete_id__in=selected_ids)
    if has_basis_rows:
        where_scope_filter |= Q(athlete__isnull=True, basis_plan_id__in=[plan.id for plan, label in basis_rows])
    whereabout_ranges = list(
        YearPlannerWhereabout.objects
        .filter(owner=owner, start_date__lte=end_date, end_date__gte=start_date)
        .filter(where_scope_filter)
        .select_related("athlete")
    )
    coach_whereabout_ranges = list(
        YearPlannerWhereabout.objects
        .filter(
            owner_id__in=selected_coach_ids,
            athlete__isnull=True,
            basis_plan__isnull=True,
            start_date__lte=end_date,
            end_date__gte=start_date,
        )
    )
    ranges_by_scope = {}
    for range_obj in whereabout_ranges:
        ranges_by_scope.setdefault((range_obj.athlete_id, range_obj.basis_plan_id), []).append(range_obj)
    coach_ranges_by_id = {}
    for range_obj in coach_whereabout_ranges:
        coach_ranges_by_id.setdefault(range_obj.owner_id, []).append(range_obj)
    day_index = {day: index for index, day in enumerate(days)}

    def row_ranges(athlete_id, basis_plan_id=None, coach_id=None):
        rendered = []
        seen_ranges = set()
        source_ranges = (
            coach_ranges_by_id.get(coach_id, [])
            if coach_id is not None
            else ranges_by_scope.get((athlete_id, basis_plan_id), [])
        )
        for range_obj in source_ranges:
            range_key = (
                range_obj.start_date,
                range_obj.end_date,
                range_obj.whereabouts_type,
                range_obj.note,
            )
            if range_key in seen_ranges:
                continue
            seen_ranges.add(range_key)
            visible_start = max(range_obj.start_date, start_date)
            visible_end = min(range_obj.end_date, end_date)
            start_index = day_index.get(visible_start)
            if start_index is None:
                continue
            span = (visible_end - visible_start).days + 1
            rendered.append({
                "id": range_obj.id,
                "whereabouts": range_obj.whereabouts_type,
                "note": range_obj.note,
                "start_date": range_obj.start_date.isoformat(),
                "end_date": range_obj.end_date.isoformat(),
                "visible_start": visible_start,
                "start_index": start_index,
                "span": span,
                "span_width": f"calc(var(--year-day-width) * {span})",
                "read_only": bool(is_athlete_user and range_obj.whereabouts_type == "camp"),
            })
        return rendered

    def row_range_cells(athlete_id, basis_plan_id=None, coach_id=None):
        cell_ranges = {}
        for item in row_ranges(athlete_id, basis_plan_id, coach_id):
            label_index = item["start_index"] + (item["span"] - 1) // 2
            for offset in range(item["span"]):
                index = item["start_index"] + offset
                if index < 0 or index >= len(days):
                    continue
                segment = dict(item)
                segment["is_start"] = offset == 0
                segment["is_end"] = offset == item["span"] - 1
                segment["show_label"] = index == label_index
                cell_ranges.setdefault(days[index], []).append(segment)
        for segments in cell_ranges.values():
            segments.sort(key=lambda segment: (segment["span"], segment["id"]))
            for index, segment in enumerate(segments):
                segment["overlap_count"] = len(segments)
                segment["overlap_index"] = index
                segment["show_overlap_label"] = len(segments) > 1 and index == 0
        return cell_ranges

    rows = []
    for row_basis_plan, basis_label in basis_rows:
        base_cells = []
        base_range_cells = row_range_cells(None, row_basis_plan.id)
        for day in days:
            base_cells.append({
                "date": day,
                "payload": _year_planner_entry_payload(entry_map.get((None, row_basis_plan.id, day))),
                "races": basis_championships_by_day.get(day, []),
                "where_ranges": base_range_cells.get(day, []),
            })
        rows.append({
            "label": basis_label,
            "scope": _year_planner_scope_key(None, row_basis_plan.id),
            "athlete": None,
            "cells": base_cells,
        })

    for athlete_obj in selected_athletes:
        cells = []
        athlete_range_cells = row_range_cells(athlete_obj.id)
        for day in days:
            cells.append({
                "date": day,
                "payload": _year_planner_entry_payload(entry_map.get((athlete_obj.id, None, day))),
                "races": list(race_days.get((athlete_obj.id, day), {}).values()) if show_training else [],
                "where_ranges": athlete_range_cells.get(day, []),
            })
        rows.append({
            "label": athlete_obj.name,
            "scope": _year_planner_scope_key(athlete_obj.id),
            "athlete": athlete_obj,
            "is_coach": False,
            "read_only": False,
            "cells": cells,
        })

    for option in selected_coaches:
        coach = option["user"]
        cells = []
        coach_range_cells = row_range_cells(None, coach_id=coach.id)
        for day in days:
            cells.append({
                "date": day,
                "payload": {"training": ""},
                "where_ranges": coach_range_cells.get(day, []),
            })
        rows.append({
            "label": coach.get_full_name() or coach.username,
            "scope": _year_planner_coach_scope_key(coach.id),
            "athlete": None,
            "is_coach": True,
            "read_only": False,
            "cells": cells,
        })

    period_options = [
        {"key": "season", "label": f"{year}/{str(year + 1)[-2:]}", "year": year},
        {"key": "current_next", "label": "Current / next month", "year": today.year},
        {"key": "outdoor", "label": f"Outdoor {year}", "year": year},
        {"key": "indoor", "label": f"Indoor {year}/{str(year + 1)[-2:]}", "year": year},
        {"key": "full", "label": f"Full year {year}", "year": year},
    ]

    def add_months(day, months):
        year_value = day.year + ((day.month - 1 + months) // 12)
        month_value = ((day.month - 1 + months) % 12) + 1
        return date(year_value, month_value, 1)

    def chunk_spans():
        if layout_mode == "scroll":
            return [(0, len(days), period["label"])]
        months_per_chunk = int(zoom_mode)
        spans = []
        current = date(start_date.year, start_date.month, 1)
        while current <= end_date:
            chunk_start = max(current, start_date)
            next_month = add_months(current, months_per_chunk)
            chunk_end = min(next_month - timedelta(days=1), end_date)
            start_index = (chunk_start - start_date).days
            end_index = (chunk_end - start_date).days + 1
            if start_index < end_index:
                label = chunk_start.strftime("%b %Y")
                if chunk_start.month != chunk_end.month or chunk_start.year != chunk_end.year:
                    label = f"{chunk_start.strftime('%b %Y')} - {chunk_end.strftime('%b %Y')}"
                spans.append((start_index, end_index, label))
            current = next_month
        return spans

    chunks = []
    for start_index, end_index, label in chunk_spans():
        chunk_months = []
        for day in days[start_index:end_index]:
            key = (day.year, day.month)
            if not chunk_months or chunk_months[-1]['key'] != key:
                chunk_months.append({'key': key, 'label': day.strftime('%B %Y'), 'count': 0})
            chunk_months[-1]['count'] += 1
        chunks.append({
            'months': chunk_months,
            "label": label,
            "days": days[start_index:end_index],
            "rows": [
                {
                    "label": row["label"],
                    "scope": row["scope"],
                    "athlete": row["athlete"],
                    "is_coach": row.get("is_coach", False),
                    "read_only": row.get("read_only", False),
                    "cells": row["cells"][start_index:end_index],
                }
                for row in rows
            ],
        })

    # Join adjacent race days within each visible calendar row/chunk.
    for chunk in chunks:
        for row in chunk["rows"]:
            cells = row["cells"]
            index = 0
            while index < len(cells):
                race_ids = tuple(race.id for race in cells[index].get("races", []))
                if not race_ids:
                    index += 1
                    continue
                stop = index + 1
                while stop < len(cells) and tuple(race.id for race in cells[stop].get("races", [])) == race_ids:
                    stop += 1
                cells[index]["race_span"] = stop - index
                cells[index]["race_span_extra"] = stop - index - 1
                index = stop

    show_detailed_camps = (
        bool(getattr(athlete, "year_planner_whereabouts_enabled", False)) if is_athlete_user
        else CoachSettings.objects.filter(user=owner, detailed_camps_enabled=True).exists()
    )
    selection_open = request.GET.get('selection_open') == '1'
    selected_labels = [athlete_obj.name for athlete_obj in selected_athletes]
    selected_labels.extend(label for _plan, label in basis_rows)
    selected_labels.extend(
        option["user"].get_full_name() or option["user"].username
        for option in selected_coaches
    )
    if len(selected_labels) == 1:
        selection_summary = selected_labels[0]
    elif selected_labels:
        selection_summary = (
            f"{len(selected_ids)} Athlete{'s' if len(selected_ids) != 1 else ''} · "
            f"{len(basis_rows)} Basis · "
            f"{len(selected_coach_ids)} Coach{'es' if len(selected_coach_ids) != 1 else ''}"
        )
    else:
        selection_summary = "None selected"
    selection_initial_tab = "athletes" if selected_ids else ("basis" if basis_rows else ("coaches" if selected_coach_ids else "athletes"))
    return render(request, "core/year_planner.html", {
        "show_detailed_camps": show_detailed_camps,
        "athletes": visible_athletes,
        "trainer_plans": trainer_plans,
        "group_filter": group_filter,
        "selected_filter_plan": selected_filter_plan,
        "basis_options": trainer_plans if not is_athlete_user and group_filter == "all" else [],
        "selected_basis_ids": selected_basis_ids,
        "selected_basis_count": len(basis_rows),
        "selection_open": selection_open,
        "selection_summary": selection_summary,
        "selection_initial_tab": selection_initial_tab,
        "selected_ids": selected_ids,
        "all_visible_athletes_selected": all_visible_athletes_selected,
        "coaches": coach_options,
        "selected_coach_ids": selected_coach_ids,
        "all_visible_coaches_selected": all_visible_coaches_selected,
        "rows": rows,
        "days": days,
        "chunks": chunks,
        "show_basis": show_basis,
        "year": year,
        "previous_year": period["previous_year"],
        "next_year": period["next_year"],
        "period_mode": period_mode,
        "period_label": period["label"],
        "period_options": period_options,
        "show_training": show_training,
        "show_whereabouts": show_whereabouts,
        "zoom_mode": zoom_mode,
        "layout_mode": layout_mode,
        "training_choices": YearPlannerEntry.TRAINING_CHOICES,
        "whereabouts_choices": YearPlannerEntry.WHEREABOUTS_CHOICES,
        "is_athlete_user": is_athlete_user,
        "year_planner_read_only": is_athlete_user,
        "year_planner_whereabouts_editable": bool(is_athlete_user and athlete_can_view_whereabouts) or not is_athlete_user,
        "athlete_can_view_year_planner_training": athlete_can_view_training,
        "athlete_can_view_year_planner_whereabouts": athlete_can_view_whereabouts,
    })


@login_required
@require_http_methods(["POST"])
def year_planner_training_batch_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse({"ok": False}, status=403)
    try:
        payload = json.loads(request.body.decode("utf-8"))
        cells = payload["cells"]
        if not isinstance(cells, list) or not cells or len(cells) > 1000:
            raise ValueError
        scopes, changes = {}, {}
        for cell in cells:
            scope = cell["scope"]
            day = date.fromisoformat(cell["date"])
            training = cell["training"]
            if not isinstance(scope, str) or training not in dict(YearPlannerEntry.TRAINING_CHOICES):
                raise ValueError
            if scope not in scopes:
                scopes[scope] = _year_planner_scope_target(request, scope)
            changes[(scope, day)] = training
    except (ValueError, TypeError, KeyError):
        return JsonResponse({"ok": False, "error": "Invalid periodisation cells"}, status=400)
    except LookupError:
        return JsonResponse({"ok": False, "error": "Athlete not found"}, status=404)
    owner = _active_coach_user(request)
    with transaction.atomic():
        for scope, (athlete_obj, basis_plan) in scopes.items():
            days = {day: value for (key, day), value in changes.items() if key == scope}
            if athlete_obj:
                protected_races = [entry.race_distance.race for entry in _year_planner_selected_races([athlete_obj.id], owner, min(days), max(days))]
                protected_races += [entry.race for entry in _year_planner_attendances([athlete_obj.id], owner, min(days), max(days))]
                for race in protected_races:
                    days = {day: value for day, value in days.items() if not race.date <= day <= race.last_date}
            elif basis_plan:
                for race in _year_planner_championships(owner, min(days), max(days)):
                    days = {day: value for day, value in days.items() if not race.date <= day <= race.last_date}
            if not days:
                continue
            entries = YearPlannerEntry.objects.filter(owner=owner, athlete=athlete_obj, basis_plan=basis_plan, date__in=days)
            existing = {entry.date: entry for entry in entries.order_by("date").select_for_update()}
            entries.filter(date__in=[day for day, value in days.items() if not value]).delete()
            updates, creates = [], []
            for day, value in days.items():
                if not value:
                    continue
                if day in existing:
                    existing[day].training_type = value
                    existing[day].updated_at = timezone.now()
                    updates.append(existing[day])
                else:
                    creates.append(YearPlannerEntry(owner=owner, athlete=athlete_obj, basis_plan=basis_plan, date=day, training_type=value))
            YearPlannerEntry.objects.bulk_update(updates, ["training_type", "updated_at"])
            YearPlannerEntry.objects.bulk_create(creates)
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["POST"])
def year_planner_training_resize_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Not allowed"}, status=403)
    try:
        payload = json.loads(request.body.decode("utf-8"))
        source_start, source_end, start, end = [
            date.fromisoformat(payload[key])
            for key in ("source_start", "source_end", "start", "end")
        ]
        training = payload["training"]
        scope = payload["scope"]
        if not isinstance(scope, str):
            raise ValueError
        if not training or training not in dict(YearPlannerEntry.TRAINING_CHOICES):
            raise ValueError
        if source_start > source_end or start > end or (max(end, source_end) - min(start, source_start)).days > 730:
            raise ValueError
        # Resize exactly one edge; moving a whole block is a separate action.
        if start != source_start and end != source_end:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return JsonResponse({"ok": False, "error": "Invalid periodisation range"}, status=400)
    try:
        athlete_obj, basis_plan = _year_planner_scope_target(request, scope)
    except ValueError:
        return JsonResponse({"ok": False}, status=400)
    except LookupError:
        return JsonResponse({"ok": False}, status=404)
    owner = _active_coach_user(request)
    range_start, range_end = min(start, source_start), max(end, source_end)
    if athlete_obj and (_year_planner_selected_races([athlete_obj.id], owner, range_start, range_end).exists() or _year_planner_attendances([athlete_obj.id], owner, range_start, range_end).exists()):
        return JsonResponse({"ok": False, "error": "Race days cannot be resized"}, status=409)
    if basis_plan and _year_planner_championships(owner, range_start, range_end).exists():
        return JsonResponse({"ok": False, "error": "Race days cannot be resized"}, status=409)
    with transaction.atomic():
        # Default ordering joins the nullable athlete for its name. PostgreSQL
        # cannot lock that outer join for a Basis row, which has no athlete.
        entries = YearPlannerEntry.objects.order_by("date").select_for_update().filter(owner=owner, athlete=athlete_obj, basis_plan=basis_plan)
        source = list(entries.filter(date__range=(source_start, source_end)))
        if len(source) != (source_end - source_start).days + 1 or any(entry.training_type != training for entry in source):
            return JsonResponse({"ok": False, "error": "Periodisation changed; refresh the page"}, status=409)
        entries.filter(date__range=(source_start, source_end)).exclude(date__range=(start, end)).delete()
        for offset in range((end - start).days + 1):
            YearPlannerEntry.objects.update_or_create(
                owner=owner, athlete=athlete_obj, basis_plan=basis_plan,
                date=start + timedelta(days=offset), defaults={"training_type": training},
            )
    return JsonResponse({"ok": True})


@login_required
@require_http_methods(["POST"])
def year_planner_entry_save_view(request):
    athlete = _athlete_for_user(request.user)
    if athlete and not request.user.is_staff and not request.user.is_superuser:
        return JsonResponse({"ok": False, "error": "Not allowed"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON"}, status=400)

    scope = (payload.get("scope") or "").strip()
    try:
        entry_date = _parse_iso_date(payload.get("date"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Invalid date"}, status=400)
    if not entry_date:
        return JsonResponse({"ok": False, "error": "Date is required"}, status=400)

    owner = _active_coach_user(request)
    try:
        athlete_obj, basis_plan = _year_planner_scope_target(request, scope)
    except ValueError:
        return JsonResponse({"ok": False, "error": "Invalid scope"}, status=400)
    except LookupError:
        return JsonResponse({"ok": False, "error": "Athlete not found"}, status=404)

    training_type = (payload.get("training") or "").strip()

    if athlete_obj and (_year_planner_selected_races([athlete_obj.id], owner, entry_date, entry_date).exists() or _year_planner_attendances([athlete_obj.id], owner, entry_date, entry_date).exists()):
        return JsonResponse({"ok": False, "error": "Race day: training phase cannot be changed"}, status=409)
    if basis_plan and _year_planner_championships(owner, entry_date, entry_date).exists():
        return JsonResponse({"ok": False, "error": "Championship day: training phase cannot be changed"}, status=409)

    allowed_training = {choice[0] for choice in YearPlannerEntry.TRAINING_CHOICES}
    if training_type not in allowed_training:
        return JsonResponse({"ok": False, "error": "Invalid training type"}, status=400)

    if not training_type:
        YearPlannerEntry.objects.filter(
            owner=owner,
            athlete=athlete_obj,
            basis_plan=basis_plan,
            date=entry_date,
        ).delete()
        return JsonResponse({"ok": True, "deleted": True})

    entry, _ = YearPlannerEntry.objects.update_or_create(
        owner=owner,
        athlete=athlete_obj,
        basis_plan=basis_plan,
        date=entry_date,
        defaults={
            "training_type": training_type,
        },
    )
    return JsonResponse({"ok": True, "entry": _year_planner_entry_payload(entry)})


@login_required
@require_http_methods(["POST"])
def year_planner_whereabout_save_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_athlete_user and not getattr(athlete, "year_planner_whereabouts_enabled", False):
        return JsonResponse({"ok": False, "error": "Not allowed"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON"}, status=400)

    scope = (payload.get("scope") or "").strip()
    if is_athlete_user:
        if scope != _year_planner_scope_key(athlete.id):
            return JsonResponse({"ok": False, "error": "Target not found"}, status=404)
        if isinstance(payload.get("ranges"), list) or isinstance(payload.get("scopes"), list) or payload.get("move_id"):
            return JsonResponse({"ok": False, "error": "Not allowed"}, status=403)
        athlete_obj, basis_plan, coach = athlete, None, None
    else:
        try:
            athlete_obj, basis_plan, coach = _year_planner_whereabout_scope_target(request, scope)
        except ValueError:
            return JsonResponse({"ok": False, "error": "Invalid scope"}, status=400)
        except LookupError:
            return JsonResponse({"ok": False, "error": "Target not found"}, status=404)

    if coach and not _can_manage_year_planner_coach_whereabouts(request, coach):
        return JsonResponse({"ok": False, "error": "Coach not found"}, status=403)
    target_owner = athlete.owner if is_athlete_user else (coach or _active_coach_user(request))
    if is_athlete_user and target_owner is None:
        return JsonResponse({"ok": False, "error": "Not allowed"}, status=403)

    def range_payload(range_obj):
        if range_obj.athlete_id is None and range_obj.basis_plan_id is None:
            range_scope = _year_planner_coach_scope_key(range_obj.owner_id)
        else:
            range_scope = _year_planner_scope_key(range_obj.athlete_id, range_obj.basis_plan_id)
        return {
            "id": range_obj.id,
            "scope": range_scope,
            "start_date": range_obj.start_date.isoformat(),
            "end_date": range_obj.end_date.isoformat(),
            "whereabouts": range_obj.whereabouts_type,
            "note": range_obj.note,
        }

    allowed_whereabouts = {choice[0] for choice in YearPlannerWhereabout.WHEREABOUTS_CHOICES}
    if is_athlete_user:
        allowed_whereabouts.discard("camp")
    ranges_payload = payload.get("ranges")
    if isinstance(ranges_payload, list):
        validated_ranges = []
        for item in ranges_payload:
            if not isinstance(item, dict):
                return JsonResponse({"ok": False, "error": "Invalid range"}, status=400)
            try:
                start_date = _parse_iso_date(item.get("start_date"))
                end_date = _parse_iso_date(item.get("end_date"))
            except (TypeError, ValueError):
                return JsonResponse({"ok": False, "error": "Invalid date"}, status=400)
            if not start_date or not end_date:
                return JsonResponse({"ok": False, "error": "Date is required"}, status=400)
            if end_date < start_date:
                start_date, end_date = end_date, start_date
            whereabouts_type = (item.get("whereabouts") or "").strip()
            if whereabouts_type not in allowed_whereabouts:
                return JsonResponse({"ok": False, "error": "Invalid whereabouts type"}, status=400)
            validated_ranges.append({
                "start_date": start_date,
                "end_date": end_date,
                "whereabouts_type": whereabouts_type,
                "note": (item.get("note") or "").strip()[:120],
            })
        if payload.get("replace"):
            try:
                replace_start = _parse_iso_date(payload.get("replace_start"))
                replace_end = _parse_iso_date(payload.get("replace_end"))
            except (TypeError, ValueError):
                replace_start = None
                replace_end = None
            if not replace_start or not replace_end:
                if validated_ranges:
                    replace_start = min(item["start_date"] for item in validated_ranges)
                    replace_end = max(item["end_date"] for item in validated_ranges)
                else:
                    return JsonResponse({"ok": False, "error": "Replace range is required"}, status=400)
            if replace_end < replace_start:
                replace_start, replace_end = replace_end, replace_start
            YearPlannerWhereabout.objects.filter(
                owner=target_owner,
                athlete=athlete_obj,
                basis_plan=basis_plan,
                start_date__lte=replace_end,
                end_date__gte=replace_start,
            ).delete()
        created_ranges = [
            YearPlannerWhereabout(
                owner=target_owner,
                athlete=athlete_obj,
                basis_plan=basis_plan,
                start_date=item["start_date"],
                end_date=item["end_date"],
                whereabouts_type=item["whereabouts_type"],
                note=item["note"],
            )
            for item in validated_ranges
        ]
        YearPlannerWhereabout.objects.bulk_create(created_ranges)
        return JsonResponse({"ok": True, "ranges": [range_payload(range_obj) for range_obj in created_ranges]})

    scopes_payload = payload.get("scopes")
    if isinstance(scopes_payload, list) and scopes_payload:
        try:
            start_date = _parse_iso_date(payload.get("start_date"))
            end_date = _parse_iso_date(payload.get("end_date"))
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Invalid date"}, status=400)
        if not start_date or not end_date:
            return JsonResponse({"ok": False, "error": "Date is required"}, status=400)
        if end_date < start_date:
            start_date, end_date = end_date, start_date

        whereabouts_type = (payload.get("whereabouts") or "").strip()
        note = (payload.get("note") or "").strip()[:120]
        if whereabouts_type not in allowed_whereabouts:
            return JsonResponse({"ok": False, "error": "Invalid whereabouts type"}, status=400)

        targets = []
        seen_scopes = set()
        for target_scope in scopes_payload:
            target_scope = (target_scope or "").strip()
            try:
                target_athlete, target_basis_plan, target_coach = _year_planner_whereabout_scope_target(request, target_scope)
            except (ValueError, LookupError):
                return JsonResponse({"ok": False, "error": "Invalid scope"}, status=400)
            if target_basis_plan or target_scope in seen_scopes:
                continue
            if target_coach and not _can_manage_year_planner_coach_whereabouts(request, target_coach):
                return JsonResponse({"ok": False, "error": "Coach not found"}, status=403)
            seen_scopes.add(target_scope)
            targets.append((target_athlete, target_coach, target_coach or _active_coach_user(request)))
        if not targets:
            return JsonResponse({"ok": False, "error": "No selected rows"}, status=400)

        range_id = payload.get("id")
        existing = None
        if range_id:
            existing = YearPlannerWhereabout.objects.filter(id=range_id).first()

        saved_ranges = []
        for target_athlete, target_coach, target_owner in targets:
            if existing and (
                existing.owner_id == target_owner.id
                and existing.athlete_id == (target_athlete.id if target_athlete else None)
                and existing.basis_plan_id is None
            ):
                existing.start_date = start_date
                existing.end_date = end_date
                existing.whereabouts_type = whereabouts_type
                existing.note = note
                existing.save(update_fields=["start_date", "end_date", "whereabouts_type", "note"])
                saved_ranges.append(existing)
                continue
            YearPlannerWhereabout.objects.filter(
                owner=target_owner,
                athlete=target_athlete,
                basis_plan=None,
                start_date=start_date,
                end_date=end_date,
                whereabouts_type=whereabouts_type,
                note=note,
            ).delete()
            saved_ranges.append(YearPlannerWhereabout.objects.create(
                owner=target_owner,
                athlete=target_athlete,
                start_date=start_date,
                end_date=end_date,
                whereabouts_type=whereabouts_type,
                note=note,
            ))
        return JsonResponse({"ok": True, "ranges": [range_payload(range_obj) for range_obj in saved_ranges]})

    try:
        start_date = _parse_iso_date(payload.get("start_date"))
        end_date = _parse_iso_date(payload.get("end_date"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Invalid date"}, status=400)
    if not start_date or not end_date:
        return JsonResponse({"ok": False, "error": "Date is required"}, status=400)
    if end_date < start_date:
        start_date, end_date = end_date, start_date

    whereabouts_type = (payload.get("whereabouts") or "").strip()
    note = (payload.get("note") or "").strip()[:120]
    if whereabouts_type not in allowed_whereabouts:
        return JsonResponse({"ok": False, "error": "Invalid whereabouts type"}, status=400)

    move_id = payload.get("move_id")
    source_scope = (payload.get("source_scope") or "").strip()
    if move_id:
        try:
            source_athlete, source_basis_plan, source_coach = _year_planner_whereabout_scope_target(
                request, source_scope
            )
        except ValueError:
            return JsonResponse({"ok": False, "error": "Invalid source scope"}, status=400)
        except LookupError:
            return JsonResponse({"ok": False, "error": "Source not found"}, status=404)
        if source_coach and not _can_manage_year_planner_coach_whereabouts(request, source_coach):
            return JsonResponse({"ok": False, "error": "Source not found"}, status=403)
        source_owner = source_coach or _active_coach_user(request)
        range_obj = YearPlannerWhereabout.objects.filter(
            id=move_id,
            owner=source_owner,
            athlete=source_athlete,
            basis_plan=source_basis_plan,
        ).first()
        if not range_obj:
            return JsonResponse({"ok": False, "error": "Source not found"}, status=404)
        range_obj.owner = target_owner
        range_obj.athlete = athlete_obj
        range_obj.basis_plan = basis_plan
        range_obj.start_date = start_date
        range_obj.end_date = end_date
        range_obj.whereabouts_type = whereabouts_type
        range_obj.note = note
        range_obj.save(update_fields=[
            "owner", "athlete", "basis_plan", "start_date", "end_date",
            "whereabouts_type", "note",
        ])
        return JsonResponse({"ok": True, "range": range_payload(range_obj)})

    range_id = payload.get("id")
    if is_athlete_user and range_id:
        athlete_existing = YearPlannerWhereabout.objects.filter(
            owner=target_owner,
            athlete=athlete,
            basis_plan__isnull=True,
            id=range_id,
        ).first()
        if not athlete_existing:
            return JsonResponse({"ok": False, "error": "Target not found"}, status=404)
        if athlete_existing.whereabouts_type == "camp":
            return JsonResponse({"ok": False, "error": "Camps can only be changed via Camps"}, status=403)
    if range_id:
        existing = YearPlannerWhereabout.objects.filter(owner=target_owner, id=range_id).first()
        if existing and (
            existing.athlete_id != (athlete_obj.id if athlete_obj else None)
            or existing.basis_plan_id != (basis_plan.id if basis_plan else None)
        ):
            range_id = None

    if not whereabouts_type:
        if range_id:
            YearPlannerWhereabout.objects.filter(owner=target_owner, id=range_id).delete()
        return JsonResponse({"ok": True, "deleted": True})

    if range_id:
        range_obj, _ = YearPlannerWhereabout.objects.update_or_create(
            owner=target_owner,
            id=range_id,
            defaults={
                "athlete": athlete_obj,
                "basis_plan": basis_plan,
                "start_date": start_date,
                "end_date": end_date,
                "whereabouts_type": whereabouts_type,
                "note": note,
            },
        )
    else:
        range_obj = YearPlannerWhereabout.objects.create(
            owner=target_owner,
            athlete=athlete_obj,
            basis_plan=basis_plan,
            start_date=start_date,
            end_date=end_date,
            whereabouts_type=whereabouts_type,
            note=note,
        )
    return JsonResponse({
        "ok": True,
        "range": range_payload(range_obj),
    })


@login_required
@require_http_methods(["GET", "POST"])
def trainer_planning_detail_view(request, plan_id: int):
    plan = get_object_or_404(_trainer_planning_qs(request), id=plan_id)
    errors = []

    if request.method == "POST":
        new_name = (request.POST.get("name") or "").strip()
        plan.auto_wucd_enabled = request.POST.get("auto_wucd_enabled") == "on"
        plan.auto_wu_m = _clean_non_negative_int(request.POST.get("auto_wu_m"))
        plan.auto_cd_m = _clean_non_negative_int(request.POST.get("auto_cd_m"))
        if not new_name:
            errors.append("Name is required.")
        elif _trainer_planning_qs(request).exclude(id=plan.id).filter(name=new_name).exists():
            errors.append("Er bestaat al een planning met deze naam.")
        else:
            plan.name = new_name
            try:
                plan.save(update_fields=["name", "auto_wucd_enabled", "auto_wu_m", "auto_cd_m", "updated_at"])
            except IntegrityError:
                errors.append("Er bestaat al een planning met deze naam.")
            else:
                if request.POST.get("autosave") == "1":
                    return HttpResponse("", status=204)
                if (request.POST.get("next") or "").strip() == "overview":
                    return redirect("trainer_planning")
                return redirect("trainer_planning_detail", plan_id=plan.id)

    date_value = (request.GET.get("date") or "").strip()
    try:
        anchor_day = _parse_iso_date(date_value) if date_value else date.today()
    except ValueError:
        anchor_day = date.today()

    week_start = anchor_day - timedelta(days=anchor_day.weekday())
    prev_week = week_start - timedelta(days=7)
    next_week = week_start + timedelta(days=7)
    try:
        visible_weeks = int((request.GET.get("weeks") or "12").strip())
    except ValueError:
        visible_weeks = 12
    visible_weeks = max(1, min(12, visible_weeks))
    week_end = week_start + timedelta(days=(visible_weeks * 7) - 1)
    days = [week_start + timedelta(days=i) for i in range(visible_weeks * 7)]
    week_starts = [week_start + timedelta(days=7 * i) for i in range(visible_weeks)]
    week_options = [1, 2, 3, 4, 6, 8, 12]
    today_week_start = date.today() - timedelta(days=date.today().weekday())
    week_clipboard = request.session.get("week_clipboard") or {}
    clipboard_plan_id = week_clipboard.get("source_plan_id") if isinstance(week_clipboard, dict) else None
    clipboard_week_start = week_clipboard.get("source_week_start") if isinstance(week_clipboard, dict) else ""
    has_week_clipboard = bool(week_clipboard)

    slots = (
        TrainingSlot.objects
        .filter(plan=plan, athlete__isnull=True, date__in=days)
        .prefetch_related("segments")
    )
    slot_map = {(slot.date, int(slot.slot_index)): slot for slot in slots}

    targeted_athlete_ids = set(plan.targeted_athlete_ids())
    from .slots import _annotate_group_main_paces
    for slot in slot_map.values():
        _annotate_group_main_paces(slot, plan)
    targeted_athlete_ids |= set(
        AthleteBasePlanningSlot.objects
        .filter(
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
            block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
        )
        .values_list("block__athlete_id", flat=True)
        .distinct()
    )
    targeted_athlete_ids.discard(None)
    year_training_by_athlete_day = {}
    if targeted_athlete_ids:
        for entry in YearPlannerEntry.objects.filter(
            owner=plan.owner,
            date__gte=week_start,
            date__lte=week_end,
        ).filter(
            Q(athlete_id__in=targeted_athlete_ids) | Q(athlete__isnull=True)
        ).only("athlete_id", "date", "training_type"):
            year_training_by_athlete_day[(entry.athlete_id, entry.date)] = entry.training_type or ""

    year_training_colors = {
        "recovery": "#f8f8f0",
        "aerobe": "#f06f5f",
        "specific": "#bfe7bf",
        "intense": "#b7d7ff",
        "racing": "#4a90d9",
        "taper": "#f2c200",
    }

    def trainer_week_training_style(week_days):
        if not targeted_athlete_ids:
            return ""
        counts = {key: 0 for key in year_training_colors}
        for athlete_id in targeted_athlete_ids:
            has_athlete_year_planning = any(
                (athlete_id, day) in year_training_by_athlete_day
                for day in week_days
            )
            if not has_athlete_year_planning:
                continue
            for day in week_days:
                value = (
                    year_training_by_athlete_day.get((athlete_id, day))
                    or year_training_by_athlete_day.get((None, day), "")
                )
                if value in counts:
                    counts[value] += 1

        items = [(value, count) for value, count in counts.items() if count > 0]
        if not items:
            return ""
        if len(items) == 1:
            value = items[0][0]
            return f"background: {year_training_colors[value]};"

        total = sum(count for _value, count in items) or 1
        cursor = 0.0
        stops = []
        for value, count in items:
            start_pct = cursor
            cursor += (count / total) * 100.0
            color = year_training_colors[value]
            stops.append(f"{color} {start_pct:.2f}%, {color} {cursor:.2f}%")
        return f"background: linear-gradient(135deg, {', '.join(stops)});"

    championships_by_day = {}
    championships = RaceEvent.objects.filter(
        owner=plan.owner, race_type="championship", date__lte=week_end,
    ).filter(
        Q(end_date__gte=week_start) | Q(end_date__isnull=True, date__gte=week_start)
    ).only("id", "name", "date", "end_date").order_by("date", "name", "id")
    for championship in championships:
        day = max(championship.date, week_start)
        last_day = min(championship.last_date, week_end)
        while day <= last_day:
            championships_by_day.setdefault(day, []).append(championship)
            day += timedelta(days=1)

    week_rows = []
    for visible_week_start in week_starts:
        week_days = [visible_week_start + timedelta(days=i) for i in range(7)]
        rows = []
        for slot_index, label in ((1, "AM"), (2, "PM")):
            rows.append({
                "slot_index": slot_index,
                "label": label,
                "cells": [
                    {"day": day, "slot": slot_map.get((day, slot_index))}
                    for day in week_days
                ],
            })
        week_rows.append({
            "week_start": visible_week_start,
            "week_end": visible_week_start + timedelta(days=6),
            "days": week_days,
            "day_headers": [{"day": day, "championships": championships_by_day.get(day, [])}
                            for day in week_days],
            "rows": rows,
            "week_phase_style": trainer_week_training_style(week_days),
            "is_current_week": visible_week_start == today_week_start,
            "has_clipboard_source": (
                clipboard_plan_id == plan.id and clipboard_week_start == visible_week_start.isoformat()
            ),
        })

    return render(
        request,
        "core/trainer_planning_detail.html",
        {
            "plan": plan,
            "week_start": week_start,
            "week_end": week_end,
            "prev_week": prev_week,
            "next_week": next_week,
            "visible_weeks": visible_weeks,
            "week_options": week_options,
            "date_value": anchor_day.isoformat(),
            "days": days,
            "week_rows": week_rows,
            "has_week_clipboard": has_week_clipboard,
            "planner_undo": latest_paste_undo(request, "general", plan),
            "selected_plan": plan,
            "selected_athlete": None,
            "display_mode": "core_only",
            "errors": errors,
        },
    )


def _parse_month_day(value: str):
    value = (value or "").strip()
    parts = value.split("-")
    if len(parts) != 2:
        raise ValueError("bad month-day")

    day = int(parts[0])
    month = int(parts[1])
    if month < 1 or month > 12:
        raise ValueError("bad month")
    if day < 1 or day > py_calendar.monthrange(2024, month)[1]:
        raise ValueError("bad day")
    return month, day


def _month_day_index(month: int, day: int) -> int:
    return date(2024, int(month), int(day)).timetuple().tm_yday


def _month_day_from_index(day_index: int):
    day = date(2024, 1, 1) + timedelta(days=int(day_index) - 1)
    return day.month, day.day


def _block_covered_days(start_month: int, start_day: int, end_month: int, end_day: int):
    start_idx = _month_day_index(start_month, start_day)
    end_idx = _month_day_index(end_month, end_day)
    if start_idx <= end_idx:
        return set(range(start_idx, end_idx + 1))
    return set(range(start_idx, 367)) | set(range(1, end_idx + 1))


def _validate_base_planning_coverage(block_values):
    coverage = {}
    for value in block_values:
        days = _block_covered_days(
            value["start_month"],
            value["start_day"],
            value["end_month"],
            value["end_day"],
        )
        for day_index in days:
            coverage.setdefault(day_index, []).append(value["label"] or f"Block {value['sort_order']}")

    missing = [day_index for day_index in range(1, 367) if day_index not in coverage]
    overlap = [day_index for day_index, labels in coverage.items() if len(labels) > 1]

    errors = []
    if missing:
        errors.append("Not every day of the year is covered.")
    if overlap:
        errors.append("Er zijn overlappende datumranges.")
    return errors


def _next_month_day_after(month: int, day: int):
    day_index = _month_day_index(month, day)
    if day_index >= 366:
        return None
    return _month_day_from_index(day_index + 1)


def _base_planning_edit_blocks(athlete, planning_kind):
    """Return the newest block revision used by the base-planning editor."""
    blocks = list(
        AthleteBasePlanningBlock.objects
        .filter(athlete=athlete, planning_kind=planning_kind)
        .prefetch_related("slots")
        .order_by("effective_from", "sort_order", "start_month", "start_day", "id")
    )
    if not blocks:
        return []
    latest = max(block.effective_from for block in blocks)
    return [block for block in blocks if block.effective_from == latest]


def _ensure_future_base_planning_revision(athlete, planning_kind):
    """Fork the editable base planning so changes start tomorrow."""
    blocks = _base_planning_edit_blocks(athlete, planning_kind)
    if not blocks:
        return []

    effective_from = date.today() + timedelta(days=1)
    latest = max(block.effective_from for block in blocks)
    if latest >= effective_from:
        return blocks

    source_blocks = sorted(blocks, key=lambda block: (block.sort_order, block.id))
    with transaction.atomic():
        copied_blocks = []
        for source_block in source_blocks:
            target_block = AthleteBasePlanningBlock.objects.create(
                athlete=athlete,
                planning_kind=planning_kind,
                label=source_block.label,
                start_month=source_block.start_month,
                start_day=source_block.start_day,
                end_month=source_block.end_month,
                end_day=source_block.end_day,
                effective_from=effective_from,
                sort_order=source_block.sort_order,
            )
            _copy_base_block_slots(source_block, target_block)
            copied_blocks.append(target_block)
        return copied_blocks


def _map_base_block_ids_to_edit_revision(athlete, planning_kind, block_ids):
    """Map IDs from the rendered revision to tomorrow's editable revision."""
    posted_blocks = list(
        AthleteBasePlanningBlock.objects
        .filter(athlete=athlete, planning_kind=planning_kind, id__in=block_ids)
        .order_by("effective_from", "sort_order", "start_month", "start_day", "id")
    )
    editable_blocks = _ensure_future_base_planning_revision(athlete, planning_kind)
    if not posted_blocks or not editable_blocks:
        return {int(block_id): int(block_id) for block_id in block_ids if str(block_id).isdigit()}

    editable_by_order = {
        block.sort_order: block.id
        for block in editable_blocks
    }
    return {
        int(block.id): editable_by_order.get(block.sort_order, block.id)
        for block in posted_blocks
    }


def _base_slot_id_map(source_blocks, target_blocks):
    source_by_order = {block.sort_order: block for block in source_blocks}
    target_by_order = {block.sort_order: block for block in target_blocks}
    mapping = {}
    for sort_order, source_block in source_by_order.items():
        target_block = target_by_order.get(sort_order)
        if not target_block:
            continue
        target_slots = {
            (slot.weekday, slot.slot_index): slot
            for slot in target_block.slots.all()
        }
        for source_slot in source_block.slots.all():
            target_slot = target_slots.get((source_slot.weekday, source_slot.slot_index))
            if target_slot:
                mapping[str(source_slot.id)] = target_slot.id
    return mapping


def _copy_base_block_slots(source_block, target_block):
    for source_slot in source_block.slots.all():
        AthleteBasePlanningSlot.objects.create(
            block=target_block,
            weekday=source_slot.weekday,
            slot_index=source_slot.slot_index,
            mode=source_slot.mode,
            trainer_plan=source_slot.trainer_plan,
            training_text=source_slot.training_text,
            running_zero_zone=source_slot.running_zero_zone,
        )
    _ensure_base_block_slots(target_block)


def _ensure_base_block_slots(block):
    existing = {
        (slot.weekday, slot.slot_index)
        for slot in block.slots.all()
    }
    to_create = []
    for weekday in range(7):
        for slot_index in (1, 2):
            if (weekday, slot_index) not in existing:
                to_create.append(AthleteBasePlanningSlot(
                    block=block,
                    weekday=weekday,
                    slot_index=slot_index,
                    mode=AthleteBasePlanningSlot.MODE_REST,
                ))
    if to_create:
        AthleteBasePlanningSlot.objects.bulk_create(to_create)


def _base_training_display_parts(text: str):
    labels = {
        "WU": "WU",
        "MOB": "Mob",
        "SPR": "Sprint",
        "CORE": "Main",
        "CORE2": "Strength",
        "ALT": "Alt",
        "CD": "CD",
    }
    values = {key: "" for key in labels}
    raw = (text or "").strip()
    if not raw:
        return []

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

    return [
        {"label": labels[key], "text": values[key]}
        for key in ("WU", "MOB", "SPR", "CORE", "CORE2", "ALT", "CD")
        if values[key]
    ]


def _base_pill_class(text: str):
    s = (text or "").lower()
    if "race" in s:
        return "base-pill-race"
    if "z6" in s or "z 6" in s:
        return "base-pill-z6"
    if (
        "z5" in s or "z 5" in s
        or "t1" in s or "t 1" in s or "t6" in s or "t 6" in s
        or "t8" in s or "t15" in s or "t1000" in s or "t600" in s
        or "t800" in s or "t1500" in s or "t4" in s
    ):
        return "base-pill-z5"
    if "z4" in s or "z 4" in s or "t3" in s or "t5" in s or "t10" in s or "t3000" in s or "t5000" in s or "t10000" in s:
        return "base-pill-z4"
    if "z3" in s or "z 3" in s or "thm" in s:
        return "base-pill-z3"
    if "z2" in s or "z 2" in s or "tm" in s:
        return "base-pill-z2"
    if re.search(r"\bz\s*0\b", s):
        return "base-pill-z0"
    return "base-pill-z1"


def _decorate_base_slot(slot):
    if not slot:
        return slot
    parts = _base_training_display_parts(getattr(slot, "training_text", ""))
    for part in parts:
        part["pill_class"] = _base_pill_class(part["text"])
    slot.display_parts = parts
    return slot


def _base_planning_rows(block):
    slots = {
        (slot.weekday, slot.slot_index): _decorate_base_slot(slot)
        for slot in block.slots.all()
    }
    day_labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    rows = []
    for weekday, label in enumerate(day_labels):
        rows.append({
            "weekday": weekday,
            "label": label,
            "am": slots.get((weekday, 1)),
            "pm": slots.get((weekday, 2)),
        })
    return rows


def _base_planning_athlete_qs_for_user(request):
    user = request.user
    if user.is_staff or user.is_superuser:
        # Pass the request so staff users are scoped to the coach currently
        # selected in the dashboard's "view as coach" context. Passing only
        # the user would make superusers see every athlete in the system.
        return _filter_owned(Athlete.objects.order_by("name"), request)

    athlete = _athlete_for_user(user)
    if not athlete:
        return Athlete.objects.none()
    return Athlete.objects.filter(id=athlete.id)


def _base_planning_trainer_plans_for_request(request, athlete):
    """Return groups an editor may assign in an athlete's base planning."""
    linked_athlete = _athlete_for_user(request.user)
    if athlete and linked_athlete and linked_athlete.id == athlete.id:
        return (
            TrainingPlan.objects
            .filter(owner_id=athlete.owner_id, plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
            .select_related("owner")
        )
    return _live_shared_trainer_plans_for_request(request)


@login_required
@require_http_methods(["GET", "POST"])
@xframe_options_sameorigin
def athlete_base_planning_view(request):
    embedded = (request.GET.get("embedded") == "1") or (request.POST.get("embedded") == "1")
    requested_read_only = (request.GET.get("readonly") == "1") or (request.POST.get("readonly") == "1")
    redirect_suffix = "&embedded=1" if embedded else ""
    planning_kind = (request.POST.get("kind") or request.GET.get("kind") or AthleteBasePlanningBlock.KIND_BASE).strip()
    if planning_kind not in {AthleteBasePlanningBlock.KIND_BASE, AthleteBasePlanningBlock.KIND_IDEAL}:
        planning_kind = AthleteBasePlanningBlock.KIND_BASE
    redirect_suffix += f"&kind={planning_kind}"
    is_ideal_week = planning_kind == AthleteBasePlanningBlock.KIND_IDEAL
    athletes = list(_base_planning_athlete_qs_for_user(request))
    selected_athlete = None
    selected_id = (request.POST.get("athlete_id") or request.GET.get("athlete") or "").strip()
    if selected_id.isdigit():
        selected_athlete = _base_planning_athlete_qs_for_user(request).filter(id=int(selected_id)).first()
    if not selected_athlete and athletes:
        selected_athlete = athletes[0]

    athlete_can_change_base_planning = bool(
        selected_athlete
        and planning_kind == AthleteBasePlanningBlock.KIND_BASE
        and not (request.user.is_staff or request.user.is_superuser)
        and _athlete_for_user(request.user) is not None
        and _athlete_for_user(request.user).id == selected_athlete.id
        and getattr(selected_athlete, "can_change_base_planning", False)
    )
    read_only = bool(
        requested_read_only
        or (
            not (request.user.is_staff or request.user.is_superuser)
            and planning_kind == AthleteBasePlanningBlock.KIND_BASE
            and not athlete_can_change_base_planning
        )
    )

    errors = []
    saved = False

    if request.method == "POST" and read_only:
        return HttpResponse("Forbidden", status=403)

    if request.method == "POST" and selected_athlete:
        raw_action = (request.POST.get("action") or "").strip()
        action = raw_action
        copy_block_id = ""
        delete_block_id = ""
        if raw_action.startswith("copy_block:"):
            action = "copy_block"
            copy_block_id = raw_action.split(":", 1)[1].strip()
        elif raw_action.startswith("delete_block:"):
            action = "delete_block"
            delete_block_id = raw_action.split(":", 1)[1].strip()

        def save_posted_block_fields(validate_coverage=True, allow_delete=False):
            posted_block_ids = [
                int(value)
                for value in request.POST.getlist("block_id")
                if str(value).isdigit()
            ]
            block_id_map = _map_base_block_ids_to_edit_revision(
                selected_athlete,
                planning_kind,
                posted_block_ids,
            )
            block_id_pairs = [
                (block_id, block_id_map.get(block_id, block_id))
                for block_id in posted_block_ids
            ]
            block_ids = [target_id for _, target_id in block_id_pairs]
            blocks = {
                block.id: block
                for block in AthleteBasePlanningBlock.objects.filter(
                    athlete=selected_athlete,
                    planning_kind=planning_kind,
                    id__in=block_ids,
                )
            }
            delete_ids = set()
            if allow_delete:
                delete_ids = {
                    block_id_map.get(int(value), int(value))
                    for value in request.POST.getlist("delete_block")
                    if str(value).isdigit()
                }

            source_blocks = {
                block.id: block
                for block in AthleteBasePlanningBlock.objects.filter(
                    athlete=selected_athlete,
                    planning_kind=planning_kind,
                    id__in=posted_block_ids,
                ).prefetch_related("slots")
            }
            source_slot_ids = {}
            for source_id, source_block in source_blocks.items():
                target_id = block_id_map.get(source_id, source_id)
                target_block = blocks.get(target_id)
                if not target_block:
                    continue
                target_slots = {
                    (slot.weekday, slot.slot_index): slot.id
                    for slot in target_block.slots.all()
                }
                for source_slot in source_block.slots.all():
                    target_slot_id = target_slots.get((source_slot.weekday, source_slot.slot_index))
                    if target_slot_id:
                        source_slot_ids[target_slot_id] = source_slot.id

            values = []
            save_errors = []
            for index, (posted_block_id, block_id) in enumerate(block_id_pairs, start=1):
                if block_id in delete_ids:
                    continue
                block = blocks.get(block_id)
                if not block:
                    continue
                prefix = f"block_{posted_block_id}"
                try:
                    start_month, start_day = _parse_month_day(request.POST.get(f"{prefix}_start"))
                    end_month, end_day = _parse_month_day(request.POST.get(f"{prefix}_end"))
                except (TypeError, ValueError):
                    save_errors.append("Use date format DD-MM, for example 01-03.")
                    continue
                values.append({
                    "id": block_id,
                    "label": (request.POST.get(f"{prefix}_label") or "").strip(),
                    "start_month": start_month,
                    "start_day": start_day,
                    "end_month": end_month,
                    "end_day": end_day,
                    "sort_order": index,
                })

            if not values:
                save_errors.append("Er moet minimaal een datumblok zijn.")
            if validate_coverage:
                save_errors.extend(_validate_base_planning_coverage(values))
            if save_errors:
                return False, save_errors

            trainer_plans = {
                plan.id: plan
                for plan in _base_planning_trainer_plans_for_request(request, selected_athlete)
            }
            with transaction.atomic():
                if allow_delete and delete_ids:
                    AthleteBasePlanningBlock.objects.filter(
                        athlete=selected_athlete,
                        planning_kind=planning_kind,
                        id__in=delete_ids,
                    ).delete()
                for value in values:
                    block = blocks[value["id"]]
                    block.label = value["label"]
                    block.start_month = value["start_month"]
                    block.start_day = value["start_day"]
                    block.end_month = value["end_month"]
                    block.end_day = value["end_day"]
                    block.sort_order = value["sort_order"]
                    block.save()
                    _ensure_base_block_slots(block)

                    for slot in block.slots.all():
                        prefix = f"slot_{source_slot_ids.get(slot.id, slot.id)}"
                        mode = (request.POST.get(f"{prefix}_mode") or AthleteBasePlanningSlot.MODE_REST).strip()
                        if mode not in {
                            AthleteBasePlanningSlot.MODE_REST,
                            AthleteBasePlanningSlot.MODE_TRAINING,
                            AthleteBasePlanningSlot.MODE_TRAINER,
                        }:
                            mode = AthleteBasePlanningSlot.MODE_REST

                        slot.mode = mode
                        new_text = (request.POST.get(f"{prefix}_training_text") or "").strip() if mode == AthleteBasePlanningSlot.MODE_TRAINING else ""
                        if slot.training_text != new_text:
                            slot.running_zero_zone = True
                        slot.training_text = new_text

                        trainer_plan_id = (request.POST.get(f"{prefix}_trainer_plan") or "").strip()
                        if mode == AthleteBasePlanningSlot.MODE_TRAINER and trainer_plan_id.isdigit():
                            selected_trainer_plan = trainer_plans.get(int(trainer_plan_id))
                            # Keep an existing shared reference intact while
                            # one of the two opt-ins is temporarily off.
                            if selected_trainer_plan:
                                slot.trainer_plan = selected_trainer_plan
                        elif mode != AthleteBasePlanningSlot.MODE_TRAINER:
                            slot.trainer_plan = None
                        slot.save()
            return True, []

        if action == "add_block":
            if request.POST.getlist("block_id"):
                saved_current, save_errors = save_posted_block_fields(validate_coverage=False, allow_delete=False)
                if not saved_current:
                    errors.extend(save_errors)

            existing_blocks = _base_planning_edit_blocks(selected_athlete, planning_kind)
            if errors:
                pass
            elif existing_blocks:
                previous_block = existing_blocks[-1]
                next_start = _next_month_day_after(previous_block.end_month, previous_block.end_day)
                if not next_start:
                    errors.append("Cannot add a block: the last block already ends on 31-12.")
                else:
                    sort_order = previous_block.sort_order + 1
                    start_month, start_day = next_start
                    block = AthleteBasePlanningBlock.objects.create(
                        athlete=selected_athlete,
                        planning_kind=planning_kind,
                        label=f"Block {sort_order}",
                        start_month=start_month,
                        start_day=start_day,
                        end_month=12,
                        end_day=31,
                        effective_from=date.today() + timedelta(days=1),
                        sort_order=sort_order,
                    )
                    _ensure_base_block_slots(block)
            else:
                block = AthleteBasePlanningBlock.objects.create(
                    athlete=selected_athlete,
                    planning_kind=planning_kind,
                    label="Block 1",
                    start_month=1,
                    start_day=1,
                    end_month=12,
                    end_day=31,
                    sort_order=1,
                )
                _ensure_base_block_slots(block)
            if not errors:
                return redirect(f"{reverse('athlete_base_planning')}?athlete={selected_athlete.id}{redirect_suffix}")

        if action == "copy_from":
            source_id = (request.POST.get("copy_from_athlete_id") or "").strip()
            source_athlete = None
            if source_id.isdigit():
                source_athlete = _base_planning_athlete_qs_for_user(request).filter(id=int(source_id)).first()

            if not source_athlete:
                errors.append("Choose a valid athlete to copy from.")
            elif source_athlete.id == selected_athlete.id:
                errors.append("Choose a different athlete to copy from.")
            else:
                source_blocks = _base_planning_edit_blocks(source_athlete, planning_kind)
                _ensure_future_base_planning_revision(selected_athlete, planning_kind)
                target_blocks = _base_planning_edit_blocks(selected_athlete, planning_kind)
                with transaction.atomic():
                    AthleteBasePlanningBlock.objects.filter(id__in=[block.id for block in target_blocks]).delete()
                    for source_block in source_blocks:
                        target_block = AthleteBasePlanningBlock.objects.create(
                            athlete=selected_athlete,
                            planning_kind=planning_kind,
                            label=source_block.label,
                            start_month=source_block.start_month,
                            start_day=source_block.start_day,
                            end_month=source_block.end_month,
                            end_day=source_block.end_day,
                            effective_from=date.today() + timedelta(days=1),
                            sort_order=source_block.sort_order,
                        )
                        _copy_base_block_slots(source_block, target_block)
                return redirect(f"{reverse('athlete_base_planning')}?athlete={selected_athlete.id}{redirect_suffix}")

        if action == "copy_block":
            source_block = None
            if copy_block_id.isdigit():
                source_block = (
                    AthleteBasePlanningBlock.objects
                    .filter(
                        id=int(copy_block_id),
                        athlete=selected_athlete,
                        planning_kind=planning_kind,
                    )
                    .prefetch_related("slots")
                    .first()
                )

            if not source_block:
                errors.append("Choose a valid block to copy.")
            else:
                sort_order = selected_athlete.base_planning_blocks.filter(planning_kind=planning_kind).count() + 1
                with transaction.atomic():
                    target_block = AthleteBasePlanningBlock.objects.create(
                        athlete=selected_athlete,
                        planning_kind=planning_kind,
                        label=f"Block {sort_order}",
                        start_month=source_block.start_month,
                        start_day=source_block.start_day,
                        end_month=source_block.end_month,
                        end_day=source_block.end_day,
                        effective_from=date.today() + timedelta(days=1),
                        sort_order=sort_order,
                    )
                    _copy_base_block_slots(source_block, target_block)
                return redirect(f"{reverse('athlete_base_planning')}?athlete={selected_athlete.id}{redirect_suffix}")

        if action == "delete_block":
            if delete_block_id.isdigit():
                block_id_map = _map_base_block_ids_to_edit_revision(
                    selected_athlete, planning_kind, [int(delete_block_id)]
                )
                AthleteBasePlanningBlock.objects.filter(
                    id=block_id_map.get(int(delete_block_id), int(delete_block_id)),
                    athlete=selected_athlete,
                    planning_kind=planning_kind,
                ).delete()
                return redirect(f"{reverse('athlete_base_planning')}?athlete={selected_athlete.id}{redirect_suffix}")
            errors.append("Choose a valid block to delete.")

        if action == "autosave_slot":
            slot_id = (request.POST.get("slot_id") or "").strip()
            if not slot_id.isdigit():
                return JsonResponse({"ok": False, "errors": ["Invalid slot."]}, status=400)

            slot = (
                AthleteBasePlanningSlot.objects
                .select_related("block")
                .filter(id=int(slot_id), block__athlete=selected_athlete, block__planning_kind=planning_kind)
                .first()
            )
            if not slot:
                return JsonResponse({"ok": False, "errors": ["Slot not found."]}, status=404)

            # Slot edits are also future-only. If the browser still carries an
            # ID from the historical revision, redirect the edit to tomorrow's
            # fork before saving it.
            slot_id_map = {}
            if slot.block.effective_from < date.today() + timedelta(days=1):
                source_blocks = _base_planning_edit_blocks(selected_athlete, planning_kind)
                editable_blocks = _ensure_future_base_planning_revision(
                    selected_athlete, planning_kind
                )
                slot_id_map = _base_slot_id_map(source_blocks, editable_blocks)
                target_block = next(
                    (
                        block for block in editable_blocks
                        if block.sort_order == slot.block.sort_order
                    ),
                    None,
                )
                if target_block:
                    slot = target_block.slots.filter(
                        weekday=slot.weekday,
                        slot_index=slot.slot_index,
                    ).first()

            mode = (request.POST.get("mode") or AthleteBasePlanningSlot.MODE_REST).strip()
            if mode not in {
                AthleteBasePlanningSlot.MODE_REST,
                AthleteBasePlanningSlot.MODE_TRAINING,
                AthleteBasePlanningSlot.MODE_TRAINER,
            }:
                mode = AthleteBasePlanningSlot.MODE_REST

            trainer_plan = None
            trainer_plan_id = (request.POST.get("trainer_plan") or "").strip()
            if mode == AthleteBasePlanningSlot.MODE_TRAINER and trainer_plan_id.isdigit():
                trainer_plan = _base_planning_trainer_plans_for_request(request, selected_athlete).filter(id=int(trainer_plan_id)).first()

            slot.mode = mode
            new_text = (request.POST.get("training_text") or "").strip() if mode == AthleteBasePlanningSlot.MODE_TRAINING else ""
            if slot.training_text != new_text:
                slot.running_zero_zone = True
            slot.training_text = new_text
            slot.trainer_plan = trainer_plan
            slot.save(update_fields=["mode", "training_text", "trainer_plan", "running_zero_zone"])
            if request.headers.get("X-Requested-With") != "XMLHttpRequest":
                return redirect(f"{reverse('athlete_base_planning')}?athlete={selected_athlete.id}{redirect_suffix}")
            return JsonResponse({"ok": True, "slot_id": slot.id, "slot_map": slot_id_map})

        if action == "save":
            is_autosave = request.POST.get("autosave") == "1"
            saved_current, save_errors = save_posted_block_fields(
                validate_coverage=not is_autosave,
                allow_delete=False,
            )
            if saved_current:
                saved = True
                if is_autosave:
                    return JsonResponse({"ok": True})
            else:
                errors.extend(save_errors)
            if is_autosave:
                return JsonResponse({"ok": False, "errors": errors}, status=400)

    available_trainer_plan_ids = (
        set(_base_planning_trainer_plans_for_request(request, selected_athlete).values_list("id", flat=True))
        if selected_athlete
        else set()
    )
    blocks = []
    def base_planning_display_name(value):
        return re.sub(r"^\s*CORE2?\b", "Strength", value or "", flags=re.IGNORECASE)

    if selected_athlete:
        block_qs = _base_planning_edit_blocks(selected_athlete, planning_kind)
        for block in block_qs:
            _ensure_base_block_slots(block)
        blocks = []
        for block in block_qs:
            rows = _base_planning_rows(block)
            training_count = sum(
                1
                for row in rows
                for slot in (row.get("am"), row.get("pm"))
                if slot and slot.mode != AthleteBasePlanningSlot.MODE_REST
            )
            blocks.append({"block": block, "rows": rows, "training_count": training_count})
        # An athlete may still have an already-assigned shared group from a
        # different coach. Keep displaying that assignment, but do not add it
        # to the selectable options; new choices remain limited to the own
        # trainer's groups.
        if not _is_coach_user(request.user):
            existing_assigned_plan_ids = {
                slot.trainer_plan_id
                for block in block_qs
                for slot in block.slots.all()
                if slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and slot.trainer_plan_id
            }
            available_trainer_plan_ids.update(existing_assigned_plan_ids)
        for item in blocks:
            for row in item["rows"]:
                for slot in (row.get("am"), row.get("pm")):
                    if (
                        slot
                        and slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
                        and slot.trainer_plan_id
                        and available_trainer_plan_ids is not None
                        and slot.trainer_plan_id not in available_trainer_plan_ids
                    ):
                        slot.shared_plan_unavailable = True

        for item in blocks:
            for row in item["rows"]:
                for slot in (row.get("am"), row.get("pm")):
                    if slot and slot.trainer_plan:
                        slot.trainer_plan_display_name = base_planning_display_name(slot.trainer_plan.name)

    trainer_plans = list(
        _base_planning_trainer_plans_for_request(request, selected_athlete).order_by(Lower("name"))
    )
    for plan in trainer_plans:
        plan.display_name = base_planning_display_name(plan.name)

    return render(
        request,
        "core/athlete_base_planning.html",
        {
            "athletes": athletes,
            "selected_athlete": selected_athlete,
            "blocks": blocks,
            "trainer_plans": trainer_plans,
            "available_trainer_plan_ids": available_trainer_plan_ids,
            "errors": errors,
            "saved": saved,
            "mode_choices": AthleteBasePlanningSlot.MODE_CHOICES,
            "embedded": embedded,
            "planning_kind": planning_kind,
            "is_ideal_week": is_ideal_week,
            "read_only": read_only,
            "athlete_can_change_base_planning": athlete_can_change_base_planning,
        },
    )


def _cycling_ftp(post, form, errors):
    if "cycling_ftp" in post:
        form["cycling_ftp"] = post["cycling_ftp"].strip()
    if not form["cycling_ftp"]:
        return None
    try:
        value = int(form["cycling_ftp"])
        if 1 <= value <= 2000:
            return value
    except ValueError:
        pass
    errors.append("Cycling FTP must be a whole number between 1 and 2000 W.")
    return None


def _clean_non_negative_int(value):
    try:
        return max(0, int((value or "").strip() or 0))
    except (TypeError, ValueError):
        return 0


@login_required
@require_http_methods(["GET", "POST"])
def coach_wucd_settings_view(request):
    athletes = list(_filter_owned(Athlete.objects.order_by("name"), request))

    if request.method == "POST":
        for athlete in athletes:
            prefix = f"athlete_{athlete.id}"
            athlete.auto_wucd_enabled = request.POST.get(f"{prefix}_enabled") == "on"
            athlete.auto_wu_m = _clean_non_negative_int(request.POST.get(f"{prefix}_wu_m"))
            athlete.auto_cd_m = _clean_non_negative_int(request.POST.get(f"{prefix}_cd_m"))
            athlete.save(update_fields=["auto_wucd_enabled", "auto_wu_m", "auto_cd_m"])

        return redirect("coach_wucd_settings")

    return render(request, "core/coach_wucd_settings.html", {
        "athletes": athletes,
    })


@login_required
@require_GET
def races_overview_view(request):
    return redirect("race_calendar")


def _normalize_saved_training_order(user):
    templates = list(
        SavedTrainingTemplate.objects
        .filter(owner=user)
        .order_by("sort_order", "name", "id")
    )

    changed = []
    for index, template in enumerate(templates, start=1):
        if template.sort_order != index:
            template.sort_order = index
            changed.append(template)

    if changed:
        SavedTrainingTemplate.objects.bulk_update(changed, ["sort_order"])

    return templates


@login_required
@require_GET
def coach_saved_trainings_view(request):
    templates = _normalize_saved_training_order(_active_coach_user(request))
    return render(request, "core/coach_saved_trainings.html", {"templates": templates})


@login_required
@require_http_methods(["POST"])
def coach_saved_training_delete_view(request, template_id: int):
    active_coach = _active_coach_user(request)
    template = get_object_or_404(
        SavedTrainingTemplate.objects.filter(owner=active_coach),
        id=template_id,
    )
    template.delete()
    _normalize_saved_training_order(active_coach)
    return redirect("coach_saved_trainings")


@login_required
@require_http_methods(["POST"])
def coach_saved_training_move_view(request, template_id: int, direction: str):
    active_coach = _active_coach_user(request)
    templates = _normalize_saved_training_order(active_coach)
    current_index = next((i for i, template in enumerate(templates) if template.id == template_id), None)

    if current_index is None:
        return redirect("coach_saved_trainings")

    if direction == "up":
        target_index = current_index - 1
    elif direction == "down":
        target_index = current_index + 1
    else:
        return redirect("coach_saved_trainings")

    if target_index < 0 or target_index >= len(templates):
        return redirect("coach_saved_trainings")

    current = templates[current_index]
    target = templates[target_index]
    current.sort_order, target.sort_order = target.sort_order, current.sort_order
    SavedTrainingTemplate.objects.bulk_update([current, target], ["sort_order"])

    return redirect("coach_saved_trainings")


def _standard_strength_programs_for_user(user):
    return list(
        StandardStrengthProgram.objects
        .filter(owner=user, archived_at__isnull=True)
        .prefetch_related("exercises")
        .order_by("sort_order", "name", "id")
    )


def _standard_strength_is_used(program):
    return bool(program.has_been_used or program.segments.exists())


def _standard_strength_form_rows(program=None, request_post=None):
    rows = []
    if request_post is not None:
        exercises = request_post.getlist("exercise")
        sets_values = request_post.getlist("sets")
        reps_values = request_post.getlist("reps")
        total = max(len(exercises), len(sets_values), len(reps_values), 0)
        for index in range(total):
            rows.append({
                "exercise": (exercises[index] if index < len(exercises) else "").strip(),
                "sets": (sets_values[index] if index < len(sets_values) else "").strip(),
                "reps": (reps_values[index] if index < len(reps_values) else "").strip(),
            })
    elif program:
        rows = [
            {"exercise": row.exercise, "sets": row.sets, "reps": row.reps}
            for row in program.exercises.all()
        ]

    while len(rows) < 6:
        rows.append({"exercise": "", "sets": "", "reps": ""})
    return rows


def _standard_strength_visible_via_base_planning(program, athlete):
    from core.views.calendar import _base_planning_slot_for_day

    blocks = list(
        AthleteBasePlanningBlock.objects
        .filter(athlete=athlete, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
        .prefetch_related(Prefetch("slots", to_attr="_prefetched_base_slots"))
        .order_by("sort_order", "start_month", "start_day", "id")
    )
    if not blocks:
        return False

    trainer_segments = (
        program.segments
        .filter(slot__athlete__isnull=True, slot__plan__plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        .select_related("slot")
    )
    for segment in trainer_segments:
        trainer_slot = segment.slot
        selected_base_slot = _base_planning_slot_for_day(
            {athlete.id: blocks}, athlete.id, trainer_slot.date, trainer_slot.slot_index,
        )
        if (
            selected_base_slot
            and selected_base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
            and selected_base_slot.trainer_plan_id == trainer_slot.plan_id
        ):
            return True
    return False


@login_required
@require_GET
def standard_strength_list_view(request):
    active_coach = _active_coach_user(request)
    programs = _standard_strength_programs_for_user(active_coach)
    for program in programs:
        program.is_used = _standard_strength_is_used(program)
    archived_programs = list(
        StandardStrengthProgram.objects
        .filter(owner=active_coach, archived_at__isnull=False)
        .prefetch_related("exercises")
        .order_by("sort_order", "name", "id")
    )
    return render(request, "core/standard_strength_list.html", {
        "programs": programs,
        "archived_programs": archived_programs,
    })


@login_required
@require_http_methods(["GET", "POST"])
def standard_strength_form_view(request, program_id=None):
    active_coach = _active_coach_user(request)
    program = None
    if program_id is not None:
        program = get_object_or_404(
            StandardStrengthProgram.objects.filter(owner=active_coach).prefetch_related("exercises"),
            id=program_id,
        )

    errors = []
    name = program.name if program else ""

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        rows = _standard_strength_form_rows(program=program, request_post=request.POST)
        filled_rows = [row for row in rows if row["exercise"] or row["sets"] or row["reps"]]

        if not name:
            errors.append("Name is required.")
        if not any(row["exercise"] for row in filled_rows):
            errors.append("Add at least one exercise.")
        name_limit = StandardStrengthProgram._meta.get_field("name").max_length
        if len(name) > name_limit:
            errors.append(f"Name must be at most {name_limit} characters.")
        for index, row in enumerate(rows, start=1):
            if not row["exercise"]:
                continue
            for field in ("sets", "reps"):
                limit = StandardStrengthExercise._meta.get_field(field).max_length
                if len(row[field]) > limit:
                    errors.append(f"Row {index}: {field.capitalize()} must be at most {limit} characters.")

        if not errors:
            with transaction.atomic():
                if not program:
                    max_order = (
                        StandardStrengthProgram.objects
                        .filter(owner=active_coach)
                        .order_by("-sort_order")
                        .values_list("sort_order", flat=True)
                        .first()
                        or 0
                    )
                    program = StandardStrengthProgram.objects.create(
                        owner=active_coach,
                        name=name,
                        sort_order=max_order + 1,
                    )
                else:
                    program.name = name
                    program.save(update_fields=["name", "updated_at"])

                program.exercises.all().delete()
                exercise_objects = []
                order = 1
                for row in filled_rows:
                    if not row["exercise"]:
                        continue
                    exercise_objects.append(StandardStrengthExercise(
                        program=program,
                        order=order,
                        exercise=row["exercise"],
                        sets=row["sets"],
                        reps=row["reps"],
                    ))
                    order += 1
                StandardStrengthExercise.objects.bulk_create(exercise_objects)
            return redirect("standard_strength_list")
    else:
        rows = _standard_strength_form_rows(program=program)

    return render(request, "core/standard_strength_form.html", {
        "program": program,
        "name": name,
        "rows": rows,
        "errors": errors,
    })


@login_required
@require_http_methods(["GET", "POST"])
def standard_strength_delete_view(request, program_id: int):
    program = get_object_or_404(StandardStrengthProgram.objects.filter(owner=_active_coach_user(request)), id=program_id)
    if _standard_strength_is_used(program):
        return render(request, "core/standard_strength_delete_confirm.html", {
            "program": program,
            "delete_blocked": True,
        }, status=409 if request.method == "POST" else 200)
    if request.method == "GET":
        return render(request, "core/standard_strength_delete_confirm.html", {
            "program": program,
            "delete_blocked": False,
        })
    program.delete()
    return redirect("standard_strength_list")


@login_required
@require_http_methods(["POST"])
def standard_strength_archive_view(request, program_id: int):
    program = get_object_or_404(
        StandardStrengthProgram.objects.filter(owner=_active_coach_user(request)),
        id=program_id,
    )
    action = (request.POST.get("action") or "archive").strip().lower()
    program.archived_at = None if action == "restore" else timezone.now()
    program.save(update_fields=["archived_at", "updated_at"])
    return redirect("standard_strength_list")


@login_required
@require_GET
def standard_strength_detail_view(request, program_id: int):
    program = get_object_or_404(
        StandardStrengthProgram.objects.prefetch_related("exercises"),
        id=program_id,
    )
    if (request.user.is_staff or request.user.is_superuser) and program.owner_id != _active_coach_user(request).id:
        return HttpResponse("Not allowed", status=403)
    if program.owner_id and program.owner_id != request.user.id and not request.user.is_staff:
        athlete = _athlete_for_user(request.user)
        allowed = bool(
            athlete
            and (
                program.segments.filter(
                    Q(slot__athlete=athlete)
                    | (Q(slot__athlete__isnull=True) & (
                        Q(slot__athletes=athlete)
                        | Q(slot__groups__athletes=athlete)
                        | Q(slot__plan__athletes=athlete)
                        | Q(slot__plan__groups__athletes=athlete)
                    ))
                ).exists()
                or _standard_strength_visible_via_base_planning(program, athlete)
            )
        )
        if not allowed:
            return HttpResponse("Not allowed", status=403)
    next_url = (request.GET.get("next") or "").strip()
    if not next_url.startswith("/"):
        next_url = reverse("planning_overview")
    return render(request, "core/standard_strength_detail.html", {
        "program": program,
        "next_url": next_url,
    })


def _race_calendar_return_year(request, fallback):
    try:
        year = int(request.POST.get("year") or request.GET.get("year") or fallback)
    except (TypeError, ValueError):
        return fallback
    return year if 2000 <= year <= 2100 else fallback


def _race_calendar_redirect_for_year(year, view_mode="calendar", period_mode="full", race_scope="all", show_all_races=True, race_group=None, race_athlete=None, race_type_filter="all"):
    view_mode = view_mode if view_mode in ("calendar", "year_list") else "list"
    allowed_periods = {"season", "full", "outdoor", "indoor", "current_next"}
    period_mode = period_mode if period_mode in allowed_periods else "full"
    if race_group is None or race_athlete is None:
        race_group = race_scope if str(race_scope).startswith("plan:") else "all"
        race_athlete = race_scope if str(race_scope).startswith("athlete:") else "all"
    query = urlencode({
        "year": year,
        "view": view_mode,
        "race_type_filter": race_type_filter if race_type_filter in dict(RaceEvent.RACE_TYPE_CHOICES) else "all",
        "period": period_mode,
        "race_group": race_group or "all",
        "race_athlete": race_athlete or "all",
        "show_all": "1" if show_all_races else "0",
    })
    return redirect(f"/race-calendar/?{query}")


def _race_distance_raw_value(distance):
    if distance.distance == "custom" and distance.custom_distance_m:
        return str(distance.custom_distance_m)
    return str(distance.distance or "")


def _race_distance_numeric_value(distance):
    raw = _race_distance_raw_value(distance)
    digits = ""
    for char in raw:
        if char.isdigit():
            digits += char
        elif digits:
            break

    try:
        return int(digits)
    except (TypeError, ValueError):
        return 0


def _race_distance_is_steeple(distance):
    return _race_distance_raw_value(distance).upper().endswith("S")


def _race_distance_sort_value(distance):
    meters = _race_distance_numeric_value(distance)
    if not meters:
        return 999999
    if _race_distance_is_steeple(distance):
        return 100000 + meters
    return meters


def _race_distance_m(distance):
    try:
        return _race_distance_numeric_value(distance)
    except (TypeError, ValueError):
        return 0


def _sorted_race_distances(race):
    return sorted(
        list(race.distances.all()),
        key=lambda distance: (_race_distance_sort_value(distance), distance.id),
    )


def _race_training_marker(distance_m):
    try:
        d = int(distance_m or 0)
    except (TypeError, ValueError):
        d = 0

    if d <= 200:
        return "Z6"
    if d <= 599:
        return "T4"
    if d <= 700:
        return "T6"
    if d <= 900:
        return "T8"
    if d <= 1200:
        return "T1"
    if d <= 2000:
        return "T15"
    if d <= 3500:
        return "T3"
    if d <= 6000:
        return "T5"
    if d <= 12000:
        return "T10"
    if d <= 25000:
        return "THM"
    return "TM"


def _race_training_zone_fallback(distance_m):
    try:
        d = int(distance_m or 0)
    except (TypeError, ValueError):
        d = 0

    if d <= 200:
        return "6"
    if d <= 599:
        return "5"
    if d <= 1000:
        return "5"
    if d <= 2000:
        return "5"
    if d <= 3500:
        return "4"
    if d <= 6000:
        return "4"
    if d <= 12000:
        return "4"
    if d <= 25000:
        return "3"
    return "2"


def _race_selected_count(entry):
    if not entry:
        return 0

    coach_selected = bool(entry.coach_selected)
    athlete_selected = bool(getattr(entry, "athlete_selected", False))
    target_selected = bool(entry.target_selected)

    if target_selected:
        return 3
    if coach_selected or athlete_selected or target_selected:
        return 1
    return 0


def _race_segment_special(entry):
    if not entry:
        return ""
    confirmed = bool(entry.coach_selected and entry.athlete_selected)
    if entry.target_selected:
        return "IMPORTANT_RACE" if confirmed else "RACE_TARGET_PENDING"
    if entry.coach_selected or entry.athlete_selected:
        return "RACE" if confirmed else "RACE_PENDING"
    return ""


def _race_line_text(race, distance, selected_count):
    distance_m = _race_distance_m(distance)
    marker = _race_training_marker(distance_m)
    race_label = "Race!" if selected_count >= 3 else "Race"
    steeple = " S" if _race_distance_is_steeple(distance) else ""
    return f'"{race.name}" {distance_m}m{steeple} {marker} {race_label}'


def _plans_for_race_override(athlete, race):
    race_date = race.date

    plans = []
    for plan in TrainingPlan.objects.all().order_by("start_date", "id"):
        if plan.start_date and race_date < plan.start_date:
            continue
        if plan.end_date and race_date > plan.end_date:
            continue
        try:
            if athlete.id in plan.targeted_athlete_ids():
                plans.append(plan)
        except Exception:
            continue

    flex_plan = _race_flex_planner_plan(getattr(race, "owner", None), race_date)
    if flex_plan and flex_plan not in plans:
        plans.append(flex_plan)

    return plans


def _race_flex_planner_plan(user, race_date):
    if not user:
        return None

    user_id = getattr(user, "id", None) or getattr(user, "pk", None) or "unknown"
    name = f"Flex Planner {user_id}"
    plan = TrainingPlan.objects.filter(owner=user, name__startswith="Flex Planner").order_by("id").first()
    if not plan:
        plan = TrainingPlan.objects.create(
            owner=user,
            name=name,
            is_private=True,
            week_phases_enabled=True,
            start_date=race_date,
            end_date=race_date,
        )
    else:
        changed = []
        if not plan.start_date or plan.start_date > race_date:
            plan.start_date = race_date
            changed.append("start_date")
        if not plan.end_date or plan.end_date < race_date:
            plan.end_date = race_date
            changed.append("end_date")
        if changed:
            plan.save(update_fields=changed)
    return plan


def _invalidate_race_training_stats_cache():
    try:
        cache.incr(STATS_VERSION_KEY)
    except Exception:
        cache.set(STATS_VERSION_KEY, 1, None)


def _is_generated_race_or_wucd_segment(seg):
    if seg.type in ("WU", "CD"):
        return True
    return (seg.special or "") in ("RACE", "IMPORTANT_RACE", "RACE_PENDING", "RACE_TARGET_PENDING")


def _sync_race_training_override(athlete, race):
    plans = _plans_for_race_override(athlete, race)
    if not plans:
        return

    entries = list(
        RaceEntry.objects
        .filter(
            athlete=athlete,
            race_distance__race__date=race.date,
        )
        .select_related("race_distance", "race_distance__race")
        .order_by("race_distance__race__name", "race_distance__id")
    )

    selected_entries = [entry for entry in entries if _race_selected_count(entry) > 0]

    changed = False

    for plan in plans:
        existing_slot = TrainingSlot.objects.filter(
            plan=plan,
            athlete=athlete,
            date=race.date,
            slot_index=2,
        ).prefetch_related("segments").first()

        if not selected_entries:
            if existing_slot:
                existing_segments = list(existing_slot.segments.all())
                if existing_segments and all(_is_generated_race_or_wucd_segment(seg) for seg in existing_segments):
                    existing_slot.delete()
                    changed = True
            continue

        slot, _ = TrainingSlot.objects.update_or_create(
            plan=plan,
            athlete=athlete,
            date=race.date,
            slot_index=2,
            defaults={},
        )
        slot.segments.all().delete()

        auto_wu_text, auto_cd_text = auto_wucd_texts_for_target(athlete=athlete, plan=plan)
        if auto_wu_text:
            create_parsed_wucd_segment(slot, "WU", auto_wu_text, 0)

        for order, entry in enumerate(selected_entries, start=1):
            distance = entry.race_distance
            selected_count = _race_selected_count(entry)
            text = _race_line_text(distance.race, distance, selected_count)
            parsed = parse_segment_text(text, zone_required=False)

            segment = slot.segments.create(
                order=order,
                type="CORE",
                text=text,
                zone=str(parsed.zone or _race_training_zone_fallback(_race_distance_m(distance))),
                special=_race_segment_special(entry),
                t_type=(parsed.t_type or ""),
                reps=int(parsed.reps or 1),
                distance_m=parsed.rep_distance_m or parsed.distance_m or _race_distance_m(distance),
                duration_s=parsed.duration_s,
                norm_distance_m=parsed.distance_m or _race_distance_m(distance),
                parse_ok=bool(parsed.ok),
                parse_message=parsed.message or "",
            )
            segment.save()

        if auto_cd_text:
            create_parsed_wucd_segment(slot, "CD", auto_cd_text, len(selected_entries) + 1)
        changed = True

    if changed:
        _invalidate_race_training_stats_cache()


def _add_months(d, months):
    month_index = (d.month - 1) + int(months)
    year = d.year + (month_index // 12)
    month = (month_index % 12) + 1
    day = min(d.day, py_calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _race_calendar_period_bounds(year, period_mode, today):
    if period_mode == "season":
        start_date = date(year, 10, 1)
        end_date = date(year + 1, 9, 30)
        label = f"{year}/{str(year + 1)[-2:]}"
        previous_year = year - 1
        next_year = year + 1
    elif period_mode == "outdoor":
        start_date = date(year, 4, 1)
        end_date = date(year, 10, 31)
        label = f"Outdoor {year}"
        previous_year = year - 1
        next_year = year + 1
    elif period_mode == "indoor":
        start_date = date(year, 11, 1)
        end_date = date(year + 1, 3, 31)
        label = f"Indoor {year}/{str(year + 1)[-2:]}"
        previous_year = year - 1
        next_year = year + 1
    elif period_mode == "current_next":
        start_date = date(today.year, today.month, 1)
        next_month = _add_months(start_date, 1)
        after_next_month = _add_months(start_date, 2)
        end_date = after_next_month - timedelta(days=1)
        label = f"{start_date.strftime('%B %Y')} / {next_month.strftime('%B %Y')}"
        previous_year = year - 1
        next_year = year + 1
    else:
        start_date = date(year, 1, 1)
        end_date = date(year, 12, 31)
        label = f"Full year {year}"
        previous_year = year - 1
        next_year = year + 1

    return {
        "start_date": start_date,
        "end_date": end_date,
        "label": label,
        "previous_year": previous_year,
        "next_year": next_year,
    }


def _race_calendar_month_sequence(start_date, end_date):
    months = []
    current = date(start_date.year, start_date.month, 1)
    last = date(end_date.year, end_date.month, 1)

    while current <= last:
        months.append((current.year, current.month))
        current = _add_months(current, 1)

    return months


@login_required
@require_http_methods(["GET", "POST"])
def race_calendar_view(request):
    today = timezone.localdate()
    current_athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(current_athlete and not request.user.is_staff and not request.user.is_superuser)

    try:
        year = int(request.GET.get("year") or request.POST.get("year") or today.year)
    except ValueError:
        year = today.year

    if year < 2000 or year > 2100:
        year = today.year

    default_view_mode = "list" if is_athlete_user else "calendar"
    # year_list reuses the list inside Year Planner and survives form redirects.
    view_mode = (request.GET.get("view") or request.POST.get("view") or default_view_mode).strip().lower()
    if view_mode not in ("list", "calendar", "year_list"):
        view_mode = "list"

    period_mode = (request.GET.get("period") or request.POST.get("period") or "full").strip().lower()
    allowed_periods = {"season", "full", "outdoor", "indoor", "current_next"}
    if period_mode not in allowed_periods:
        period_mode = "full"

    legacy_scope = (request.GET.get("race_scope") or request.POST.get("race_scope") or "all").strip().lower()
    race_type_filter = (request.GET.get("race_type_filter") or request.POST.get("race_type_filter") or "all").strip().lower()
    if race_type_filter not in dict(RaceEvent.RACE_TYPE_CHOICES):
        race_type_filter = "all"
    race_group = (request.GET.get("race_group") or request.POST.get("race_group") or (legacy_scope if legacy_scope.startswith("plan:") else "all")).strip().lower()
    race_athlete = (request.GET.get("race_athlete") or request.POST.get("race_athlete") or (legacy_scope if legacy_scope.startswith("athlete:") else "all")).strip().lower()
    show_all_raw = request.GET.get("show_all") if request.method == "GET" else request.POST.get("show_all")
    filter_was_supplied = any(key in request.GET or key in request.POST for key in ("race_scope", "race_group", "race_athlete"))
    show_all_races = True if not filter_was_supplied else show_all_raw == "1"
    if request.method == "POST" and request.POST.get("action") == "save_hide_past_events":
        CoachSettings.objects.update_or_create(
            user=request.user, defaults={"race_calendar_hide_past": request.POST.get("hide_past_events") == "1"},
        )
        return _race_calendar_redirect_for_year(
            year, view_mode, period_mode, show_all_races=show_all_races,
            race_group=race_group, race_athlete=race_athlete, race_type_filter=race_type_filter,
        )
    hide_past_events = CoachSettings.objects.filter(user=request.user, race_calendar_hide_past=True).exists()

    period = _race_calendar_period_bounds(year, period_mode, today)
    start_date = period["start_date"]
    end_date = period["end_date"]
    first_visible_day = max(start_date, today) if hide_past_events else start_date

    errors = []

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        date_raw = (request.POST.get("date") or "").strip()

        if not name:
            errors.append("Name is required.")

        try:
            race_date = date.fromisoformat(date_raw)
        except Exception:
            race_date = None
            errors.append("Date is invalid.")

        race_end_date = None
        new_race_type = request.POST.get("race_type", "race_other")
        if new_race_type not in dict(RaceEvent.RACE_TYPE_CHOICES):
            errors.append("Invalid race type.")
        if request.POST.get("multiple_days") == "1":
            try:
                race_end_date = date.fromisoformat(request.POST.get("end_date") or "")
                if race_date and race_end_date < race_date:
                    errors.append("End date must be on or after the start date.")
                if race_end_date == race_date:
                    race_end_date = None
            except (TypeError, ValueError):
                errors.append("End date is required for a multi-day race.")

        if not errors and race_date:
            race_owner = current_athlete.owner if is_athlete_user else _active_coach_user(request)
            if race_owner is None:
                return HttpResponse("Not allowed", status=403)
            RaceEvent.objects.create(
                owner=race_owner,
                name=name,
                date=race_date,
                end_date=race_end_date,
                race_type=new_race_type,
            )
            return _race_calendar_redirect_for_year(year, view_mode, period_mode, show_all_races=show_all_races, race_group=race_group, race_athlete=race_athlete, race_type_filter=request.POST.get("race_type_filter", "all"))

    if is_athlete_user:
        race_owner_ids = {current_athlete.owner_id} if current_athlete.owner_id else set()
        race_owner_ids.update(
            Group.objects.filter(athletes=current_athlete).values_list("owner_id", flat=True)
        )
        race_owner_ids.update(
            TrainingPlan.objects.filter(
                Q(athletes=current_athlete) | Q(groups__athletes=current_athlete)
            ).values_list("owner_id", flat=True)
        )
        race_owner_ids.discard(None)
    else:
        race_owner_ids = {_active_coach_user(request).id}

    races = list(
        RaceEvent.objects
        .filter(owner_id__in=race_owner_ids, date__lte=end_date)
        .filter(Q(end_date__gte=first_visible_day) | Q(end_date__isnull=True, date__gte=first_visible_day))
        .prefetch_related("distances")
        .order_by("date", "name", "id")
    )
    if race_type_filter != "all":
        races = [race for race in races if race.race_type == race_type_filter]

    if is_athlete_user:
        race_athletes = [current_athlete]
        trainer_plans = []
    else:
        race_athletes = list(_filter_owned(Athlete.objects.order_by("name"), request))
        trainer_plans = list(
            _filter_owned(
                TrainingPlan.objects.filter(plan_kind=TrainingPlan.PLAN_KIND_TRAINER).prefetch_related("athletes", "groups__athletes"),
                request,
            ).order_by("name")
        )

    attending = set(RaceAttendance.objects.filter(race__in=races, athlete__in=race_athletes).values_list("race_id", "athlete_id"))
    all_distances = [distance for race in races for distance in _sorted_race_distances(race)]
    entry_map = {
        (entry.race_distance_id, entry.athlete_id): entry
        for entry in RaceEntry.objects.filter(
            race_distance__in=all_distances,
            athlete__in=race_athletes,
        )
    }
    plan_ids_by_athlete = {athlete.id: [] for athlete in race_athletes}
    for plan in trainer_plans:
        plan_athlete_ids = set(plan.targeted_athlete_ids())
        plan_athlete_ids.update(
            Athlete.objects.filter(
                base_planning_blocks__slots__trainer_plan=plan
            ).values_list("id", flat=True)
        )
        for athlete_id in plan_athlete_ids:
            if athlete_id in plan_ids_by_athlete:
                plan_ids_by_athlete[athlete_id].append(str(plan.id))

    all_race_athlete_ids = {athlete.id for athlete in race_athletes}
    group_athlete_ids = set(all_race_athlete_ids)
    if not is_athlete_user and race_group.startswith("plan:"):
        plan_id_raw = race_group.split(":", 1)[1]
        selected_plan = next((plan for plan in trainer_plans if str(plan.id) == plan_id_raw), None)
        if selected_plan:
            group_athlete_ids = {
                athlete_id for athlete_id, plan_ids in plan_ids_by_athlete.items()
                if str(selected_plan.id) in plan_ids
            }
        else:
            race_group = "all"
    elif race_group != "all":
        race_group = "all"

    scoped_athlete_ids = set(group_athlete_ids)
    if not is_athlete_user and race_athlete.startswith("athlete:"):
        athlete_id_raw = race_athlete.split(":", 1)[1]
        selected_athlete_id = int(athlete_id_raw) if athlete_id_raw.isdigit() else None
        if selected_athlete_id in group_athlete_ids:
            scoped_athlete_ids = {selected_athlete_id}
        else:
            race_athlete = "all"
    elif race_athlete != "all":
        race_athlete = "all"

    linked_race_ids = set(
        RaceEntry.objects.filter(race_distance__race__in=races)
        .filter(Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True))
        .values_list("race_distance__race_id", flat=True)
    )
    linked_race_ids.update(race_id for race_id, athlete_id in RaceAttendance.objects.filter(race__in=races).values_list("race_id", "athlete_id"))
    race_rows = []
    for race in races:
        distances = _sorted_race_distances(race)
        distance_participant_counts = {distance.id: 0 for distance in distances}
        calendar_status_rank = 0
        athlete_rows = []
        for athlete in race_athletes:
            distance_entries = []
            attend = (race.id, athlete.id) in attending
            participating = attend
            for distance in distances:
                if not distance.allows_athlete(athlete):
                    continue
                entry = entry_map.get((distance.id, athlete.id))
                participating = participating or bool(
                    entry and (entry.coach_selected or entry.athlete_selected or entry.target_selected)
                )
                if athlete.id in scoped_athlete_ids and entry and (entry.coach_selected or entry.athlete_selected or entry.target_selected):
                    distance_participant_counts[distance.id] += 1
                    if entry.target_selected:
                        entry_rank = 4 if entry.coach_selected and entry.athlete_selected else 2
                    else:
                        entry_rank = 3 if entry.coach_selected and entry.athlete_selected else 1
                    calendar_status_rank = max(calendar_status_rank, entry_rank)
                distance_entries.append({"distance": distance, "entry": entry})
            athlete_rows.append({
                "athlete": athlete,
                "attend": attend,
                "distance_entries": distance_entries,
                "participating": participating,
                "in_count_scope": athlete.id in scoped_athlete_ids,
                "plan_ids": ",".join(plan_ids_by_athlete.get(athlete.id, [])),
            })
        attendance_only_count = sum(
            1 for athlete_row in athlete_rows
            if athlete_row["in_count_scope"] and athlete_row["attend"]
            and not any(item["entry"] and (item["entry"].coach_selected or item["entry"].athlete_selected or item["entry"].target_selected)
                        for item in athlete_row["distance_entries"])
        )
        scoped_participant_count = sum(
            1 for athlete_row in athlete_rows
            if athlete_row["athlete"].id in scoped_athlete_ids and athlete_row["participating"]
        )
        distance_rows = []
        for distance in distances:
            if is_athlete_user and not distance.allows_athlete(current_athlete):
                continue
            scoped_entry = None
            if is_athlete_user:
                scoped_entry = entry_map.get((distance.id, current_athlete.id))
            selection_class = ""
            if scoped_entry and (scoped_entry.coach_selected or scoped_entry.athlete_selected or scoped_entry.target_selected):
                if scoped_entry.target_selected:
                    selection_class = "race-choice-target-confirmed" if scoped_entry.coach_selected and scoped_entry.athlete_selected else "race-choice-target-pending"
                else:
                    selection_class = "race-choice-confirmed" if scoped_entry.coach_selected and scoped_entry.athlete_selected else "race-choice-pending"
            distance_rows.append({
                "distance": distance,
                "participant_count": distance_participant_counts[distance.id],
                "selection_class": selection_class,
            })
        race_rows.append({
            "race": race,
            "distances": [distance for distance in distances if not is_athlete_user or distance.allows_athlete(current_athlete)],
            "distance_rows": distance_rows,
            "attendance_only_count": attendance_only_count,
            "participant_count": scoped_participant_count,
            "can_delete": race.id not in linked_race_ids,
            "calendar_status_class": {
                0: "race-calendar-none",
                1: "race-calendar-pending",
                2: "race-calendar-target-pending",
                3: "race-calendar-confirmed",
                4: "race-calendar-target-confirmed",
            }[calendar_status_rank],
            "athlete_rows": athlete_rows,
        })

    if not show_all_races:
        race_rows = [row for row in race_rows if row["participant_count"] > 0]

    race_group_options = [
        {"value": f"plan:{plan.id}", "label": plan.name}
        for plan in trainer_plans
    ]
    race_athlete_options = [
        {"value": f"athlete:{athlete.id}", "label": athlete.name}
        for athlete in race_athletes if athlete.id in group_athlete_ids
    ]
    # In the race popup, start with only athletes who have at least one
    # selection; the dropdown can still be changed to All or any group.
    popup_initial_filter = "participating"

    column_size, extra_rows = divmod(len(race_rows), 3)
    race_columns = []
    column_start = 0
    for column_index in range(3):
        column_end = column_start + column_size + (1 if column_index < extra_rows else 0)
        race_columns.append(race_rows[column_start:column_end])
        column_start = column_end

    race_rows_by_id = {row["race"].id: row for row in race_rows}
    races_by_date = {}
    for row in race_rows:
        race = row["race"]
        first_day, last_day = max(race.date, first_visible_day), min(race.last_date, end_date)
        for offset in range((last_day - first_day).days + 1):
            races_by_date.setdefault(first_day + timedelta(days=offset), []).append(row)

    month_rows = []
    cal = py_calendar.Calendar(firstweekday=0)
    month_names = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]

    for month_year, month in _race_calendar_month_sequence(start_date, end_date):
        weeks = []
        for week in cal.monthdatescalendar(month_year, month):
            weeks.append([
                {
                    "day": day,
                    "in_month": day.month == month,
                    "races": races_by_date.get(day, []),
                }
                for day in week
            ])
        month_rows.append({
            "year": month_year,
            "month": month,
            "name": f"{month_names[month - 1]} {month_year}",
            "weeks": weeks,
        })

    period_options = [
        {"key": "season", "label": f"{year}/{str(year + 1)[-2:]}", "year": year},
        {"key": "current_next", "label": "Current + next", "year": today.year},
        {"key": "outdoor", "label": "Outdoor", "year": year},
        {"key": "indoor", "label": "Indoor", "year": year},
        {"key": "full", "label": "Full year", "year": year},
    ]

    race_month_groups = []
    for row in race_rows:
        month_key = row["race"].date.strftime("%Y-%m")
        if not race_month_groups or race_month_groups[-1]["key"] != month_key:
            race_month_groups.append({
                "key": month_key,
                "label": f"{month_names[row['race'].date.month - 1]} {row['race'].date.year}",
                "rows": [],
            })
        race_month_groups[-1]["rows"].append(row)

    response = render(request, "core/race_calendar.html", {
        "embedded_in_year_planner": view_mode == "year_list",
        "year": year,
        "previous_year": period["previous_year"],
        "next_year": period["next_year"],
        "view_mode": view_mode,
        "period_mode": period_mode,
        "period_label": period["label"],
        "period_options": period_options,
        "race_rows": race_rows,
        "race_columns": race_columns,
        "race_month_groups": race_month_groups,
        "race_rows_by_id": race_rows_by_id,
        "month_rows": month_rows,
        "distance_choices": RaceEventDistance.DISTANCE_CHOICES,
        "distance_categories": RaceEventDistance.Category.choices,
        "race_type_choices": RaceEvent.RACE_TYPE_CHOICES,
        "race_type_filter": race_type_filter,
        "trainer_plans": trainer_plans,
        "race_athletes": race_athletes,
        "race_group_options": race_group_options,
        "race_athlete_options": race_athlete_options,
        "race_group": race_group,
        "race_athlete": race_athlete,
        "popup_initial_filter": popup_initial_filter,
        "show_all_races": show_all_races,
        "hide_past_events": hide_past_events,
        "is_athlete_user": is_athlete_user,
        "current_athlete": current_athlete,
        "errors": errors,
        "today": today,
    })
    if view_mode == "year_list":
        response["X-Frame-Options"] = "SAMEORIGIN"
    return response



@login_required
@require_http_methods(["POST"])
def race_calendar_type_save_view(request, race_id: int):
    if _athlete_for_user(request.user) and not request.user.is_staff and not request.user.is_superuser:
        return HttpResponse("Not allowed", status=403)
    race = get_object_or_404(RaceEvent.objects.filter(owner=_active_coach_user(request)), id=race_id)
    race_type = request.POST.get("race_type", "")
    if race_type not in dict(RaceEvent.RACE_TYPE_CHOICES):
        return HttpResponse("Invalid race type", status=400)
    race.race_type = race_type
    race.save(update_fields=["race_type", "updated_at"])
    return JsonResponse({"ok": True, "race_type": race.race_type})


def _race_has_selected_athletes(race):
    return RaceAttendance.objects.filter(race=race).exists() or RaceEntry.objects.filter(race_distance__race=race).filter(
        Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True)
    ).exists()


@login_required
@require_http_methods(["POST"])
def race_calendar_delete_view(request, race_id: int):
    race = get_object_or_404(RaceEvent.objects.filter(owner=_active_coach_user(request)), id=race_id)
    if _race_has_selected_athletes(race):
        return HttpResponse("Cannot delete this race while athletes are linked. Remove all athlete selections first.", status=409)
    year = _race_calendar_return_year(request, race.date.year)
    view_mode = (request.POST.get("view") or request.GET.get("view") or "list").strip().lower()
    period_mode = (request.POST.get("period") or request.GET.get("period") or "full").strip().lower()
    race_group = (request.POST.get("race_group") or "all").strip().lower()
    race_athlete = (request.POST.get("race_athlete") or "all").strip().lower()
    show_all_races = request.POST.get("show_all") == "1"
    race.delete()
    return _race_calendar_redirect_for_year(year, view_mode, period_mode, show_all_races=show_all_races, race_group=race_group, race_athlete=race_athlete, race_type_filter=request.POST.get("race_type_filter", "all"))


@login_required
@require_http_methods(["POST"])
@transaction.atomic
def race_calendar_distance_add_view(request, race_id: int):
    current_athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(current_athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_athlete_user:
        race = get_object_or_404(
            RaceEvent.objects.select_for_update().filter(owner_id=current_athlete.owner_id), id=race_id
        )
    else:
        race = get_object_or_404(RaceEvent.objects.select_for_update().filter(owner=_active_coach_user(request)), id=race_id)
    selected_distances = request.POST.getlist("distances")
    remove_distance_ids = [value for value in request.POST.getlist("remove_distances") if value.isascii() and value.isdigit()]
    custom_raw = (request.POST.get("custom_distance_m") or "").strip()
    allowed = {value for value, _ in RaceEventDistance.DISTANCE_CHOICES}
    category = "" if is_athlete_user else request.POST.get("new_category", "")
    valid_categories = RaceEventDistance.Category.values
    if category not in valid_categories:
        return HttpResponse("Invalid distance category.", status=400)
    if not is_athlete_user:
        edits = []
        reserved_categories = set()
        for distance in race.distances.all():
            new_category = request.POST.get(f"category_{distance.pk}", distance.category)
            if new_category == distance.category or str(distance.pk) in remove_distance_ids:
                continue
            if new_category not in valid_categories:
                return HttpResponse("Invalid distance category.", status=400)
            key = (distance.distance, distance.custom_distance_m, new_category)
            if key in reserved_categories:
                return HttpResponse("This distance already exists for that category.", status=400)
            if race.distances.filter(distance=distance.distance, custom_distance_m=distance.custom_distance_m,
                                     category=new_category).exclude(pk__in=[distance.pk, *remove_distance_ids]).exists():
                return HttpResponse("This distance already exists for that category.", status=400)
            if new_category and RaceEntry.objects.filter(race_distance=distance).filter(
                Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True)
            ).exclude(athlete__gender=new_category).exists():
                return HttpResponse("Clear incompatible athlete selections before restricting this distance.", status=400)
            edits.append((distance, new_category))
            reserved_categories.add(key)

    if remove_distance_ids and not is_athlete_user:
        RaceEventDistance.objects.filter(race=race, id__in=remove_distance_ids).delete()
    if not is_athlete_user:
        for distance, new_category in edits:
            distance.category = new_category
            distance.save(update_fields=["category", "updated_at"])

    for distance in selected_distances:
        distance = (distance or "").strip()
        if not distance or distance == "custom" or distance not in allowed:
            continue
        if is_athlete_user:
            same_distance = Q(distance=distance)
            if distance.isdecimal():
                same_distance |= Q(custom_distance_m=int(distance))
            if race.distances.filter(same_distance).exclude(category="").exists():
                continue

        RaceEventDistance.objects.get_or_create(
            race=race,
            distance=distance,
            custom_distance_m=None,
            category=category,
        )

    if custom_raw:
        try:
            custom_distance_m = int(custom_raw)
        except ValueError:
            custom_distance_m = None

        if custom_distance_m and custom_distance_m > 0 and not (
            is_athlete_user and race.distances.filter(
                Q(custom_distance_m=custom_distance_m) | Q(distance=str(custom_distance_m))
            ).exclude(category="").exists()
        ):
            RaceEventDistance.objects.get_or_create(
                race=race,
                distance="custom",
                custom_distance_m=custom_distance_m,
                category=category,
            )

    view_mode = (request.POST.get("view") or request.GET.get("view") or "list").strip().lower()
    period_mode = (request.POST.get("period") or request.GET.get("period") or "full").strip().lower()
    race_group = (request.POST.get("race_group") or "all").strip().lower()
    race_athlete = (request.POST.get("race_athlete") or "all").strip().lower()
    show_all_races = request.POST.get("show_all") == "1"
    return _race_calendar_redirect_for_year(_race_calendar_return_year(request, race.date.year), view_mode, period_mode, show_all_races=show_all_races, race_group=race_group, race_athlete=race_athlete, race_type_filter=request.POST.get("race_type_filter", "all"))


@login_required
@require_http_methods(["POST"])
def race_calendar_distance_delete_view(request, race_id: int, distance_id: int):
    race = get_object_or_404(RaceEvent.objects.filter(owner=_active_coach_user(request)), id=race_id)
    distance = get_object_or_404(RaceEventDistance.objects.filter(race=race), id=distance_id)
    view_mode = (request.POST.get("view") or request.GET.get("view") or "list").strip().lower()
    period_mode = (request.POST.get("period") or request.GET.get("period") or "full").strip().lower()
    race_group = (request.POST.get("race_group") or "all").strip().lower()
    race_athlete = (request.POST.get("race_athlete") or "all").strip().lower()
    show_all_races = request.POST.get("show_all") == "1"
    distance.delete()
    return _race_calendar_redirect_for_year(_race_calendar_return_year(request, race.date.year), view_mode, period_mode, show_all_races=show_all_races, race_group=race_group, race_athlete=race_athlete, race_type_filter=request.POST.get("race_type_filter", "all"))


@login_required
@require_http_methods(["POST"])
def race_calendar_entries_save_view(request, race_id: int):
    current_athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(current_athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_athlete_user:
        allowed_owner_ids = {current_athlete.owner_id} if current_athlete.owner_id else set()
        allowed_owner_ids.update(
            Group.objects.filter(athletes=current_athlete).values_list("owner_id", flat=True)
        )
        allowed_owner_ids.update(
            TrainingPlan.objects.filter(
                Q(athletes=current_athlete) | Q(groups__athletes=current_athlete)
            ).values_list("owner_id", flat=True)
        )
        allowed_owner_ids.discard(None)
        race = get_object_or_404(RaceEvent.objects.filter(owner_id__in=allowed_owner_ids), id=race_id)
        athletes = [current_athlete]
    else:
        race = get_object_or_404(RaceEvent.objects.filter(owner=_active_coach_user(request)), id=race_id)
        posted_athlete_ids = {
            int(value) for value in request.POST.getlist("athletes") if value.isdigit()
        }
        athletes = list(
            _filter_owned(Athlete.objects.filter(id__in=posted_athlete_ids), request)
        )

    distances = _sorted_race_distances(race)
    changed_athletes = []
    with transaction.atomic():
        for athlete in athletes:
            states = []
            for distance in distances:
                if not distance.allows_athlete(athlete):
                    continue
                entry = RaceEntry.objects.filter(race_distance=distance, athlete=athlete).first()
                coach_selected = bool(entry and entry.coach_selected)
                athlete_selected = bool(entry and entry.athlete_selected)
                target_selected = bool(entry and entry.target_selected)
                if is_athlete_user:
                    athlete_selected = request.POST.get(f"athlete_{athlete.id}_{distance.id}") == "1"
                else:
                    coach_selected = request.POST.get(f"coach_{athlete.id}_{distance.id}") == "1"
                target_selected = request.POST.get(f"target_{athlete.id}_{distance.id}") == "1"
                states.append((distance, entry, coach_selected, athlete_selected, target_selected))

            selected_states = [state for state in states if any(state[2:])]
            if len(selected_states) > 3:
                return HttpResponse("Select at most three distances per athlete.", status=400)

            if request.POST.get("attendance_fields") == "1":
                if request.POST.get(f"attend_{athlete.id}") == "1":
                    RaceAttendance.objects.get_or_create(race=race, athlete=athlete)
                else:
                    RaceAttendance.objects.filter(race=race, athlete=athlete).delete()
            athlete_changed = False
            for distance, entry, coach_selected, athlete_selected, target_selected in states:
                old_state = (
                    bool(entry and entry.coach_selected),
                    bool(entry and entry.athlete_selected),
                    bool(entry and entry.target_selected),
                )
                new_state = (coach_selected, athlete_selected, target_selected)
                if old_state == new_state:
                    continue
                athlete_changed = True
                if not any(new_state):
                    if entry:
                        entry.delete()
                else:
                    RaceEntry.objects.update_or_create(
                        race_distance=distance,
                        athlete=athlete,
                        defaults={
                            "coach_selected": coach_selected,
                            "athlete_selected": athlete_selected,
                            "target_selected": target_selected,
                        },
                    )
            if athlete_changed:
                changed_athletes.append(athlete)

    for athlete in changed_athletes:
        _sync_race_training_override(athlete, race)

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "can_delete": not _race_has_selected_athletes(race)})

    view_mode = (request.POST.get("view") or "list").strip()
    period_mode = (request.POST.get("period") or "full").strip()
    race_group = (request.POST.get("race_group") or "all").strip().lower()
    race_athlete = (request.POST.get("race_athlete") or "all").strip().lower()
    show_all_races = request.POST.get("show_all") == "1"
    return _race_calendar_redirect_for_year(_race_calendar_return_year(request, race.date.year), view_mode, period_mode, show_all_races=show_all_races, race_group=race_group, race_athlete=race_athlete, race_type_filter=request.POST.get("race_type_filter", "all"))


@login_required
@require_http_methods(["GET", "POST"])
def race_select_view(request):
    today = date.today()

    try:
        year = int(request.GET.get("year") or request.POST.get("year") or today.year)
    except ValueError:
        year = today.year

    if year < 2000 or year > 2100:
        year = today.year

    view_mode = (request.GET.get("view") or request.POST.get("view") or "calendar").strip().lower()
    if view_mode not in ("list", "calendar"):
        view_mode = "list"

    period_mode = (request.GET.get("period") or request.POST.get("period") or "full").strip().lower()
    allowed_periods = {"season", "full", "outdoor", "indoor", "current_next"}
    if period_mode not in allowed_periods:
        period_mode = "full"

    current_athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(current_athlete and not request.user.is_staff and not request.user.is_superuser)
    data_owner = _active_coach_user(request)

    race_owner_ids = []
    if is_athlete_user:
        owner_ids = set()

        if getattr(current_athlete, "owner_id", None):
            owner_ids.add(current_athlete.owner_id)

        for plan in TrainingPlan.objects.order_by("id"):
            try:
                if current_athlete.id in plan.targeted_athlete_ids():
                    owner_id = getattr(plan, "owner_id", None)
                    if owner_id:
                        owner_ids.add(owner_id)
            except Exception:
                continue

        for group in Group.objects.filter(athletes=current_athlete):
            owner_id = getattr(group, "owner_id", None)
            if owner_id:
                owner_ids.add(owner_id)

        race_owner_ids = sorted(owner_ids)
    else:
        race_owner_ids = [data_owner.id]

    scope_mode = (request.GET.get("scope") or request.POST.get("scope") or "group").strip().lower()
    if scope_mode not in ("group", "athlete"):
        scope_mode = "group"
    if is_athlete_user:
        scope_mode = "athlete"

    period = _race_calendar_period_bounds(year, period_mode, today)
    start_date = period["start_date"]
    end_date = period["end_date"]

    if is_athlete_user:
        groups = []
        all_athletes = [current_athlete]
    else:
        groups = list(_filter_owned(Group.objects.prefetch_related("athletes").order_by("name"), data_owner))
        all_athletes = list(_filter_owned(Athlete.objects.order_by("name"), data_owner))

    selected_group_id = (request.GET.get("group") or request.POST.get("group") or "").strip()
    selected_athlete_id = (request.GET.get("athlete") or request.POST.get("athlete") or "").strip()
    if is_athlete_user:
        selected_group_id = ""
        selected_athlete_id = str(current_athlete.id)

    selected_group = None
    if selected_group_id:
        try:
            selected_group = next((g for g in groups if g.id == int(selected_group_id)), None)
        except ValueError:
            selected_group = None

    if selected_group is None and groups:
        selected_group = groups[0]
        selected_group_id = str(selected_group.id)

    selected_athlete = None
    if selected_athlete_id:
        try:
            selected_athlete = next((a for a in all_athletes if a.id == int(selected_athlete_id)), None)
        except ValueError:
            selected_athlete = None

    if selected_athlete is None and all_athletes:
        selected_athlete = all_athletes[0]
        selected_athlete_id = str(selected_athlete.id)

    if scope_mode == "athlete":
        athletes = [selected_athlete] if selected_athlete else []
    elif selected_group:
        athletes = list(selected_group.athletes.order_by("name"))
    else:
        athletes = []

    races = list(
        RaceEvent.objects
        .filter(owner_id__in=race_owner_ids, date__lte=end_date)
        .filter(Q(end_date__gte=start_date) | Q(end_date__isnull=True, date__gte=start_date))
        .prefetch_related("distances")
        .order_by("date", "name", "id")
    )

    race_distances = []
    distances_by_race_id = {}
    for race in races:
        distances = _sorted_race_distances(race)
        distances_by_race_id[race.id] = distances
        for distance in distances:
            race_distances.append(distance)

    if request.method == "POST":
        affected_race_athletes = set()
        existing_entries = {
            (entry.race_distance_id, entry.athlete_id): entry
            for entry in RaceEntry.objects.filter(
                race_distance__in=race_distances,
                athlete__in=athletes,
            )
        }

        with transaction.atomic():
            for athlete in athletes:
                for race in races:
                    distances = distances_by_race_id.get(race.id, [])
                    allowed_distance_ids = {str(distance.id) for distance in distances if distance.allows_athlete(athlete)}
                    coach_selected_ids = {
                        value for value in request.POST.getlist(f"coach_distances_{race.id}_{athlete.id}")
                        if value in allowed_distance_ids
                    }
                    target_selected_ids = {
                        value for value in request.POST.getlist(f"target_distances_{race.id}_{athlete.id}")
                        if value in allowed_distance_ids
                    }
                    posted_selected_id_set = set(list(coach_selected_ids | target_selected_ids)[:3])

                    for distance in distances:
                        if not distance.allows_athlete(athlete):
                            continue
                        distance_id = str(distance.id)
                        existing_entry = existing_entries.get((distance.id, athlete.id))

                        coach_selected = distance_id in coach_selected_ids and distance_id in posted_selected_id_set
                        target_selected = distance_id in target_selected_ids and distance_id in posted_selected_id_set
                        athlete_selected = False

                        new_state = (coach_selected, athlete_selected, target_selected)
                        old_state = (
                            bool(existing_entry and existing_entry.coach_selected),
                            bool(existing_entry and existing_entry.athlete_selected),
                            bool(existing_entry and existing_entry.target_selected),
                        )
                        if new_state == old_state:
                            continue

                        affected_race_athletes.add((athlete.id, race.id))

                        if not coach_selected and not athlete_selected and not target_selected:
                            if existing_entry:
                                existing_entry.delete()
                            continue

                        if existing_entry:
                            existing_entry.coach_selected = coach_selected
                            existing_entry.athlete_selected = athlete_selected
                            existing_entry.target_selected = target_selected
                            existing_entry.save(update_fields=["coach_selected", "athlete_selected", "target_selected", "updated_at"])
                        else:
                            RaceEntry.objects.create(
                                race_distance=distance,
                                athlete=athlete,
                                coach_selected=coach_selected,
                                athlete_selected=athlete_selected,
                                target_selected=target_selected,
                            )

        athlete_by_id = {athlete.id: athlete for athlete in athletes}
        race_by_id = {race.id: race for race in races}
        for athlete_id, race_id in affected_race_athletes:
            athlete_obj = athlete_by_id.get(athlete_id)
            race_obj = race_by_id.get(race_id)
            if athlete_obj and race_obj:
                _sync_race_training_override(athlete_obj, race_obj)

        if scope_mode == "athlete":
            return redirect(f"/race-select/?year={year}&view={view_mode}&period={period_mode}&scope=athlete&athlete={selected_athlete_id}")
        return redirect(f"/race-select/?year={year}&view={view_mode}&period={period_mode}&scope=group&group={selected_group_id}")

    entries = {
        (entry.race_distance_id, entry.athlete_id): entry
        for entry in RaceEntry.objects.filter(
            race_distance__in=race_distances,
            athlete__in=athletes,
        )
    }

    rows = []
    races_by_date = {}

    for race in races:
        distances = distances_by_race_id.get(race.id, [])
        cells = []

        for athlete in athletes:
            distance_cells = []
            for distance in distances:
                entry = entries.get((distance.id, athlete.id))
                distance_cells.append({
                    "distance": distance,
                    "available": distance.allows_athlete(athlete),
                    "coach_selected": bool(entry and (entry.coach_selected or getattr(entry, "athlete_selected", False))),
                    "athlete_selected": bool(entry and getattr(entry, "athlete_selected", False)),
                    "target_selected": bool(entry and entry.target_selected),
                })

            cells.append({
                "athlete": athlete,
                "distance_cells": distance_cells,
            })

        row = {
            "race": race,
            "distances": distances,
            "cells": cells,
        }
        rows.append(row)
        first_day, last_day = max(race.date, start_date), min(race.last_date, end_date)
        for offset in range((last_day - first_day).days + 1):
            races_by_date.setdefault(first_day + timedelta(days=offset), []).append(row)

    month_rows = []
    cal = py_calendar.Calendar(firstweekday=0)
    month_names = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ]

    for month_year, month in _race_calendar_month_sequence(start_date, end_date):
        weeks = []
        for week in cal.monthdatescalendar(month_year, month):
            weeks.append([
                {
                    "day": day,
                    "in_month": day.month == month,
                    "races": races_by_date.get(day, []),
                }
                for day in week
            ])
        month_rows.append({
            "year": month_year,
            "month": month,
            "name": f"{month_names[month - 1]} {month_year}",
            "weeks": weeks,
        })

    period_options = [
        {"key": "season", "label": f"{year}/{str(year + 1)[-2:]}", "year": year},
        {"key": "current_next", "label": "Current / next month", "year": today.year},
        {"key": "outdoor", "label": f"Outdoor {year}", "year": year},
        {"key": "indoor", "label": f"Indoor {year}/{str(year + 1)[-2:]}", "year": year},
        {"key": "full", "label": f"Full year {year}", "year": year},
    ]

    query_base = f"year={year}&view={view_mode}&period={period_mode}&scope={scope_mode}"
    if scope_mode == "athlete":
        query_base += f"&athlete={selected_athlete_id}"
    else:
        query_base += f"&group={selected_group_id}"

    all_period_races_count = RaceEvent.objects.filter(date__gte=start_date, date__lte=end_date).count()
    race_select_debug = {
        "user": getattr(request.user, "username", ""),
        "athlete": getattr(current_athlete, "name", "") if current_athlete else "",
        "athlete_id": getattr(current_athlete, "id", "") if current_athlete else "",
        "athlete_owner_id": getattr(current_athlete, "owner_id", "") if current_athlete else "",
        "race_owner_ids": race_owner_ids,
        "period": f"{start_date} – {end_date}",
        "athletes_count": len(athletes),
        "races_count": len(races),
        "race_distances_count": len(race_distances),
        "all_period_races_count": all_period_races_count,
    }

    return render(request, "core/race_select.html", {
        "year": year,
        "previous_year": period["previous_year"],
        "next_year": period["next_year"],
        "view_mode": view_mode,
        "period_mode": period_mode,
        "period_label": period["label"],
        "period_options": period_options,
        "scope_mode": scope_mode,
        "query_base": query_base,
        "groups": groups,
        "selected_group": selected_group,
        "selected_group_id": selected_group_id,
        "all_athletes": all_athletes,
        "selected_athlete": selected_athlete,
        "selected_athlete_id": selected_athlete_id,
        "athletes": athletes,
        "rows": rows,
        "month_rows": month_rows,
        "is_athlete_user": is_athlete_user,
        "current_athlete": current_athlete,
        "race_select_debug": race_select_debug,
    })


# -----------------------------
# Settings (persistent per coach)
# -----------------------------
@login_required
@require_http_methods(["GET", "POST"])
def settings_view(request):
    athlete = _athlete_for_user(request.user)
    if is_coach_tools_only_user(request.user) or (
        athlete and not request.user.is_staff and not request.user.is_superuser
    ):
        return HttpResponse("Forbidden", status=403)

    if request.method == "POST" and request.POST.get("action") == "save_mobile_layout":
        layout = request.POST.get("individual_plans_mobile_layout", "week_grid")
        if layout not in {"week_grid", "day_cards"}:
            return HttpResponse("Invalid mobile layout.", status=400)
        CoachSettings.objects.update_or_create(
            user=request.user, defaults={"individual_plans_day_cards": layout == "day_cards"},
        )
        if request.POST.get("autosave") == "1":
            return HttpResponse(status=204)
        return redirect("settings")

    if request.method == "POST" and request.POST.get("action") == "autosave":
        return _autosave_coach_setting(request)

    # Settings follow the currently selected coach view, just like planning data.
    # This matters for an admin who is working in another coach's account.
    settings_owner = _active_coach_user(request)
    can_edit_settings = request.user.id == settings_owner.id
    coach_settings, _ = CoachSettings.objects.get_or_create(user=settings_owner)
    loopland_style_available = bool(
        (request.user.is_staff or request.user.is_superuser)
        and coach_settings.team and coach_settings.team.is_loopland
    )
    shared_coaches = list(
        CoachAccess.objects
        .filter(owner=settings_owner)
        .exclude(grantee=settings_owner)
        .select_related("grantee")
        .order_by("grantee__username", "grantee_id")
    )

    if request.method == "POST":
        if not can_edit_settings:
            return HttpResponse("Only the coach can change these settings.", status=403)
        coach_settings.detailed_camps_enabled = (request.POST.get("detailed_camps_enabled") == "on")
        coach_settings.zone_adjustments_enabled = request.POST.get("zone_adjustments_enabled") == "on"
        if loopland_style_available:
            coach_settings.loopland_style_enabled = request.POST.get("loopland_style_enabled") == "on"
            if request.POST.get("loopland_papendal") in ("on", "off"):
                coach_settings.loopland_papendal = request.POST["loopland_papendal"] == "on"
        coach_settings.split_z0_z1 = request.POST.get("split_z0_z1") == "on"
        coach_settings.individual_plans_first_names_only = request.POST.get("individual_plans_first_names_only") == "on"
        coach_settings.focus_points_enabled = (request.POST.get("focus_points_enabled") == "on")
        coach_settings.live_sharing_training_schedules = (request.POST.get("live_sharing_training_schedules") == "on")
        coach_settings.see_session_km = (request.POST.get("see_session_km") == "on")
        schedule_days = request.POST.get("missing_schedule_days")
        if schedule_days in {"1", "3", "7"}:
            coach_settings.missing_schedule_days = int(schedule_days)
        pause_mode = request.POST.get("pause_mode")
        if pause_mode in dict(CoachSettings.PAUSE_MODE_CHOICES):
            coach_settings.pause_mode = pause_mode
        coach_settings.evaluations_enabled = (request.POST.get("evaluations_enabled") == "on")
        coach_settings.under_dev_enabled = (request.POST.get("under_dev_enabled") == "on")
        coach_settings.training_evaluation_pain_enabled = (
            request.POST.get("training_evaluation_pain_enabled") == "on"
        )
        coach_settings.evaluation_sharing_enabled = (request.POST.get("evaluation_sharing_enabled") == "on")
        coach_settings.save(update_fields=[
            "evaluations_enabled",
            "under_dev_enabled",
            "training_evaluation_pain_enabled",
            "evaluation_sharing_enabled",
            "detailed_camps_enabled",
            "zone_adjustments_enabled",
            "individual_plans_first_names_only", "split_z0_z1", "loopland_style_enabled", "loopland_papendal",
            "missing_schedule_days",
            "focus_points_enabled",
            "live_sharing_training_schedules",
            "see_session_km",
            "pause_mode",
            "updated_at",
        ])
        for access in shared_coaches:
            values = {
                "training": request.POST.get(f"evaluation-share-{access.grantee_id}-training") == "on",
                "week": request.POST.get(f"evaluation-share-{access.grantee_id}-week") == "on",
                "vitals": request.POST.get(f"evaluation-share-{access.grantee_id}-vitals") == "on",
            }
            if any(values.values()):
                CoachEvaluationSharing.objects.update_or_create(
                    owner=settings_owner,
                    grantee=access.grantee,
                    defaults=values,
                )
            else:
                CoachEvaluationSharing.objects.filter(
                    owner=settings_owner,
                    grantee=access.grantee,
                ).delete()
        return redirect("/settings/")

    share_map = {
        share.grantee_id: share
        for share in CoachEvaluationSharing.objects.filter(
            owner=settings_owner,
            grantee_id__in=[access.grantee_id for access in shared_coaches],
        )
    }
    evaluation_share_rows = [
        {
            "access": access,
            "share": share_map.get(access.grantee_id),
        }
        for access in shared_coaches
    ]

    return render(request, "core/settings.html", {
        "evaluations_enabled": coach_settings.evaluations_enabled,
        "under_dev_enabled": coach_settings.under_dev_enabled,
        "training_evaluation_pain_enabled": coach_settings.training_evaluation_pain_enabled,
        "evaluation_sharing_enabled": coach_settings.evaluation_sharing_enabled,
        "evaluation_share_rows": evaluation_share_rows,
        "detailed_camps_enabled": coach_settings.detailed_camps_enabled,
        "zone_adjustments_enabled": coach_settings.zone_adjustments_enabled,
        "individual_plans_first_names_only": coach_settings.individual_plans_first_names_only,
        "split_z0_z1": coach_settings.split_z0_z1,
        "loopland_style_available": loopland_style_available,
        "loopland_style_enabled": coach_settings.loopland_style_enabled,
        "loopland_papendal": coach_settings.loopland_papendal,
        "focus_points_enabled": coach_settings.focus_points_enabled,
        "live_sharing_training_schedules": coach_settings.live_sharing_training_schedules,
        "see_session_km": coach_settings.see_session_km,
        "individual_plans_day_cards": CoachSettings.objects.filter(
            user=request.user, individual_plans_day_cards=True,
        ).exists(),
        "pause_mode": coach_settings.pause_mode,
        "pause_mode_choices": CoachSettings.PAUSE_MODE_CHOICES,
        "missing_schedule_days": coach_settings.missing_schedule_days,
        "missing_schedule_choices": CoachSettings.MISSING_SCHEDULE_CHOICES,
        "can_edit_settings": can_edit_settings,
    })


def _autosave_coach_setting(request):
    field = request.POST.get("field", "")
    value = request.POST.get("value", "").strip()
    toggles = {
        "detailed_camps_enabled", "focus_points_enabled", "live_sharing_training_schedules",
        "zone_adjustments_enabled", "individual_plans_first_names_only", "split_z0_z1", "loopland_style_enabled", "loopland_papendal",
        "see_session_km", "evaluations_enabled", "under_dev_enabled",
        "training_evaluation_pain_enabled", "evaluation_sharing_enabled",
    }
    if request.user.pk != _active_coach_user(request).pk:
        return HttpResponse("Only the coach can change these settings.", status=403)

    if field in {"loopland_style_enabled", "loopland_papendal"}:
        settings = CoachSettings.objects.filter(user=request.user).select_related("team").first()
        if not ((request.user.is_staff or request.user.is_superuser) and settings and settings.team and settings.team.is_loopland):
            return HttpResponse("Forbidden", status=403)

    if field in toggles and value in {"on", "off"}:
        update = {field: value == "on"}
    elif field == "missing_schedule_days" and value in {"1", "3", "7"}:
        update = {field: int(value)}
    elif field == "pause_mode" and value in dict(CoachSettings.PAUSE_MODE_CHOICES):
        update = {field: value}
    else:
        update = None
    if update is not None:
        CoachSettings.objects.update_or_create(user=request.user, defaults=update)
        return HttpResponse(status=204)

    sharing_field = re.fullmatch(r"evaluation-share-([0-9]{1,18})-(training|week|vitals)", field)
    if sharing_field and value in {"on", "off"}:
        grantee_id, key = sharing_field.groups()
        with transaction.atomic():
            access = CoachAccess.objects.select_for_update().filter(owner=request.user, grantee_id=grantee_id).first()
            if not access or access.grantee_id == request.user.pk:
                return HttpResponse("This coach has no sharing access.", status=403)
            share, _ = CoachEvaluationSharing.objects.update_or_create(
                owner=request.user, grantee_id=grantee_id, defaults={key: value == "on"},
            )
            if not (share.training or share.week or share.vitals):
                share.delete()
    else:
        return HttpResponse("Invalid setting or value.", status=400)
    return HttpResponse(status=204)


@login_required
@require_http_methods(["GET", "POST"])
def detailed_camps_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_coach_tools_only_user(request.user):
        return HttpResponse("Forbidden", status=403)

    owner = athlete.owner if is_athlete_user else _active_coach_user(request)
    enabled = (
        bool(getattr(athlete, "year_planner_whereabouts_enabled", False))
        if is_athlete_user
        else CoachSettings.objects.filter(user=owner, detailed_camps_enabled=True).exists()
    )
    if not enabled:
        return redirect("planning_overview")

    if request.method == "POST":
        if is_athlete_user:
            return HttpResponse("Forbidden", status=403)
        if request.POST.get("action") != "create_camp":
            return HttpResponse("Unknown action", status=400)
        name = re.sub(r"\s+", " ", (request.POST.get("name") or "").strip())[:120]
        try:
            start_date = _parse_iso_date(request.POST.get("start_date"))
            end_date = _parse_iso_date(request.POST.get("end_date"))
        except (TypeError, ValueError):
            start_date = end_date = None
        athlete_ids = {
            int(value) for value in request.POST.getlist("athlete_ids") if str(value).isdigit()
        }
        available_athletes = Athlete.objects.filter(owner=owner, id__in=athlete_ids)
        if not name or not start_date or not end_date or end_date < start_date or not athlete_ids or not available_athletes.exists():
            camps = _detailed_camps_for_owner(owner, _coach_view_owner_ids(request.user))
            return render(request, "core/detailed_camps.html", {
                "camps": camps,
                "available_athletes": Athlete.objects.filter(owner=owner).order_by("name"),
                "create_error": "Choose a name, valid dates and at least one athlete.",
                "is_athlete_user": is_athlete_user,
            }, status=400)
        for athlete_obj in available_athletes:
            YearPlannerWhereabout.objects.create(
                owner=owner,
                athlete=athlete_obj,
                start_date=start_date,
                end_date=end_date,
                whereabouts_type="camp",
                note=name,
            )
        return redirect(f"{reverse('detailed_camp_detail')}?{urlencode({'camp': _camp_identity(name)})}")

    camps = _detailed_camps_for_owner(
        owner,
        _coach_view_owner_ids(request.user),
        athlete_id=athlete.id if is_athlete_user else None,
        include_all_coaches=is_athlete_user,
    )
    return render(request, "core/detailed_camps.html", {
        "camps": camps,
        "available_athletes": Athlete.objects.filter(owner=owner).order_by("name") if not is_athlete_user else Athlete.objects.none(),
        "is_athlete_user": is_athlete_user,
    })


def _camp_identity(name):
    return re.sub(r"\s+", " ", (name or "").strip()).casefold()


def _detailed_camps_for_owner(owner, coach_ids, athlete_id=None, include_all_coaches=False):
    target_camp_keys = None
    if athlete_id is not None:
        target_camp_keys = {
            _camp_identity(note)
            for note in YearPlannerWhereabout.objects.filter(
                owner=owner,
                athlete_id=athlete_id,
                whereabouts_type="camp",
            ).exclude(note="").values_list("note", flat=True)
        }
        if not target_camp_keys:
            return []

    athlete_ranges = (
        YearPlannerWhereabout.objects
        .filter(owner=owner, athlete__isnull=False, whereabouts_type="camp")
        .exclude(note="")
        .select_related("athlete")
        .order_by("note", "start_date", "athlete__name")
    )
    coach_ranges_qs = YearPlannerWhereabout.objects.filter(
        athlete__isnull=True,
        basis_plan__isnull=True,
        whereabouts_type="camp",
    )
    if not include_all_coaches:
        coach_ranges_qs = coach_ranges_qs.filter(owner_id__in=coach_ids)
    coach_ranges = (
        coach_ranges_qs
        .exclude(note="")
        .select_related("owner")
        .order_by("note", "start_date", "owner__username")
    )
    camps_by_key = {}

    def add_range(range_obj, person, person_type):
        key = _camp_identity(range_obj.note)
        if not key:
            return
        display_name = re.sub(r"\s+", " ", range_obj.note.strip())
        camp = camps_by_key.setdefault(key, {
            "key": key,
            "name": display_name,
            "start_date": range_obj.start_date,
            "end_date": range_obj.end_date,
            "participants_by_key": {},
        })
        if display_name[:1].isupper() and not camp["name"][:1].isupper():
            camp["name"] = display_name
        camp["start_date"] = min(camp["start_date"], range_obj.start_date)
        camp["end_date"] = max(camp["end_date"], range_obj.end_date)
        participant_key = (person_type, person.id)
        participant_data = camp["participants_by_key"].setdefault(participant_key, {
            "person": person,
            "person_type": person_type,
            "owner_id": range_obj.owner_id,
            "range_ids": [],
            "arrival_date": range_obj.start_date,
            "departure_date": range_obj.end_date,
            "arrival_flight_number": range_obj.arrival_flight_number,
            "arrival_flight_time": range_obj.arrival_flight_time,
            "departure_flight_number": range_obj.departure_flight_number,
            "departure_flight_time": range_obj.departure_flight_time,
            "transport_airport_to_camp": range_obj.transport_airport_to_camp,
            "transport_camp_to_airport": range_obj.transport_camp_to_airport,
            "accommodation": range_obj.accommodation,
            "camp_comments": range_obj.camp_comments,
        })
        participant_data["range_ids"].append(range_obj.id)
        participant_data["arrival_date"] = min(participant_data["arrival_date"], range_obj.start_date)
        participant_data["departure_date"] = max(participant_data["departure_date"], range_obj.end_date)
        for field_name in (
            "arrival_flight_number",
            "arrival_flight_time",
            "departure_flight_number",
            "departure_flight_time",
            "transport_airport_to_camp",
            "transport_camp_to_airport",
            "accommodation",
            "camp_comments",
        ):
            if not participant_data[field_name] and getattr(range_obj, field_name):
                participant_data[field_name] = getattr(range_obj, field_name)

    for range_obj in athlete_ranges:
        add_range(range_obj, range_obj.athlete, "Athlete")
    for range_obj in coach_ranges:
        add_range(range_obj, range_obj.owner, "Coach")

    camps = []
    for camp in camps_by_key.values():
        if target_camp_keys is not None and camp["key"] not in target_camp_keys:
            continue
        camp["participants"] = sorted(
            camp.pop("participants_by_key").values(),
            key=lambda item: (item["person_type"], (getattr(item["person"], "name", "") or item["person"].get_username()).casefold()),
        )
        camp["participant_count"] = len(camp["participants"])
        camps.append(camp)
    return sorted(camps, key=lambda camp: (camp["start_date"], camp["name"].casefold()))


@login_required
@require_http_methods(["GET", "POST"])
def detailed_camp_detail_view(request):
    athlete = _athlete_for_user(request.user)
    is_athlete_user = bool(athlete and not request.user.is_staff and not request.user.is_superuser)
    if is_coach_tools_only_user(request.user):
        return HttpResponse("Forbidden", status=403)

    owner = athlete.owner if is_athlete_user else _active_coach_user(request)
    enabled = (
        bool(getattr(athlete, "year_planner_whereabouts_enabled", False))
        if is_athlete_user
        else CoachSettings.objects.filter(user=owner, detailed_camps_enabled=True).exists()
    )
    if not enabled:
        return redirect("planning_overview")

    camp_key = _camp_identity(request.GET.get("camp"))
    camp = next(
        (item for item in _detailed_camps_for_owner(
            owner,
            _coach_view_owner_ids(request.user),
            athlete_id=athlete.id if is_athlete_user else None,
            include_all_coaches=is_athlete_user,
        ) if item["key"] == camp_key),
        None,
    )
    if not camp:
        return redirect("detailed_camps")

    for participant in camp["participants"]:
        participant["can_edit"] = _can_edit_detailed_camp_participant(
            request, participant, athlete, is_athlete_user,
        )
    can_rename_camp = bool(not is_athlete_user and camp["participants"] and all(
        participant["can_edit"] for participant in camp["participants"]
    ))

    if request.method == "POST":
        if request.POST.get("action") == "rename_camp":
            if not can_rename_camp:
                return HttpResponse("Forbidden", status=403)
            new_name = re.sub(r"\s+", " ", (request.POST.get("name") or "").strip())[:120]
            rename_error = "Enter a camp name." if not new_name else ""
            if new_name and any(
                item["key"] != camp_key and item["key"] == _camp_identity(new_name)
                for item in _detailed_camps_for_owner(owner, _coach_view_owner_ids(request.user))
            ):
                rename_error = "A camp with that name already exists."
            if rename_error:
                context = _detailed_camp_detail_context(camp, request, error=rename_error, can_rename_camp=can_rename_camp)
                context.update({"rename_camp": True, "rename_value": new_name})
                return render(request, "core/detailed_camp_detail.html", context, status=400)

            range_ids = [
                range_id for participant in camp["participants"]
                for range_id in participant["range_ids"]
            ]
            with transaction.atomic():
                YearPlannerWhereabout.objects.filter(id__in=range_ids).update(note=new_name)
            return redirect(f"{reverse('detailed_camp_detail')}?{urlencode({'camp': _camp_identity(new_name), 'saved': '1'})}")

        if request.POST.get("action") == "add_participants":
            if is_athlete_user:
                return HttpResponse("Forbidden", status=403)
            existing_athlete_ids = {
                item["person"].id for item in camp["participants"] if item["person_type"] == "Athlete"
            }
            existing_coach_ids = {
                item["person"].id for item in camp["participants"] if item["person_type"] == "Coach"
            }
            athlete_ids = {
                int(value) for value in request.POST.getlist("athlete_ids") if str(value).isdigit()
            } - existing_athlete_ids
            coach_ids = {
                int(value) for value in request.POST.getlist("coach_ids") if str(value).isdigit()
            } - existing_coach_ids
            athletes = Athlete.objects.filter(owner=owner, id__in=athlete_ids)
            for athlete_obj in athletes:
                YearPlannerWhereabout.objects.create(
                    owner=owner,
                    athlete=athlete_obj,
                    start_date=camp["start_date"],
                    end_date=camp["end_date"],
                    whereabouts_type="camp",
                    note=camp["name"],
                )
            coaches = get_user_model().objects.filter(id__in=coach_ids)
            for coach_obj in coaches:
                if not _can_manage_year_planner_coach_whereabouts(request, coach_obj):
                    continue
                YearPlannerWhereabout.objects.create(
                    owner=coach_obj,
                    start_date=camp["start_date"],
                    end_date=camp["end_date"],
                    whereabouts_type="camp",
                    note=camp["name"],
                )
            return redirect(f"{reverse('detailed_camp_detail')}?{urlencode({'camp': camp_key})}")

        participant_type = (request.POST.get("participant_type") or "").strip()
        try:
            participant_id = _parse_int(request.POST.get("participant_id"))
        except (TypeError, ValueError):
            participant_id = None
        participant = next(
            (
                item for item in camp["participants"]
                if item["person_type"] == participant_type and item["person"].id == participant_id
            ),
            None,
        )
        if not participant:
            return HttpResponse("Participant not found", status=404)

        can_edit = _can_edit_detailed_camp_participant(
            request, participant, athlete, is_athlete_user,
        )
        if not can_edit:
            return HttpResponse("Forbidden", status=403)

        if request.POST.get("action") == "delete_participant":
            if is_athlete_user:
                return HttpResponse("Forbidden", status=403)
            YearPlannerWhereabout.objects.filter(id__in=participant["range_ids"]).delete()
            return redirect(f"{reverse('detailed_camp_detail')}?{urlencode({'camp': camp_key})}")

        try:
            arrival_date = _parse_iso_date(request.POST.get("arrival_date"))
            departure_date = _parse_iso_date(request.POST.get("departure_date"))
        except (TypeError, ValueError):
            arrival_date = departure_date = None
        if not arrival_date or not departure_date or departure_date < arrival_date:
            return render(request, "core/detailed_camp_detail.html", _detailed_camp_detail_context(camp, request, "Arrival and departure dates are required, with departure on or after arrival.", can_rename_camp=can_rename_camp), status=400)

        def optional_time(field_name):
            value = (request.POST.get(field_name) or "").strip()
            return parse_time(value) if value else None

        arrival_flight_time = optional_time("arrival_flight_time")
        departure_flight_time = optional_time("departure_flight_time")
        if ((request.POST.get("arrival_flight_time") or "").strip() and not arrival_flight_time) or (
            (request.POST.get("departure_flight_time") or "").strip() and not departure_flight_time
        ):
            return render(request, "core/detailed_camp_detail.html", _detailed_camp_detail_context(camp, request, "Flight times must be valid times.", can_rename_camp=can_rename_camp), status=400)

        YearPlannerWhereabout.objects.filter(id__in=participant["range_ids"]).update(
            start_date=arrival_date,
            end_date=departure_date,
            arrival_flight_number=(request.POST.get("arrival_flight_number") or "").strip()[:40],
            arrival_flight_time=arrival_flight_time,
            departure_flight_number=(request.POST.get("departure_flight_number") or "").strip()[:40],
            departure_flight_time=departure_flight_time,
            transport_airport_to_camp=(request.POST.get("transport_airport_to_camp") or "").strip()[:160],
            transport_camp_to_airport=(request.POST.get("transport_camp_to_airport") or "").strip()[:160],
            accommodation=(request.POST.get("accommodation") or "").strip()[:160],
            camp_comments=(request.POST.get("camp_comments") or "").strip()[:2000],
        )
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": True})
        return redirect(f"{reverse('detailed_camp_detail')}?{urlencode({'camp': camp_key, 'saved': '1'})}")

    for participant in camp["participants"]:
        participant["can_edit"] = _can_edit_detailed_camp_participant(
            request, participant, athlete, is_athlete_user,
        )
    context = _detailed_camp_detail_context(
        camp, request, saved=request.GET.get("saved") == "1", can_rename_camp=can_rename_camp,
    )
    context["is_athlete_user"] = is_athlete_user
    return render(request, "core/detailed_camp_detail.html", context)


def _can_edit_detailed_camp_participant(request, participant, athlete=None, is_athlete_user=False):
    if participant["person_type"] == "Coach":
        return participant["person"].id == request.user.id or CoachAccess.objects.filter(
            owner=participant["person"], grantee=request.user, can_edit=True,
        ).exists()
    if is_athlete_user:
        return participant["person"].id == athlete.id
    return participant["owner_id"] == request.user.id or CoachAccess.objects.filter(
        owner_id=participant["owner_id"],
        grantee=request.user,
        can_edit=True,
    ).exists()


def _detailed_camp_detail_context(camp, request, error="", saved=False, can_rename_camp=False):
    existing_athlete_ids = {
        item["person"].id for item in camp["participants"] if item["person_type"] == "Athlete"
    }
    existing_coach_ids = {
        item["person"].id for item in camp["participants"] if item["person_type"] == "Coach"
    }
    owner = _active_coach_user(request)
    return {
        "camp": camp,
        "saved": saved,
        "error": error,
        "can_rename_camp": can_rename_camp,
        "can_add_athletes": owner.id == request.user.id or CoachAccess.objects.filter(
            owner=owner, grantee=request.user, can_edit=True,
        ).exists(),
        "available_athletes": Athlete.objects.filter(owner=owner).exclude(
            id__in=existing_athlete_ids,
        ).order_by("name"),
        "available_coaches": get_user_model().objects.filter(
            id__in=_coach_view_owner_ids(request.user),
        ).exclude(id__in=existing_coach_ids).order_by("username"),
    }


# -----------------------------
# Plans CRUD
# -----------------------------


def _exclude_flex_planner_plans(qs):
    return qs.exclude(name__startswith="Flex Planner").exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS)


def _exclude_non_legacy_plans(qs):
    return _exclude_flex_planner_plans(qs).exclude(plan_kind=TrainingPlan.PLAN_KIND_TRAINER)


@login_required
@require_GET
def coach_plans_view(request):
    sort = request.GET.get("sort", "name")
    if sort == "start":
        qs = TrainingPlan.objects.order_by("start_date")
    elif sort == "end":
        qs = TrainingPlan.objects.order_by("end_date")
    else:
        qs = TrainingPlan.objects.order_by(Lower("name"))

    plans = _exclude_non_legacy_plans(_filter_owned(qs, request))
    return render(request, "core/coach_plans.html", {"plans": plans})


@login_required
@require_http_methods(["GET", "POST"])
def coach_plan_create_view(request):
    errors = []
    form = {
        "name": "",
        "start_date": "",
        "end_date": "",
        "week_phases_enabled": True,
        "copy_source_plan_id": "",
        "is_private": False,
    }
    source_sort = request.GET.get("sort", "name")
    if source_sort == "start":
        qs = TrainingPlan.objects.order_by("start_date")
    elif source_sort == "end":
        qs = TrainingPlan.objects.order_by("end_date")
    else:
        qs = TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name")

    plans = _exclude_non_legacy_plans(_filter_owned(qs, request))

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["start_date"] = (request.POST.get("start_date") or "").strip()
        form["end_date"] = (request.POST.get("end_date") or "").strip()
        form["copy_source_plan_id"] = (request.POST.get("copy_source_plan_id") or "").strip()

        # ✅ NEW: plan setting
        form["week_phases_enabled"] = (request.POST.get("week_phases_enabled") == "on")
        form["is_private"] = (request.POST.get("is_private") == "on")

        if not form["name"]:
            errors.append("Name is required.")

        try:
            start_d = _parse_iso_date(form["start_date"])
        except ValueError:
            start_d = None
            errors.append("Start date is invalid (use YYYY-MM-DD).")

        try:
            end_d = _parse_iso_date(form["end_date"])
        except ValueError:
            end_d = None
            errors.append("End date is invalid (use YYYY-MM-DD).")

        if (start_d and not end_d) or (end_d and not start_d):
            errors.append("Enter either both dates or neither date (start + end).")

        if start_d and end_d and start_d > end_d:
            errors.append("Startdatum mag niet na einddatum liggen.")

        source_plan = None
        if form["copy_source_plan_id"]:
            try:
                source_plan_id = int(form["copy_source_plan_id"])
            except ValueError:
                source_plan_id = None
                errors.append("Source plan is invalid.")
            if source_plan_id is not None:
                source_plan = _exclude_non_legacy_plans(_filter_owned(TrainingPlan.objects.all(), request)).filter(id=source_plan_id).first()
                if not source_plan:
                    errors.append("Source plan was not found.")
                elif not start_d or not end_d or not source_plan.start_date or not source_plan.end_date:
                    errors.append("Copying a plan is only possible when both the new plan and the source plan have a start and end date.")

        if not errors:
            new_plan = TrainingPlan.objects.create(
                owner=_active_coach_user(request),
                name=form["name"],
                start_date=start_d,
                end_date=end_d,
                week_phases_enabled=form["week_phases_enabled"],
                is_private=form["is_private"],
            )
            if source_plan:
                _copy_plan_contents(source_plan, new_plan)
            return redirect("coach_plans")

    return render(
        request,
        "core/coach_plan_form.html",
        {"mode": "create", "plan": None, "form": form, "errors": errors, "source_plans": plans},
    )


@login_required
@require_http_methods(["GET", "POST"])
def coach_plan_edit_view(request, plan_id: int):
    plan = get_object_or_404(_exclude_non_legacy_plans(_filter_owned(TrainingPlan.objects.all(), request)), id=plan_id)

    errors = []
    form = {
        "name": plan.name or "",
        "start_date": plan.start_date.isoformat() if plan.start_date else "",
        "end_date": plan.end_date.isoformat() if plan.end_date else "",
        # ✅ NEW: plan setting (prefill)
        "week_phases_enabled": getattr(plan, "week_phases_enabled", True),
        "is_private": getattr(plan, "is_private", False),
    }

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["start_date"] = (request.POST.get("start_date") or "").strip()
        form["end_date"] = (request.POST.get("end_date") or "").strip()

        # ✅ NEW: plan setting
        form["week_phases_enabled"] = (request.POST.get("week_phases_enabled") == "on")
        form["is_private"] = (request.POST.get("is_private") == "on")

        if not form["name"]:
            errors.append("Name is required.")

        try:
            start_d = _parse_iso_date(form["start_date"])
        except ValueError:
            start_d = None
            errors.append("Start date is invalid (use YYYY-MM-DD).")

        try:
            end_d = _parse_iso_date(form["end_date"])
        except ValueError:
            end_d = None
            errors.append("End date is invalid (use YYYY-MM-DD).")

        if (start_d and not end_d) or (end_d and not start_d):
            errors.append("Enter either both dates or neither date (start + end).")

        if start_d and end_d and start_d > end_d:
            errors.append("Startdatum mag niet na einddatum liggen.")

        if not errors:
            plan.name = form["name"]
            plan.start_date = start_d
            plan.end_date = end_d

            # ✅ NEW: plan setting save
            plan.week_phases_enabled = form["week_phases_enabled"]
            plan.is_private = form["is_private"]

            plan.save()
            return redirect("coach_plans")

    return render(
        request,
        "core/coach_plan_form.html",
        {"mode": "edit", "plan": plan, "form": form, "errors": errors},
    )



# -----------------------------
# Plans DELETE
# -----------------------------
@login_required
@require_http_methods(["POST"])
def coach_plan_delete_view(request, plan_id: int):
    plan = get_object_or_404(_exclude_non_legacy_plans(_filter_owned(TrainingPlan.objects.all(), request)), id=plan_id)

    if plan.targeted_athlete_ids():
        return HttpResponse(
            f'<script>alert("Pls remove athletes from plan first."); window.location.href = "{reverse("coach_plans")}";</script>'
        )

    plan.delete()
    return redirect("coach_plans")

# -----------------------------
# Athletes CRUD (zones)
# -----------------------------
@login_required
@require_GET
def coach_athletes_view(request):
    athlete = _filter_owned(Athlete.objects.order_by(Lower("name"), "id"), request).first()
    if not athlete:
        return redirect("coach_athlete_create")
    return redirect("coach_athlete_edit", athlete_id=athlete.id)


@login_required
@require_http_methods(["GET", "POST"])
def coach_athlete_create_view(request):
    active_coach = _active_coach_user(request)
    coach_pause_mode = (
        CoachSettings.objects.filter(user=active_coach).values_list("pause_mode", flat=True).first()
        or CoachSettings.PAUSE_MODE_ALWAYS_STATIC
    )
    unit = "pace"
    unit_label = zone_unit_label(unit)

    errors = []
    zones_form = zones_form_from_speeds(unit, dict(DEFAULT_ZONE_SPEED_MPS))

    form = {
        "name": "",
        "birth_year": "",
        "gender": "",
        "vdot": "",
        "zone_method": "manual",
        "pr_600": "",
        "pr_800": "",
        "pr_1000": "",
        "pr_1500": "",
        "pr_3000": "",
        "pr_5000": "",
        "pr_10000": "",
        "tm": "",
        "thm": "",
        "t4": "",
        "target_pr_600": "",
        "target_pr_800": "",
        "target_pr_1000": "",
        "target_pr_1500": "",
        "target_pr_3000": "",
        "target_pr_5000": "",
        "target_pr_10000": "",
        "target_tm": "",
        "target_thm": "",
        "target_t4": "",
        "is_private": False,
        "view_weeks_ahead": 2,
        "training_reports_enabled": True,
        "see_session_km": True,
        "see_desired_improvement_points": False,
        "pause_mode": coach_pause_mode,
        "week_report_enabled": False,
        "daily_vitals_enabled": False,
        "year_planner_training_enabled": False,
        "year_planner_whereabouts_enabled": False,
        "diary_segment_reordering_enabled": False,
        "extended_edit_rights": False,
        "can_change_base_planning": False,
        "auto_wucd_enabled": False,
        "auto_wu_m": 0,
        "auto_cd_m": 0,
        "cycling_ftp": "",
        "alternative_hr_correction": 10,
        "z0_hr": "",
        "split_z0_z1": False,
        "z1_hr": "",
        "z2_hr": "",
        "z3_hr": "",
        "z4_hr": "",
        "z5_hr": "",
        "lactate_lt1": "",
        "lactate_lt2": "",
        "zone_input_unit": unit,
        "zone_input_unit_label": unit_label,
        **zones_form,
    }

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["birth_year"] = (request.POST.get("birth_year") or "").strip()
        form["gender"] = (request.POST.get("gender") or "").strip()
        form["vdot"] = (request.POST.get("vdot") or "").strip()
        form["zone_method"] = (request.POST.get("zone_method") or "").strip() or "manual"
        form["pr_600"] = (request.POST.get("pr_600") or "").strip()
        form["pr_800"] = (request.POST.get("pr_800") or "").strip()
        form["pr_1000"] = (request.POST.get("pr_1000") or "").strip()
        form["pr_1500"] = (request.POST.get("pr_1500") or "").strip()
        form["pr_3000"] = (request.POST.get("pr_3000") or "").strip()
        form["pr_5000"] = (request.POST.get("pr_5000") or "").strip()
        form["pr_10000"] = (request.POST.get("pr_10000") or "").strip()
        form["tm"] = (request.POST.get("tm") or "").strip()
        form["thm"] = (request.POST.get("thm") or "").strip()
        form["t4"] = (request.POST.get("t4") or "").strip()
        form["target_pr_600"] = (request.POST.get("target_pr_600") or "").strip()
        form["target_pr_800"] = (request.POST.get("target_pr_800") or "").strip()
        form["target_pr_1000"] = (request.POST.get("target_pr_1000") or "").strip()
        form["target_pr_1500"] = (request.POST.get("target_pr_1500") or "").strip()
        form["target_pr_3000"] = (request.POST.get("target_pr_3000") or "").strip()
        form["target_pr_5000"] = (request.POST.get("target_pr_5000") or "").strip()
        form["target_pr_10000"] = (request.POST.get("target_pr_10000") or "").strip()
        form["target_tm"] = (request.POST.get("target_tm") or "").strip()
        form["target_thm"] = (request.POST.get("target_thm") or "").strip()
        form["target_t4"] = (request.POST.get("target_t4") or "").strip()
        form["is_private"] = (request.POST.get("is_private") == "on")
        form["view_weeks_ahead"] = (request.POST.get("view_weeks_ahead") or "2").strip()
        form["training_reports_enabled"] = (request.POST.get("training_reports_enabled") == "on")
        form["week_report_enabled"] = (request.POST.get("week_report_enabled") == "on")
        form["daily_vitals_enabled"] = (request.POST.get("daily_vitals_enabled") == "on")
        form["year_planner_training_enabled"] = (request.POST.get("year_planner_training_enabled") == "on")
        form["year_planner_whereabouts_enabled"] = (request.POST.get("year_planner_whereabouts_enabled") == "on")
        form["diary_segment_reordering_enabled"] = request.POST.get("diary_segment_reordering_enabled") == "on"
        form["extended_edit_rights"] = (request.POST.get("extended_edit_rights") == "on")
        form["can_change_base_planning"] = (request.POST.get("can_change_base_planning") == "on")
        form["auto_wucd_enabled"] = (request.POST.get("auto_wucd_enabled") == "on")
        form["auto_wu_m"] = (request.POST.get("auto_wu_m") or "0").strip()
        form["auto_cd_m"] = (request.POST.get("auto_cd_m") or "0").strip()
        cycling_ftp = _cycling_ftp(request.POST, form, errors)
        form["alternative_hr_correction"] = (request.POST.get("alternative_hr_correction") or "10").strip()
        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_hr"] = (request.POST.get(f"z{z}_hr") or "").strip()
        form["lactate_lt1"] = (request.POST.get("lactate_lt1") or "").strip()[:80]
        form["lactate_lt2"] = (request.POST.get("lactate_lt2") or "").strip()[:80]

        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_pace"] = (request.POST.get(f"z{z}_pace") or "").strip()

        if not form["name"]:
            errors.append("Name is required.")

        try:
            birth_year = _parse_int(form["birth_year"])
        except ValueError:
            birth_year = None
            errors.append("Birth year is invalid (use a number).")
        if birth_year is None:
            errors.append("Birth year is required.")
        elif birth_year < 1900 or birth_year > 2100:
            errors.append("Birth year does not look valid.")

        gender = (form["gender"] or "").strip().upper()
        if gender not in ("M", "V", "X"):
            errors.append("Gender is required and must be M, V, or X.")

        try:
            vdot = _parse_float(form["vdot"])
            if vdot is not None and vdot < 0:
                errors.append("VDOT kan niet negatief zijn.")
        except ValueError:
            vdot = None
            errors.append("VDOT is invalid (use a number).")

        try:
            view_weeks_ahead = int(form["view_weeks_ahead"])
            if view_weeks_ahead < 0:
                errors.append("Weeks ahead cannot be negative.")
        except ValueError:
            view_weeks_ahead = 2
            errors.append("Weeks ahead is invalid (use a number).")

        auto_wu_m = _clean_non_negative_int(form["auto_wu_m"])
        auto_cd_m = _clean_non_negative_int(form["auto_cd_m"])
        try:
            alternative_hr_correction = int(form["alternative_hr_correction"])
            if alternative_hr_correction < 0:
                raise ValueError
        except (TypeError, ValueError):
            alternative_hr_correction = 10
            errors.append("Alternative HR correction must be 0 or higher.")

        zone_hr_bpm = {}
        for z in ("0", "1", "2", "3", "4", "5"):
            raw_hr = (form[f"z{z}_hr"] or "").strip()
            if raw_hr:
                zone_hr_bpm[z] = raw_hr
        if "0" not in zone_hr_bpm and z0_hr_limit(zone_hr_bpm):
            zone_hr_bpm["0"] = z0_hr_limit(zone_hr_bpm)

        try:
            pr_600_s = _parse_pr_time_to_seconds(form["pr_600"]) if form["pr_600"] else None
        except ValueError:
            pr_600_s = None
            errors.append("T600 invalid format.")

        try:
            pr_800_s = _parse_pr_time_to_seconds(form["pr_800"]) if form["pr_800"] else None
        except ValueError:
            pr_800_s = None
            errors.append("T800 invalid format.")

        try:
            pr_1000_s = _parse_pr_time_to_seconds(form["pr_1000"]) if form["pr_1000"] else None
        except ValueError:
            pr_1000_s = None
            errors.append("T1000 invalid format.")

        try:
            pr_1500_s = _parse_pr_time_to_seconds(form["pr_1500"]) if form["pr_1500"] else None
        except ValueError:
            pr_1500_s = None
            errors.append("T1500 invalid format.")

        try:
            pr_3000_s = _parse_pr_time_to_seconds(form["pr_3000"]) if form["pr_3000"] else None
        except ValueError:
            pr_3000_s = None
            errors.append("T3000 invalid format.")

        try:
            pr_5000_s = _parse_pr_time_to_seconds(form["pr_5000"]) if form["pr_5000"] else None
        except ValueError:
            pr_5000_s = None
            errors.append("T5000 invalid format.")

        try:
            pr_10000_s = _parse_pr_time_to_seconds(form["pr_10000"]) if form["pr_10000"] else None
        except ValueError:
            pr_10000_s = None
            errors.append("T10000 invalid format.")

        try:
            tm_s = _parse_pr_time_to_seconds(form["tm"]) if form["tm"] else None
        except ValueError:
            tm_s = None
            errors.append("TM invalid format.")

        try:
            thm_s = _parse_pr_time_to_seconds(form["thm"]) if form["thm"] else None
        except ValueError:
            thm_s = None
            errors.append("THM invalid format.")

        try:
            t4_s = _parse_pr_time_to_seconds(form["t4"]) if form["t4"] else None
        except ValueError:
            t4_s = None
            errors.append("T4 invalid format.")

        target_pr_600_s, target_pr_800_s, target_pr_1000_s = None, None, None
        target_pr_1500_s, target_pr_3000_s = None, None
        target_pr_5000_s, target_pr_10000_s, target_tm_s = None, None, None
        target_thm_s, target_t4_s = None, None
        for key, label in (
            ("target_pr_600", "Goal T600"),
            ("target_pr_800", "Goal T800"),
            ("target_pr_1000", "Goal T1000"),
            ("target_pr_1500", "Goal T1500"),
            ("target_pr_3000", "Goal T3000"),
            ("target_pr_5000", "Goal T5000"),
            ("target_pr_10000", "Goal T10000"),
            ("target_tm", "Goal TM"),
            ("target_thm", "Goal THM"),
            ("target_t4", "Goal T4"),
        ):
            try:
                value = _parse_pr_time_to_seconds(form[key]) if form[key] else None
            except ValueError:
                value = None
                errors.append(f"{label} invalid format.")
            if key == "target_pr_600":
                target_pr_600_s = value
            elif key == "target_pr_800":
                target_pr_800_s = value
            elif key == "target_pr_1000":
                target_pr_1000_s = value
            elif key == "target_pr_1500":
                target_pr_1500_s = value
            elif key == "target_pr_3000":
                target_pr_3000_s = value
            elif key == "target_pr_5000":
                target_pr_5000_s = value
            elif key == "target_pr_10000":
                target_pr_10000_s = value
            elif key == "target_tm":
                target_tm_s = value
            elif key == "target_thm":
                target_thm_s = value
            elif key == "target_t4":
                target_t4_s = value

        if form["zone_method"] != "manual":
            errors.append("Zone method is not supported yet. Choose 'manual' for now.")

        zone_speed_mps, z_errors, normalized_input, other_under = parse_manual_zones_required(
            request.POST, unit=unit
        )
        errors.extend(z_errors)

        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_pace"] = normalized_input.get(z, form[f"z{z}_pace"])
            form[f"z{z}_other"] = other_under.get(z, form.get(f"z{z}_other", "—"))

        if not errors:
            created_athlete = Athlete.objects.create(
                owner=active_coach,
                name=form["name"],
                birth_year=int(birth_year),
                gender=gender,
                vdot=vdot,
                zone_method=form["zone_method"],
                zone_speed_mps=zone_speed_mps,
                zone_hr_bpm=zone_hr_bpm,
                split_z0_z1=bool(request.POST.get("split_z0_z1")),
                lactate_lt1=form["lactate_lt1"],
                lactate_lt2=form["lactate_lt2"],
                view_weeks_ahead=view_weeks_ahead,
                training_reports_enabled=form["training_reports_enabled"],
                see_session_km=True,
                see_desired_improvement_points=False,
                week_report_enabled=form["week_report_enabled"],
                daily_vitals_enabled=form["daily_vitals_enabled"],
                year_planner_training_enabled=form["year_planner_training_enabled"],
                year_planner_whereabouts_enabled=form["year_planner_whereabouts_enabled"],
                diary_segment_reordering_enabled=form["diary_segment_reordering_enabled"],
                extended_edit_rights=form["extended_edit_rights"],
                can_change_base_planning=form["can_change_base_planning"],
                auto_wucd_enabled=form["auto_wucd_enabled"],
                auto_wu_m=auto_wu_m,
                auto_cd_m=auto_cd_m,
                cycling_ftp=cycling_ftp,
                alternative_hr_correction=alternative_hr_correction,
                pr_600_s=pr_600_s,
                pr_800_s=pr_800_s,
                pr_1000_s=pr_1000_s,
                pr_1500_s=pr_1500_s,
                pr_3000_s=pr_3000_s,
                pr_5000_s=pr_5000_s,
                pr_10000_s=pr_10000_s,
                pr_tm_s=tm_s,
                pr_thm_s=thm_s,
                pr_400_s=t4_s,
                target_pr_600_s=target_pr_600_s,
                target_pr_800_s=target_pr_800_s,
                target_pr_1000_s=target_pr_1000_s,
                target_pr_1500_s=target_pr_1500_s,
                target_pr_3000_s=target_pr_3000_s,
                target_pr_5000_s=target_pr_5000_s,
                target_pr_10000_s=target_pr_10000_s,
                target_pr_tm_s=target_tm_s,
                target_pr_thm_s=target_thm_s,
                target_pr_400_s=target_t4_s,
                is_private=form["is_private"],
            )
            return redirect("coach_athlete_edit", athlete_id=created_athlete.id)

    return render(
        request,
        "core/coach_athlete_form.html",
        {
            "mode": "create",
            "athlete": None,
            "form": form,
            "errors": errors,
            "pause_mode_choices": CoachSettings.PAUSE_MODE_CHOICES,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def coach_athlete_edit_view(request, athlete_id: int, self_view: bool = False):
    if self_view:
        athlete = _athlete_for_user(request.user)
        if not athlete:
            return HttpResponse("No athlete profile is linked to this account.", status=404)
        if athlete.id != athlete_id:
            return HttpResponse("Forbidden", status=403)
    else:
        athlete = get_object_or_404(_filter_owned(Athlete.objects.all(), request), id=athlete_id)
    if self_view and request.method == "POST" and request.POST.get("meeting_action"):
        action = request.POST.get("meeting_action")
        if action == "request" and not athlete.meeting_requested_at:
            athlete.meeting_requested_at = timezone.now()
            athlete.save(update_fields=["meeting_requested_at"])
        elif action == "cancel" and athlete.meeting_requested_at:
            athlete.meeting_requested_at = None
            athlete.save(update_fields=["meeting_requested_at"])
        return redirect(f"{reverse('athlete_settings')}?tab=general")
    unit = "pace"
    unit_label = zone_unit_label(unit)
    coach_pause_mode = (
        CoachSettings.objects.filter(user_id=athlete.owner_id).values_list("pause_mode", flat=True).first()
        or CoachSettings.PAUSE_MODE_ALWAYS_STATIC
    )
    effective_pause_mode = getattr(athlete, "pause_mode", None) or coach_pause_mode

    speeds = athlete.get_zone_speed_mps()
    zones_form = zones_form_from_speeds(unit, speeds)

    errors = []
    saved_notice = "Opgeslagen." if request.GET.get("saved") == "1" else None
    active_tab = (request.POST.get("active_tab") or request.GET.get("tab") or "general").strip()
    allowed_tabs = {"general", "zones", "base-planning", "ideal-week"}
    if active_tab not in allowed_tabs:
        active_tab = "general"

    form = {
        "name": athlete.name or "",
        "birth_year": str(athlete.birth_year) if athlete.birth_year else "",
        "gender": athlete.gender or "",
        "vdot": (str(athlete.vdot) if athlete.vdot is not None else ""),
        "zone_method": getattr(athlete, "zone_method", "manual") or "manual",
        "pr_600": _format_pr_seconds(getattr(athlete, "pr_600_s", None)),
        "pr_800": _format_pr_seconds(getattr(athlete, "pr_800_s", None)),
        "pr_1000": _format_pr_seconds(getattr(athlete, "pr_1000_s", None)),
        "pr_1500": _format_pr_seconds(getattr(athlete, "pr_1500_s", None)),
        "pr_3000": _format_pr_seconds(getattr(athlete, "pr_3000_s", None)),
        "pr_5000": _format_pr_seconds(getattr(athlete, "pr_5000_s", None)),
        "pr_10000": _format_pr_seconds(getattr(athlete, "pr_10000_s", None)),
        "tm": _format_pr_seconds(getattr(athlete, "pr_tm_s", None)),
        "thm": _format_pr_seconds(getattr(athlete, "pr_thm_s", None)),
        "t4": _format_pr_seconds(getattr(athlete, "pr_400_s", None)),
        "target_pr_600": _format_pr_seconds(getattr(athlete, "target_pr_600_s", None)),
        "target_pr_800": _format_pr_seconds(getattr(athlete, "target_pr_800_s", None)),
        "target_pr_1000": _format_pr_seconds(getattr(athlete, "target_pr_1000_s", None)),
        "target_pr_1500": _format_pr_seconds(getattr(athlete, "target_pr_1500_s", None)),
        "target_pr_3000": _format_pr_seconds(getattr(athlete, "target_pr_3000_s", None)),
        "target_pr_5000": _format_pr_seconds(getattr(athlete, "target_pr_5000_s", None)),
        "target_pr_10000": _format_pr_seconds(getattr(athlete, "target_pr_10000_s", None)),
        "target_tm": _format_pr_seconds(getattr(athlete, "target_pr_tm_s", None)),
        "target_thm": _format_pr_seconds(getattr(athlete, "target_pr_thm_s", None)),
        "target_t4": _format_pr_seconds(getattr(athlete, "target_pr_400_s", None)),
        "is_private": getattr(athlete, "is_private", False),
        "view_weeks_ahead": getattr(athlete, "view_weeks_ahead", 2),
        "training_reports_enabled": getattr(athlete, "training_reports_enabled", True),
        "start_on_ayc": getattr(athlete, "start_on_ayc", False),
        "see_session_km": getattr(athlete, "see_session_km", True),
        "see_session_zones": getattr(athlete, "see_session_zones", True),
        "see_whole_training_in_week": athlete.see_whole_training_in_week,
        "see_desired_improvement_points": getattr(athlete, "see_desired_improvement_points", False),
        "garmin_fit_upload_enabled": getattr(athlete, "garmin_fit_upload_enabled", False),
        "garmin_model_f_auto_match": athlete.garmin_model_f_auto_match,
        "garmin_connection_enabled": getattr(athlete, "garmin_connection_enabled", False),
        "oura_connection_enabled": getattr(athlete, "oura_connection_enabled", False),
        "oura_auto_import_enabled": getattr(athlete, "oura_auto_import_enabled", False),
        "polar_enabled": getattr(athlete, "polar_enabled", False),
        "coros_connection_enabled": athlete.coros_connection_enabled,
        "mysasy_connection_enabled": athlete.mysasy_connection_enabled,
        "mysasy_connected": hasattr(athlete, "mysasy_connection"),
        "coros_connected": hasattr(athlete, "coros_mcp_connection"),
        "coros_sync": getattr(athlete, "coros_mcp_connection", None),
        "pause_mode": effective_pause_mode,
        "week_report_enabled": getattr(athlete, "week_report_enabled", False),
        "daily_vitals_enabled": getattr(athlete, "daily_vitals_enabled", False),
        "year_planner_training_enabled": getattr(athlete, "year_planner_training_enabled", False),
        "year_planner_whereabouts_enabled": getattr(athlete, "year_planner_whereabouts_enabled", False),
        "diary_segment_reordering_enabled": athlete.diary_segment_reordering_enabled,
        "extended_edit_rights": getattr(athlete, "extended_edit_rights", False),
        "can_change_base_planning": getattr(athlete, "can_change_base_planning", False),
        "auto_wucd_enabled": getattr(athlete, "auto_wucd_enabled", False),
        "auto_wu_m": getattr(athlete, "auto_wu_m", 0),
        "auto_cd_m": getattr(athlete, "auto_cd_m", 0),
        "cycling_ftp": athlete.cycling_ftp or "",
        "alternative_hr_correction": getattr(athlete, "alternative_hr_correction", 10),
        "z0_hr": (athlete.zone_hr_bpm or {}).get("0", z0_hr_limit(athlete.zone_hr_bpm)),
        "split_z0_z1": athlete.split_z0_z1,
        "z1_hr": (getattr(athlete, "zone_hr_bpm", {}) or {}).get("1", ""),
        "z2_hr": (getattr(athlete, "zone_hr_bpm", {}) or {}).get("2", ""),
        "z3_hr": (getattr(athlete, "zone_hr_bpm", {}) or {}).get("3", ""),
        "z4_hr": (getattr(athlete, "zone_hr_bpm", {}) or {}).get("4", ""),
        "z5_hr": (getattr(athlete, "zone_hr_bpm", {}) or {}).get("5", ""),
        "lactate_lt1": getattr(athlete, "lactate_lt1", ""),
        "lactate_lt2": getattr(athlete, "lactate_lt2", ""),
        "zone_input_unit": unit,
        "zone_input_unit_label": unit_label,
        **zones_form,
    }

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["birth_year"] = (request.POST.get("birth_year") or "").strip()
        form["gender"] = (request.POST.get("gender") or "").strip()
        form["vdot"] = (request.POST.get("vdot") or "").strip()
        form["zone_method"] = (request.POST.get("zone_method") or "").strip() or "manual"
        form["pr_600"] = (request.POST.get("pr_600") or "").strip()
        form["pr_800"] = (request.POST.get("pr_800") or "").strip()
        form["pr_1000"] = (request.POST.get("pr_1000") or "").strip()
        form["pr_1500"] = (request.POST.get("pr_1500") or "").strip()
        form["pr_3000"] = (request.POST.get("pr_3000") or "").strip()
        form["pr_5000"] = (request.POST.get("pr_5000") or "").strip()
        form["pr_10000"] = (request.POST.get("pr_10000") or "").strip()
        form["tm"] = (request.POST.get("tm") or "").strip()
        form["thm"] = (request.POST.get("thm") or "").strip()
        form["t4"] = (request.POST.get("t4") or "").strip()
        form["target_pr_600"] = (request.POST.get("target_pr_600") or "").strip()
        form["target_pr_800"] = (request.POST.get("target_pr_800") or "").strip()
        form["target_pr_1000"] = (request.POST.get("target_pr_1000") or "").strip()
        form["target_pr_1500"] = (request.POST.get("target_pr_1500") or "").strip()
        form["target_pr_3000"] = (request.POST.get("target_pr_3000") or "").strip()
        form["target_pr_5000"] = (request.POST.get("target_pr_5000") or "").strip()
        form["target_pr_10000"] = (request.POST.get("target_pr_10000") or "").strip()
        form["target_tm"] = (request.POST.get("target_tm") or "").strip()
        form["target_thm"] = (request.POST.get("target_thm") or "").strip()
        form["target_t4"] = (request.POST.get("target_t4") or "").strip()
        form["is_private"] = (request.POST.get("is_private") == "on")
        form["see_session_km"] = (request.POST.get("see_session_km") == "on")
        form["split_z0_z1"] = request.POST.get("split_z0_z1") == "on"
        form["see_session_zones"] = (request.POST.get("see_session_zones") == "on")
        form["see_whole_training_in_week"] = request.POST.get("see_whole_training_in_week") == "on"
        form["start_on_ayc"] = (request.POST.get("start_on_ayc") == "on")
        form["oura_auto_import_enabled"] = request.POST.get("oura_auto_import_enabled") == "on"
        if self_view:
            form["see_desired_improvement_points"] = getattr(athlete, "see_desired_improvement_points", False)
        else:
            form["see_desired_improvement_points"] = (request.POST.get("see_desired_improvement_points") == "on")
        if self_view:
            form["garmin_fit_upload_enabled"] = getattr(athlete, "garmin_fit_upload_enabled", False)
        else:
            form["garmin_fit_upload_enabled"] = (request.POST.get("garmin_fit_upload_enabled") == "on")
        form["garmin_model_f_auto_match"] = request.POST.get("garmin_model_f_auto_match") == "on"
        form["garmin_connection_enabled"] = athlete.garmin_connection_enabled if self_view else request.POST.get("garmin_connection_enabled") == "on"
        if self_view:
            form["oura_connection_enabled"] = getattr(athlete, "oura_connection_enabled", False)
        else:
            form["oura_connection_enabled"] = (request.POST.get("oura_connection_enabled") == "on")
        if self_view:
            form["polar_enabled"] = getattr(athlete, "polar_enabled", False)
        else:
            form["polar_enabled"] = (request.POST.get("polar_enabled") == "on")
        form["coros_connection_enabled"] = athlete.coros_connection_enabled if self_view else request.POST.get("coros_connection_enabled") == "on"
        form["mysasy_connection_enabled"] = athlete.mysasy_connection_enabled if self_view else request.POST.get("mysasy_connection_enabled") == "on"
        if self_view:
            form["pause_mode"] = effective_pause_mode
        else:
            posted_pause_mode = (request.POST.get("pause_mode") or "").strip()
            form["pause_mode"] = posted_pause_mode if posted_pause_mode in dict(CoachSettings.PAUSE_MODE_CHOICES) else effective_pause_mode
        if self_view:
            form["view_weeks_ahead"] = str(getattr(athlete, "view_weeks_ahead", 2))
            form["training_reports_enabled"] = getattr(athlete, "training_reports_enabled", True)
            form["week_report_enabled"] = getattr(athlete, "week_report_enabled", False)
            form["daily_vitals_enabled"] = getattr(athlete, "daily_vitals_enabled", False)
            form["year_planner_training_enabled"] = getattr(athlete, "year_planner_training_enabled", False)
            form["year_planner_whereabouts_enabled"] = getattr(athlete, "year_planner_whereabouts_enabled", False)
            form["diary_segment_reordering_enabled"] = athlete.diary_segment_reordering_enabled
            form["extended_edit_rights"] = getattr(athlete, "extended_edit_rights", False)
            form["can_change_base_planning"] = getattr(athlete, "can_change_base_planning", False)
        else:
            form["view_weeks_ahead"] = (request.POST.get("view_weeks_ahead") or "2").strip()
            form["training_reports_enabled"] = (request.POST.get("training_reports_enabled") == "on")
            form["week_report_enabled"] = (request.POST.get("week_report_enabled") == "on")
            form["daily_vitals_enabled"] = (request.POST.get("daily_vitals_enabled") == "on")
            form["year_planner_training_enabled"] = (request.POST.get("year_planner_training_enabled") == "on")
            form["year_planner_whereabouts_enabled"] = (request.POST.get("year_planner_whereabouts_enabled") == "on")
            form["diary_segment_reordering_enabled"] = request.POST.get("diary_segment_reordering_enabled") == "on"
            form["extended_edit_rights"] = (request.POST.get("extended_edit_rights") == "on")
            form["can_change_base_planning"] = (request.POST.get("can_change_base_planning") == "on")
        form["auto_wucd_enabled"] = (request.POST.get("auto_wucd_enabled") == "on")
        form["auto_wu_m"] = (request.POST.get("auto_wu_m") or "0").strip()
        form["auto_cd_m"] = (request.POST.get("auto_cd_m") or "0").strip()
        cycling_ftp = _cycling_ftp(request.POST, form, errors)
        form["alternative_hr_correction"] = (request.POST.get("alternative_hr_correction") or "10").strip()
        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_hr"] = (request.POST.get(f"z{z}_hr") or "").strip()
        form["lactate_lt1"] = (request.POST.get("lactate_lt1") or "").strip()[:80]
        form["lactate_lt2"] = (request.POST.get("lactate_lt2") or "").strip()[:80]

        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_pace"] = (request.POST.get(f"z{z}_pace") or "").strip()

        if not form["name"]:
            errors.append("Name is required.")

        try:
            birth_year = _parse_int(form["birth_year"])
        except ValueError:
            birth_year = None
            errors.append("Birth year is invalid (use a number).")
        if birth_year is None:
            errors.append("Birth year is required.")
        elif birth_year < 1900 or birth_year > 2100:
            errors.append("Birth year does not look valid.")

        gender = (form["gender"] or "").strip().upper()
        if gender not in ("M", "V", "X"):
            errors.append("Gender is required and must be M, V, or X.")

        try:
            vdot = _parse_float(form["vdot"])
            if vdot is not None and vdot < 0:
                errors.append("VDOT kan niet negatief zijn.")
        except ValueError:
            vdot = None
            errors.append("VDOT is invalid (use a number).")

        try:
            view_weeks_ahead = int(form["view_weeks_ahead"])
            if view_weeks_ahead < 0:
                errors.append("Weeks ahead cannot be negative.")
        except ValueError:
            view_weeks_ahead = 2
            errors.append("Weeks ahead is invalid (use a number).")

        auto_wu_m = _clean_non_negative_int(form["auto_wu_m"])
        auto_cd_m = _clean_non_negative_int(form["auto_cd_m"])
        try:
            alternative_hr_correction = int(form["alternative_hr_correction"])
            if alternative_hr_correction < 0:
                raise ValueError
        except (TypeError, ValueError):
            alternative_hr_correction = getattr(athlete, "alternative_hr_correction", 10)
            errors.append("Alternative HR correction must be 0 or higher.")

        zone_hr_bpm = {}
        for z in ("0", "1", "2", "3", "4", "5"):
            raw_hr = (form[f"z{z}_hr"] or "").strip()
            if raw_hr:
                zone_hr_bpm[z] = raw_hr
        if "0" not in zone_hr_bpm and z0_hr_limit(zone_hr_bpm):
            zone_hr_bpm["0"] = z0_hr_limit(zone_hr_bpm)

        try:
            pr_600_s = _parse_pr_time_to_seconds(form["pr_600"]) if form["pr_600"] else None
        except ValueError:
            pr_600_s = None
            errors.append("T600 invalid format.")

        try:
            pr_800_s = _parse_pr_time_to_seconds(form["pr_800"]) if form["pr_800"] else None
        except ValueError:
            pr_800_s = None
            errors.append("T800 invalid format.")

        try:
            pr_1000_s = _parse_pr_time_to_seconds(form["pr_1000"]) if form["pr_1000"] else None
        except ValueError:
            pr_1000_s = None
            errors.append("T1000 invalid format.")

        try:
            pr_1500_s = _parse_pr_time_to_seconds(form["pr_1500"]) if form["pr_1500"] else None
        except ValueError:
            pr_1500_s = None
            errors.append("T1500 invalid format.")

        try:
            pr_3000_s = _parse_pr_time_to_seconds(form["pr_3000"]) if form["pr_3000"] else None
        except ValueError:
            pr_3000_s = None
            errors.append("T3000 invalid format.")

        try:
            pr_5000_s = _parse_pr_time_to_seconds(form["pr_5000"]) if form["pr_5000"] else None
        except ValueError:
            pr_5000_s = None
            errors.append("T5000 invalid format.")

        try:
            pr_10000_s = _parse_pr_time_to_seconds(form["pr_10000"]) if form["pr_10000"] else None
        except ValueError:
            pr_10000_s = None
            errors.append("T10000 invalid format.")

        try:
            tm_s = _parse_pr_time_to_seconds(form["tm"]) if form["tm"] else None
        except ValueError:
            tm_s = None
            errors.append("TM invalid format.")

        try:
            thm_s = _parse_pr_time_to_seconds(form["thm"]) if form["thm"] else None
        except ValueError:
            thm_s = None
            errors.append("THM invalid format.")

        try:
            t4_s = _parse_pr_time_to_seconds(form["t4"]) if form["t4"] else None
        except ValueError:
            t4_s = None
            errors.append("T4 invalid format.")

        target_pr_600_s, target_pr_800_s, target_pr_1000_s = None, None, None
        target_pr_1500_s, target_pr_3000_s = None, None
        target_pr_5000_s, target_pr_10000_s, target_tm_s = None, None, None
        target_thm_s, target_t4_s = None, None
        for key, label in (
            ("target_pr_600", "Goal T600"),
            ("target_pr_800", "Goal T800"),
            ("target_pr_1000", "Goal T1000"),
            ("target_pr_1500", "Goal T1500"),
            ("target_pr_3000", "Goal T3000"),
            ("target_pr_5000", "Goal T5000"),
            ("target_pr_10000", "Goal T10000"),
            ("target_tm", "Goal TM"),
            ("target_thm", "Goal THM"),
            ("target_t4", "Goal T4"),
        ):
            try:
                value = _parse_pr_time_to_seconds(form[key]) if form[key] else None
            except ValueError:
                value = None
                errors.append(f"{label} invalid format.")
            if key == "target_pr_600":
                target_pr_600_s = value
            elif key == "target_pr_800":
                target_pr_800_s = value
            elif key == "target_pr_1000":
                target_pr_1000_s = value
            elif key == "target_pr_1500":
                target_pr_1500_s = value
            elif key == "target_pr_3000":
                target_pr_3000_s = value
            elif key == "target_pr_5000":
                target_pr_5000_s = value
            elif key == "target_pr_10000":
                target_pr_10000_s = value
            elif key == "target_tm":
                target_tm_s = value
            elif key == "target_thm":
                target_thm_s = value
            elif key == "target_t4":
                target_t4_s = value

        if form["zone_method"] != "manual":
            errors.append("Zone method is not supported yet. Choose 'manual' for now.")

        zone_speed_mps, z_errors, normalized_input, other_under = parse_manual_zones_required(
            request.POST, unit=unit
        )
        errors.extend(z_errors)

        for z in ("0", "1", "2", "3", "4", "5"):
            form[f"z{z}_pace"] = normalized_input.get(z, form[f"z{z}_pace"])
            form[f"z{z}_other"] = other_under.get(z, form.get(f"z{z}_other", "—"))

        if not errors:
            athlete.name = form["name"]
            athlete.birth_year = int(birth_year)
            athlete.gender = gender
            athlete.vdot = vdot
            athlete.zone_method = form["zone_method"]
            athlete.zone_speed_mps = zone_speed_mps
            athlete.zone_hr_bpm = zone_hr_bpm
            athlete.lactate_lt1 = form["lactate_lt1"]
            athlete.lactate_lt2 = form["lactate_lt2"]
            athlete.view_weeks_ahead = view_weeks_ahead
            athlete.training_reports_enabled = form["training_reports_enabled"]
            athlete.see_session_km = form["see_session_km"]
            athlete.split_z0_z1 = form["split_z0_z1"]
            athlete.see_session_zones = form["see_session_zones"]
            athlete.see_whole_training_in_week = form["see_whole_training_in_week"]
            athlete.start_on_ayc = form["start_on_ayc"]
            if athlete.oura_auto_import_enabled != form["oura_auto_import_enabled"]:
                athlete.oura_next_check_at = None
            athlete.oura_auto_import_enabled = form["oura_auto_import_enabled"]
            athlete.garmin_model_f_auto_match = form["garmin_model_f_auto_match"]
            if not self_view:
                athlete.see_desired_improvement_points = form["see_desired_improvement_points"]
            if not self_view:
                athlete.garmin_fit_upload_enabled = form["garmin_fit_upload_enabled"]
                if athlete.garmin_connection_enabled and not form["garmin_connection_enabled"]:
                    from core.views.garmin import revoke_connection
                    revoke_connection(athlete)
                    athlete.refresh_from_db(fields=["garmin_ai_withdrawn_at"])
                athlete.garmin_connection_enabled = form["garmin_connection_enabled"]
                previous_oura_enabled = bool(getattr(athlete, "oura_connection_enabled", False))
                athlete.oura_connection_enabled = form["oura_connection_enabled"]
                if previous_oura_enabled and not athlete.oura_connection_enabled:
                    from core.views.oura import revoke_oura_connection
                    revoke_oura_connection(athlete)
                athlete.polar_enabled = form["polar_enabled"]
                athlete.coros_connection_enabled = form["coros_connection_enabled"]
                athlete.mysasy_connection_enabled = form["mysasy_connection_enabled"]
                if not athlete.coros_connection_enabled:
                    from core.models import CorosMCPConnection
                    CorosMCPConnection.objects.filter(athlete=athlete).delete()
            if not self_view:
                # Keep a blank override following the coach. A different
                # choice is stored per athlete and takes precedence.
                if getattr(athlete, "pause_mode", None) is None and form["pause_mode"] == coach_pause_mode:
                    athlete.pause_mode = None
                else:
                    athlete.pause_mode = form["pause_mode"]
            athlete.week_report_enabled = form["week_report_enabled"]
            athlete.daily_vitals_enabled = form["daily_vitals_enabled"]
            athlete.year_planner_training_enabled = form["year_planner_training_enabled"]
            athlete.year_planner_whereabouts_enabled = form["year_planner_whereabouts_enabled"]
            athlete.diary_segment_reordering_enabled = form["diary_segment_reordering_enabled"]
            athlete.extended_edit_rights = form["extended_edit_rights"]
            athlete.can_change_base_planning = form["can_change_base_planning"]
            athlete.auto_wucd_enabled = form["auto_wucd_enabled"]
            athlete.auto_wu_m = auto_wu_m
            athlete.auto_cd_m = auto_cd_m
            athlete.cycling_ftp = cycling_ftp
            athlete.alternative_hr_correction = alternative_hr_correction
            athlete.pr_600_s = pr_600_s
            athlete.pr_800_s = pr_800_s
            athlete.pr_1000_s = pr_1000_s
            athlete.pr_1500_s = pr_1500_s
            athlete.pr_3000_s = pr_3000_s
            athlete.pr_5000_s = pr_5000_s
            athlete.pr_10000_s = pr_10000_s
            athlete.pr_tm_s = tm_s
            athlete.pr_thm_s = thm_s
            athlete.pr_400_s = t4_s
            athlete.target_pr_600_s = target_pr_600_s
            athlete.target_pr_800_s = target_pr_800_s
            athlete.target_pr_1000_s = target_pr_1000_s
            athlete.target_pr_1500_s = target_pr_1500_s
            athlete.target_pr_3000_s = target_pr_3000_s
            athlete.target_pr_5000_s = target_pr_5000_s
            athlete.target_pr_10000_s = target_pr_10000_s
            athlete.target_pr_tm_s = target_tm_s
            athlete.target_pr_thm_s = target_thm_s
            athlete.target_pr_400_s = target_t4_s
            athlete.is_private = form["is_private"]
            athlete.save()
            if not self_view and not athlete.mysasy_connection_enabled:
                from core.models import MySasyConnection, MySasyLinkAttempt
                MySasyConnection.objects.filter(athlete=athlete).delete()
                MySasyLinkAttempt.objects.filter(athlete=athlete).delete()

            target_url = reverse("athlete_settings") if self_view else reverse("coach_athlete_edit", args=[athlete.id])
            return redirect(f"{target_url}?tab={active_tab}&saved=1")

    previous_athlete = None
    next_athlete = None
    navigation_athletes = []
    if not self_view:
        navigation_athletes = list(
            _filter_owned(Athlete.objects.order_by(Lower("name"), "id"), request)
            .only("id", "name")
        )
        current_index = next(
            (index for index, item in enumerate(navigation_athletes) if item.id == athlete.id),
            None,
        )
        if current_index is not None:
            if current_index > 0:
                previous_athlete = navigation_athletes[current_index - 1]
            if current_index + 1 < len(navigation_athletes):
                next_athlete = navigation_athletes[current_index + 1]

    connection_keys = ("oura_auto_import_enabled",) if self_view else (
        "garmin_fit_upload_enabled",
        "garmin_connection_enabled",
        "oura_connection_enabled",
        "oura_auto_import_enabled",
        "polar_enabled",
        "coros_connection_enabled",
        "mysasy_connection_enabled",
    )
    connection_enabled_count = sum(bool(form.get(key)) for key in connection_keys)

    return render(
        request,
        "core/coach_athlete_form.html",
        {
            "mode": "edit",
            "athlete": athlete,
            "meeting_requested_at": athlete.meeting_requested_at,
            "form": form,
            "errors": errors,
            "saved_notice": saved_notice,
            "active_tab": active_tab,
            "self_view": self_view,
            "previous_athlete": previous_athlete,
            "next_athlete": next_athlete,
            "athlete_choices": navigation_athletes,
            "pause_mode_choices": CoachSettings.PAUSE_MODE_CHOICES,
            "connection_enabled_count": connection_enabled_count,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def athlete_settings_view(request):
    athlete = _athlete_for_user(request.user)
    if not athlete:
        return HttpResponse("No athlete profile is linked to this account.", status=404)
    return coach_athlete_edit_view(request, athlete.id, self_view=True)


@login_required
@require_http_methods(["POST"])
def dismiss_meeting_requests_view(request):
    coach = _active_coach_user(request)
    if not request.user.is_staff and not request.user.is_superuser and coach != request.user:
        return HttpResponseForbidden("Only the main coach can dismiss meeting requests.")
    latest_request = Athlete.objects.filter(
        owner=coach, meeting_requested_at__isnull=False
    ).order_by("-meeting_requested_at").values_list("meeting_requested_at", flat=True).first()
    if latest_request:
        settings, _ = CoachSettings.objects.get_or_create(user=coach)
        settings.meeting_requests_seen_at = latest_request
        settings.save(update_fields=["meeting_requests_seen_at"])
    return redirect("daily_overview_other")


@login_required
@require_http_methods(["POST"])
def coach_athlete_target_prs_view(request, athlete_id: int):
    if request.user.is_staff or request.user.is_superuser:
        athlete = get_object_or_404(_filter_owned(Athlete.objects.all(), request), id=athlete_id)
    else:
        athlete = _athlete_for_user(request.user)
        if not athlete or athlete.id != athlete_id:
            return HttpResponse("Forbidden", status=403)
    values, errors = _parse_optional_target_prs(request.POST)
    if errors:
        return JsonResponse({"ok": False, "errors": errors}, status=400)

    for field, value in values.items():
        setattr(athlete, field, value)
    athlete.save(update_fields=list(values.keys()))

    return JsonResponse({
        "ok": True,
        "values": {field: _format_pr_seconds(value) for field, value in values.items()},
    })


# -----------------------------
# Groups CRUD
# -----------------------------
@login_required
@require_GET
def coach_groups_view(request):
    groups = _filter_owned(Group.objects.prefetch_related("athletes").order_by("name"), request)
    return render(request, "core/coach_groups.html", {"groups": groups})


@login_required
@require_http_methods(["GET", "POST"])
def coach_group_create_view(request):
    active_coach = _active_coach_user(request)
    errors = []
    athletes_all = _filter_owned(Athlete.objects.order_by("name"), request)
    form = {"name": "", "athlete_ids": []}

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["athlete_ids"] = _clean_int_list(request.POST.getlist("athlete_ids"))

        if not form["name"]:
            errors.append("Group name is required.")

        if not errors:
            g = Group.objects.create(owner=active_coach, name=form["name"])
            g.athletes.set(_filter_owned(Athlete.objects.filter(id__in=form["athlete_ids"]), request))
            return redirect("coach_groups")

    return render(
        request,
        "core/coach_group_form.html",
        {"mode": "create", "group": None, "errors": errors, "athletes_all": athletes_all, "form": form},
    )


@login_required
@require_http_methods(["GET", "POST"])
def coach_group_edit_view(request, group_id: int):
    group = get_object_or_404(_filter_owned(Group.objects.all(), request), id=group_id)
    athletes_all = _filter_owned(Athlete.objects.order_by("name"), request)

    selected_ids = set(group.athletes.values_list("id", flat=True))
    errors = []
    form = {"name": group.name or "", "athlete_ids": list(selected_ids)}

    if request.method == "POST":
        form["name"] = (request.POST.get("name") or "").strip()
        form["athlete_ids"] = _clean_int_list(request.POST.getlist("athlete_ids"))

        if not form["name"]:
            errors.append("Group name is required.")

        if not errors:
            group.name = form["name"]
            group.save()
            group.athletes.set(_filter_owned(Athlete.objects.filter(id__in=form["athlete_ids"]), request))
            return redirect("coach_groups")

    return render(
        request,
        "core/coach_group_form.html",
        {"mode": "edit", "group": group, "errors": errors, "athletes_all": athletes_all, "form": form},
    )


# -----------------------------
# Assignments (editable)
# -----------------------------
@login_required
@require_GET
def coach_assignments_view(request):
    sort = request.GET.get("sort", "name")
    if sort == "start":
        qs = TrainingPlan.objects.order_by("start_date")
    elif sort == "end":
        qs = TrainingPlan.objects.order_by("end_date")
    else:
        qs = TrainingPlan.objects.order_by(Lower("name"))

    plans = _filter_owned(qs.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).prefetch_related("groups", "athletes"), request)

    rows = []
    for p in plans:
        rows.append(
            {
                "plan": p,
                "start_date": p.start_date,
                "end_date": p.end_date,
                "group_names": list(p.groups.order_by("name").values_list("name", flat=True)),
                "direct_athletes": list(p.athletes.order_by("name").values_list("name", flat=True)),
                "count_groups": p.groups.count(),
                "count_direct": p.athletes.count(),
                "count_total": len(p.targeted_athlete_ids()),
            }
        )
    return render(request, "core/coach_assignments.html", {"rows": rows})


@login_required
@require_http_methods(["GET", "POST"])
def coach_assignment_edit_view(request, plan_id: int):
    plan = get_object_or_404(_filter_owned(TrainingPlan.objects.all(), request), id=plan_id)

    groups_all = _filter_owned(Group.objects.order_by("name"), request)
    athletes_all = _filter_owned(Athlete.objects.order_by("name"), request)

    selected_group_ids = set(plan.groups.values_list("id", flat=True))
    selected_direct_ids = set(plan.athletes.values_list("id", flat=True))

    errors = []
    form = {"group_ids": list(selected_group_ids), "athlete_ids": list(selected_direct_ids)}

    if request.method == "POST":
        form["group_ids"] = _clean_int_list(request.POST.getlist("group_ids"))
        form["athlete_ids"] = _clean_int_list(request.POST.getlist("athlete_ids"))

        if not plan.start_date or not plan.end_date:
            errors.append("Fill in start_date and end_date for this plan before linking targets.")

        if plan.start_date and plan.end_date:
            selected_group_athlete_ids = set(
                _filter_owned(Athlete.objects.filter(groups__id__in=form["group_ids"]), request).values_list("id", flat=True)
            )
            desired_athlete_ids = set(form["athlete_ids"]) | selected_group_athlete_ids

            for aid in sorted(desired_athlete_ids):
                other_plans = _plans_targeting_athlete(aid).exclude(id=plan.id)
                for op in other_plans:
                    if not op.start_date or not op.end_date:
                        a = Athlete.objects.filter(id=aid).first()
                        a_name = a.name if a else f"athlete_id={aid}"
                        errors.append(
                            f"Overlap/conflict: {a_name} is already in plan '{op.name}', but that plan has no start/end date."
                        )
                        continue
                    if _ranges_overlap(plan.start_date, plan.end_date, op.start_date, op.end_date):
                        a = Athlete.objects.filter(id=aid).first()
                        a_name = a.name if a else f"athlete_id={aid}"
                        errors.append(
                            f"Overlap/conflict: {a_name} is already in plan '{op.name}' ({op.start_date} to {op.end_date})."
                        )

        if not errors:
            plan.groups.set(_filter_owned(Group.objects.filter(id__in=form["group_ids"]), request))

            existing_ids = set(PlanMembership.objects.filter(plan=plan).values_list("athlete_id", flat=True))
            desired_direct_ids = set(form["athlete_ids"])

            to_remove = existing_ids - desired_direct_ids
            if to_remove:
                PlanMembership.objects.filter(plan=plan, athlete_id__in=to_remove).delete()

            to_add = desired_direct_ids - existing_ids
            for aid in to_add:
                PlanMembership.objects.create(plan=plan, athlete_id=aid)

            return redirect("coach_assignments")

    return render(
        request,
        "core/coach_assignment_form.html",
        {"plan": plan, "groups_all": groups_all, "athletes_all": athletes_all, "errors": errors, "form": form},
    )


# -----------------------------
# Groups DELETE
# -----------------------------
@login_required
@require_http_methods(["POST"])
def coach_group_delete_view(request, group_id: int):
    group = get_object_or_404(_filter_owned(Group.objects.all(), request), id=group_id)
    group.delete()
    return redirect("coach_groups")

from core.models import AthleteDayCheck, AthleteDayComment
from core.views.calendar import (
    _VirtualSegment,
    _VirtualSlot,
    _athlete_plan_for_day,
    _ayc_slot_session_km,
    _ayc_slot_session_zones,
    _ayc_slot_loads_for_totals,
    _annotate_slot_segment_display_times,
    _base_planning_slot_for_day,
    _clone_slot_for_display,
    _get_athlete_year_flex_plan,
    _is_flex_planner_plan,
    _slot_has_race,
    _slot_is_visually_empty,
    _slot_is_off_only,
    _virtual_race_slot_from_entries,
    _virtual_slot_from_base_training,
)


def _effective_week_distance_m(
        athlete, plans, week_start, pause_mode=None, zone_totals=None, alt_zone_totals=None, flex_owner_id=None,
        diagnostics=None, day_count=14):
    day_count = max(7, int(day_count or 14))
    end = week_start + timedelta(days=day_count)
    days = [week_start + timedelta(days=offset) for offset in range(day_count)]
    non_flex_plans = [
        plan for plan in plans
        if not _is_flex_planner_plan(plan)
    ]
    listed_flex_plans = [plan for plan in plans if _is_flex_planner_plan(plan)]
    personal_flex_plans = list(
        TrainingPlan.objects
        .filter(
            name__startswith="Flex Planner",
            slots__athlete=athlete,
            slots__date__gte=week_start,
            slots__date__lt=end,
        )
        .distinct()
    )
    flex_plans_by_id = {plan.id: plan for plan in [*listed_flex_plans, *personal_flex_plans]}
    flex_plans = sorted(
        flex_plans_by_id.values(),
        key=lambda plan: (
            0 if flex_owner_id and plan.owner_id == flex_owner_id
            else 1 if plan.owner_id == athlete.owner_id
            else 2,
            plan.id,
        ),
    )

    athlete_plans = []
    for plan in non_flex_plans:
        try:
            targeted = athlete.id in plan.targeted_athlete_ids()
        except Exception:
            targeted = False
        has_override = TrainingSlot.objects.filter(
            plan=plan,
            athlete=athlete,
            date__gte=week_start,
            date__lt=end,
        ).exists()
        if targeted or has_override:
            athlete_plans.append(plan)

    direct_plan_ids = [plan.id for plan in athlete_plans]
    direct_plan_ids.extend(plan.id for plan in flex_plans)
    direct_slots = (
        TrainingSlot.objects
        .filter(plan_id__in=direct_plan_ids, date__gte=week_start, date__lt=end)
        .filter(Q(athlete__isnull=True) | Q(athlete=athlete))
        .prefetch_related("segments")
    )
    slot_lookup = {
        (slot.plan_id, slot.athlete_id, slot.date, slot.slot_index): slot
        for slot in direct_slots
    }
    personal_override_plan_ids_by_day = {}
    for slot in direct_slots:
        if slot.athlete_id != athlete.id or not list(slot.segments.all()):
            continue
        personal_override_plan_ids_by_day.setdefault(slot.date, set()).add(slot.plan_id)

    base_slot_qs = AthleteBasePlanningSlot.objects.select_related("trainer_plan").order_by("weekday", "slot_index")
    blocks = list(
        AthleteBasePlanningBlock.objects
        .filter(athlete=athlete, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
        .prefetch_related(Prefetch("slots", queryset=base_slot_qs, to_attr="_prefetched_base_slots"))
        .order_by("sort_order", "start_month", "start_day", "id")
    )
    base_blocks_by_athlete = {athlete.id: blocks}
    trainer_plan_ids = {
        base_slot.trainer_plan_id
        for block in blocks
        for base_slot in getattr(block, "_prefetched_base_slots", [])
        if base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_slot.trainer_plan_id
    }
    trainer_slots = (
        TrainingSlot.objects
        .filter(
            plan_id__in=trainer_plan_ids,
            date__gte=week_start,
            date__lt=end,
        )
        .filter(Q(athlete__isnull=True) | Q(athlete=athlete))
        .prefetch_related("segments")
    )
    trainer_slot_lookup = {
        (slot.plan_id, slot.athlete_id, slot.date, slot.slot_index): slot
        for slot in trainer_slots
    }

    totals = {
        week_start + timedelta(days=7 * week_offset): 0.0
        for week_offset in range(math.ceil(day_count / 7))
    }
    for day in days:
        override_plan_ids = personal_override_plan_ids_by_day.get(day, set())
        matching_plan = next(
            (plan for plan in athlete_plans if plan.id in override_plan_ids),
            None,
        ) or _athlete_plan_for_day(athlete_plans, day)
        for slot_index in (1, 2):
            personal_slot = None
            shared_slot = None
            if matching_plan:
                personal_slot = slot_lookup.get((matching_plan.id, athlete.id, day, slot_index))
                shared_slot = slot_lookup.get((matching_plan.id, None, day, slot_index))
            slot = personal_slot or shared_slot
            is_personal_override = personal_slot is not None
            source_label = (
                f"Personal · {matching_plan.name}" if personal_slot
                else f"Shared · {matching_plan.name}" if shared_slot
                else "None"
            )

            base_planning_slot = _base_planning_slot_for_day(
                base_blocks_by_athlete, athlete.id, day, slot_index
            )
            base_blocks_fallback = False
            if base_planning_slot and not is_personal_override:
                if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                    slot = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                    source_label = "Base Planning · Training"
                elif (
                    base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
                    and base_planning_slot.trainer_plan_id
                ):
                    slot = (
                        trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, athlete.id, day, slot_index))
                        or trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, None, day, slot_index))
                    )
                    source_label = f"Base Planning · {base_planning_slot.trainer_plan.name}"
                elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_REST:
                    slot = None
                    base_blocks_fallback = True
                    source_label = "Base Planning · Rest"

            flex_override = next((
                candidate
                for plan in flex_plans
                if (candidate := slot_lookup.get((plan.id, athlete.id, day, slot_index))) is not None
            ), None)
            if flex_override is not None:
                base_blocks_fallback = _slot_is_visually_empty(flex_override)
                slot = None if base_blocks_fallback else flex_override
                source_label = (
                    f"Flex · empty · #{flex_override.plan_id}"
                    if base_blocks_fallback
                    else f"Flex · personal · #{flex_override.plan_id}"
                )

            if not slot and not base_blocks_fallback and base_planning_slot:
                if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                    slot = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                    source_label = "Base Planning · Training fallback"
                elif (
                    base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER
                    and base_planning_slot.trainer_plan_id
                ):
                    slot = (
                        trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, athlete.id, day, slot_index))
                        or trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, None, day, slot_index))
                    )
                    source_label = f"Base Planning · {base_planning_slot.trainer_plan.name} fallback"

            target_week = week_start + timedelta(days=7 * ((day - week_start).days // 7))
            loads = _ayc_slot_loads_for_totals(slot, athlete, pause_mode)
            if diagnostics is not None and (slot or loads):
                segments = []
                if slot:
                    segments = [
                        {
                            "type": {"CORE":"Main", "CORE2":"Strength", "ALT":"Alternative"}.get(
                                str(getattr(seg, "type", "") or "").upper(),
                                str(getattr(seg, "type", "") or ""),
                            ),
                            "text": str(getattr(seg, "text", "") or ""),
                        }
                        for seg in slot.segments.all()
                    ]
                diagnostics.append({
                    "date": day,
                    "slot": "AM" if slot_index == 1 else "PM",
                    "source": source_label,
                    "segments": segments,
                    "loads": loads,
                    "running_m": sum(
                        float(load.get("meters") or 0)
                        for load in loads if load.get("kind") != "alt"
                    ),
                })
            for load in loads:
                if load.get("kind") == "alt":
                    if alt_zone_totals is not None:
                        zone = str(load.get("zone") or "")
                        if zone in {"1", "2", "3", "4", "5", "6", "7"}:
                            bucket = alt_zone_totals.setdefault(target_week, {})
                            bucket[zone] = bucket.get(zone, 0.0) + float(load.get("seconds") or 0)
                else:
                    meters = float(load.get("meters") or 0)
                    totals[target_week] += meters
                    if zone_totals is not None:
                        zone = str(load.get("zone") or "")
                        zone = zone if zone in {"0", "1", "2", "3", "4", "5", "6"} else "other"
                        bucket = zone_totals.setdefault(target_week, {})
                        bucket[zone] = bucket.get(zone, 0.0) + meters
    return totals


def _athlete_week_distance_history(
        athlete, plans, last_week_start, week_count=26, pause_mode=None, flex_owner_id=None,
        diagnostics=None):
    first_week_start = last_week_start - timedelta(days=7 * (week_count - 1))
    totals_by_week = {}
    zones_by_week = {}
    alt_zones_by_week = {}
    totals_by_week.update(_effective_week_distance_m(
        athlete,
        plans,
        first_week_start,
        pause_mode,
        zone_totals=zones_by_week,
        alt_zone_totals=alt_zones_by_week,
        flex_owner_id=flex_owner_id,
        diagnostics=diagnostics,
        day_count=week_count * 7,
    ))

    return [
        {
            "week_start": first_week_start + timedelta(days=7 * offset),
            "km": totals_by_week.get(first_week_start + timedelta(days=7 * offset), 0.0) / 1000.0,
            "zone_km": {zone: meters / 1000.0 for zone, meters in zones_by_week.get(
                first_week_start + timedelta(days=7 * offset), {}).items()},
            "alt_zone_minutes": {zone: seconds / 60.0 for zone, seconds in alt_zones_by_week.get(
                first_week_start + timedelta(days=7 * offset), {}).items()},
        }
        for offset in range(week_count)
    ]


STATS_OVERVIEW_METRICS = (
    ("current_km", "Total km current week", "km"),
    ("previous_km", "Total km previous week", "km"),
    ("current_alt_min", "Total ALT min current week", "min"),
    ("previous_alt_min", "Total ALT min previous week", "min"),
    ("last_4_weeks_km", "Total km last 4 weeks", "km"),
    ("last_4_weeks_z0_km", "Total km Z0 last 4 weeks", "km"),
    ("last_4_weeks_z1_km", "Total km Z1 last 4 weeks", "km"),
    ("last_4_weeks_z2_km", "Total km Z2 last 4 weeks", "km"),
    ("last_4_weeks_z3_km", "Total km Z3 last 4 weeks", "km"),
    ("last_4_weeks_z4_km", "Total km Z4 last 4 weeks", "km"),
    ("last_4_weeks_z5_km", "Total km Z5 last 4 weeks", "km"),
    ("last_4_weeks_z6_km", "Total km Z6 last 4 weeks", "km"),
    ("acwr", "ACWR", "ratio"),
)
STATS_OVERVIEW_METRIC_MAP = {
    key: {"key": key, "label": label, "unit": unit}
    for key, label, unit in STATS_OVERVIEW_METRICS
}
STATS_OVERVIEW_DEFAULT_COLUMNS = ["current_km", "previous_km"]


def _clean_stats_overview_columns(values):
    columns = []
    for value in values:
        value = str(value or "").strip()
        if value in STATS_OVERVIEW_METRIC_MAP and value not in columns:
            columns.append(value)
        if len(columns) == 4:
            break
    return columns


@login_required
@require_http_methods(["GET", "POST"])
def trainer_stats_view(request):
    if not (request.user.is_staff or request.user.is_superuser):
        return HttpResponse("Not allowed", status=403)

    all_athletes = list(_filter_owned(Athlete.objects.order_by("name"), request))
    active_coach_settings, _ = CoachSettings.objects.get_or_create(user=_active_coach_user(request))
    preference_settings, _ = CoachSettings.objects.get_or_create(user=request.user)
    if request.method == "POST":
        selected_columns = _clean_stats_overview_columns(request.POST.getlist("columns"))
        sort_value = (request.POST.get("sort") or "name").strip().lower()
        if sort_value not in {"name", *STATS_OVERVIEW_METRIC_MAP.keys()}:
            sort_value = "name"
        preference_settings.stats_overview_columns = selected_columns
        preference_settings.stats_overview_sort = sort_value
        preference_settings.save(update_fields=[
            "stats_overview_columns", "stats_overview_sort", "updated_at",
        ])
        return redirect("trainer_stats")

    selected_columns = _clean_stats_overview_columns(preference_settings.stats_overview_columns or [])
    if not selected_columns:
        selected_columns = list(STATS_OVERVIEW_DEFAULT_COLUMNS)
    if not preference_settings.split_z0_z1:
        selected_columns = _clean_stats_overview_columns(["last_4_weeks_z1_km" if key == "last_4_weeks_z0_km" else key for key in selected_columns])
    column_slots = selected_columns + [""] * (4 - len(selected_columns))
    sort_mode = (
        request.GET.get("sort") or preference_settings.stats_overview_sort or "name"
    ).strip().lower()
    if sort_mode not in {"name", *STATS_OVERVIEW_METRIC_MAP.keys()}:
        sort_mode = "name"

    plans = list(_filter_owned(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request))
    flex_owner_id = _active_coach_user(request).id
    this_week_start = date.today() - timedelta(days=date.today().weekday())
    previous_week_start = this_week_start - timedelta(days=7)
    last_four_week_start = this_week_start - timedelta(days=21)
    rows = []
    for athlete in all_athletes:
        history = _athlete_week_distance_history(
            athlete,
            plans,
            this_week_start,
            week_count=5,
            pause_mode=getattr(athlete, "pause_mode", None) or active_coach_settings.pause_mode,
            flex_owner_id=flex_owner_id,
        )
        previous_four = history[:4]
        last_four = history[1:]
        current = history[-1]
        previous = history[-2]
        chronic_average = sum(week["km"] for week in previous_four) / 4.0
        values = {
            "current_km": current["km"],
            "previous_km": previous["km"],
            "current_alt_min": sum(current["alt_zone_minutes"].values()),
            "previous_alt_min": sum(previous["alt_zone_minutes"].values()),
            "last_4_weeks_km": sum(week["km"] for week in last_four),
            "acwr": current["km"] / chronic_average if chronic_average > 0 else None,
        }
        split_zones = CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
        if not split_zones:
            for week in last_four:
                if "0" in week["zone_km"]:
                    week["zone_km"]["1"] = week["zone_km"].get("1", 0) + week["zone_km"].pop("0")
        for zone in range(0, 7):
            values[f"last_4_weeks_z{zone}_km"] = sum(
                week["zone_km"].get(str(zone), 0.0) for week in last_four
            )
        display_values = {}
        for key, value in values.items():
            unit = STATS_OVERVIEW_METRIC_MAP[key]["unit"]
            if value is None:
                display_values[key] = "—"
            elif unit == "ratio":
                display_values[key] = f"{value:.2f}"
            elif unit == "km":
                display_values[key] = f"{value:.0f} {unit}"
            else:
                display_values[key] = f"{value:.1f} {unit}"
        rows.append({
            "athlete": athlete,
            "values": values,
            "display_values": display_values,
            "cells": [
                {"key": key, "display": display_values.get(key, "")}
                for key in column_slots
            ],
        })
    if sort_mode in STATS_OVERVIEW_METRIC_MAP:
        rows.sort(key=lambda row: (
            row["values"].get(sort_mode) is None,
            -(row["values"].get(sort_mode) or 0),
            row["athlete"].name.lower(),
            row["athlete"].id,
        ))
    else:
        rows.sort(key=lambda row: (row["athlete"].name.lower(), row["athlete"].id))

    def stats_sort_url(value):
        query = {"sort": value}
        return f"{reverse('trainer_stats')}?{urlencode(query, doseq=True)}"

    return render(request, "core/trainer_stats.html", {
        "rows": rows,
        "sort_mode": sort_mode,
        "sort_name_url": stats_sort_url("name"),
        "metric_options": [value for key, value in STATS_OVERVIEW_METRIC_MAP.items()
                           if preference_settings.split_z0_z1 or key != "last_4_weeks_z0_km"],
        "column_slots": column_slots,
        "selected_columns": [STATS_OVERVIEW_METRIC_MAP[key] for key in selected_columns],
        "previous_week_start": previous_week_start,
        "this_week_start": this_week_start,
        "last_four_week_start": last_four_week_start,
    })


@login_required
@require_GET
def trainer_athlete_stats_view(request, athlete_id, vitals=False):
    athlete_self_stats = not (request.user.is_staff or request.user.is_superuser)
    stats_athletes = ()
    if athlete_self_stats:
        athlete = _athlete_for_user(request.user)
        if not athlete or athlete.pk != athlete_id:
            return HttpResponseForbidden("Not allowed")
    else:
        accessible_athletes = _filter_owned(Athlete.objects.all(), request)
        athlete = get_object_or_404(accessible_athletes, id=athlete_id)
        stats_athletes = accessible_athletes.order_by("name", "pk")
    show_stats_vitals = athlete.daily_vitals_enabled and evaluation_visibility_for_request(
        request, athlete.owner, athlete_self=athlete_self_stats,
    )["vitals"]
    if vitals:
        if not show_stats_vitals:
            return HttpResponseForbidden("Not allowed")
        from core.vital_charts import VITAL_PERIODS, daily_vital_chart

        weeks = next((period for period in VITAL_PERIODS if str(period) == request.GET.get("weeks")), 4)
        today = timezone.localdate()
        start = today - timedelta(days=weeks * 7 - 1)
        return render(request, "core/trainer_athlete_vitals.html", {
            "athlete": athlete,
            "athlete_self_stats": athlete_self_stats,
            "stats_athletes": () if athlete_self_stats else stats_athletes.filter(daily_vitals_enabled=True),
            "show_stats_vitals": show_stats_vitals,
            "vitals_active": True,
            "weeks": weeks,
            "periods": VITAL_PERIODS,
            "period_start": start,
            "period_end": today,
            "chart": daily_vital_chart(athlete, _add_months(today, -6), start, today),
        })
    available_plans = TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name")
    if athlete_self_stats:
        owner_id = athlete.owner_id
        coach_settings = CoachSettings.objects.filter(user_id=owner_id).first()
        plans = list(available_plans.filter(
            Q(owner_id=owner_id) | Q(athletes=athlete) | Q(groups__athletes=athlete) | Q(slots__athlete=athlete)
        ).distinct())
    else:
        active_coach = _active_coach_user(request)
        owner_id = active_coach.pk
        coach_settings, _ = CoachSettings.objects.get_or_create(user=active_coach)
        plans = list(_filter_owned(available_plans, request))
    try:
        selected_months = int(request.GET.get("months") or 6)
    except (TypeError, ValueError):
        selected_months = 6
    selected_months = min(max(selected_months, 1), 120)
    week_count = max(1, round(selected_months * 52 / 12))
    try:
        period_index = int(request.GET.get("period") or 0)
    except (TypeError, ValueError):
        period_index = 0
    period_index = min(max(period_index, 0), 120)

    current_week_start = date.today() - timedelta(days=date.today().weekday())
    period_last_week_start = current_week_start - timedelta(weeks=week_count * period_index)
    stats_diagnostics = [] if not athlete_self_stats and request.GET.get("debug") == "1" else None
    history_weeks = _athlete_week_distance_history(
        athlete,
        plans,
        period_last_week_start,
        week_count=week_count + 4,
        pause_mode=athlete.pause_mode or (coach_settings.pause_mode if coach_settings else CoachSettings.PAUSE_MODE_ALWAYS_STATIC),
        flex_owner_id=owner_id,
        diagnostics=stats_diagnostics,
    )
    split_zones = athlete.split_z0_z1 if athlete_self_stats else CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
    if not split_zones:
        for week in history_weeks:
            if "0" in week["zone_km"]:
                week["zone_km"]["1"] = week["zone_km"].get("1", 0) + week["zone_km"].pop("0")
    weeks = history_weeks[4:]
    for index, week in enumerate(history_weeks):
        week["aerobic_km"] = sum(week["zone_km"].get(str(zone), 0.0) for zone in range(0, 4))
        week["anaerobic_km"] = sum(week["zone_km"].get(str(zone), 0.0) for zone in range(4, 7))
        for key, source_key in (
            ("acwr_total", "km"),
            ("acwr_aerobic", "aerobic_km"),
            ("acwr_anaerobic", "anaerobic_km"),
        ):
            previous = history_weeks[max(0, index - 4):index]
            if len(previous) < 4:
                week[key] = None
                continue
            chronic_average = sum(item[source_key] for item in previous) / 4.0
            week[key] = week[source_key] / chronic_average if chronic_average > 0 else None
    stats_personal_slot_inventory = None
    if stats_diagnostics is not None:
        inventory_start = current_week_start - timedelta(days=7)
        inventory_end = current_week_start + timedelta(days=7)
        inventory_slots = (
            TrainingSlot.objects
            .filter(athlete=athlete, date__gte=inventory_start, date__lt=inventory_end)
            .select_related("plan", "plan__owner")
            .prefetch_related("segments")
            .order_by("date", "slot_index", "plan_id")
        )
        stats_personal_slot_inventory = []
        for slot in inventory_slots:
            segments = list(slot.segments.all())
            if not segments:
                continue
            loads = _ayc_slot_loads_for_totals(
                slot, athlete, getattr(athlete, "pause_mode", None) or coach_settings.pause_mode,
            )
            stats_personal_slot_inventory.append({
                "date": slot.date,
                "slot": "AM" if slot.slot_index == 1 else "PM",
                "plan_id": slot.plan_id,
                "plan_name": slot.plan.name,
                "plan_owner_id": slot.plan.owner_id,
                "segments": [
                    {
                        "type": {"CORE":"Main", "CORE2":"Strength", "ALT":"Alternative"}.get(
                            str(seg.type or "").upper(), str(seg.type or "")
                        ),
                        "text": str(seg.text or ""),
                    }
                    for seg in segments
                ],
                "running_m": sum(
                    float(load.get("meters") or 0)
                    for load in loads if load.get("kind") != "alt"
                ),
            })

    chart_width = 900
    chart_height = 360
    plot_left = 105
    plot_right = 80
    plot_top = 24
    plot_bottom = 48
    plot_width = chart_width - plot_left - plot_right
    plot_height = chart_height - plot_top - plot_bottom
    maximum_km = max((week["km"] for week in weeks), default=0.0)
    minimum_week = min(weeks, key=lambda week: week["km"])
    maximum_week = max(weeks, key=lambda week: week["km"])
    average_km = sum(week["km"] for week in weeks) / len(weeks)
    def nice_axis(maximum):
        step = 5.0
        for candidate in (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000):
            intervals = max(3, math.ceil(maximum / candidate))
            if intervals <= 5:
                step = float(candidate)
                break
        return step, max(3, math.ceil(maximum / step))

    km_tick_step, km_tick_intervals = nice_axis(maximum_km)
    axis_max_km = km_tick_step * km_tick_intervals
    maximum_alt_minutes = max((sum(week["alt_zone_minutes"].values()) for week in weeks), default=0.0)
    alt_tick_step, alt_tick_intervals = nice_axis(maximum_alt_minutes)
    axis_max_alt = alt_tick_step * alt_tick_intervals
    column_width = plot_width / len(weeks)
    for index, week in enumerate(weeks):
        week.update({
            "km_label": f'{week["km"]:.0f}',
            "show_label": index % 4 == 0 or index == len(weeks) - 1,
            "label_x": plot_left + (index * column_width) + (column_width / 2),
        })

    axis_min_acwr = 0.2
    axis_max_acwr = 2.2

    def chart_paths(value_key, axis_maximum, axis_minimum=0.0):
        paths, points, active = [], [], []
        for week in weeks:
            value = week.get(value_key)
            if value is None:
                if active:
                    paths.append(" ".join(active))
                    active = []
                continue
            x = week["label_x"]
            plotted_value = min(axis_maximum, max(axis_minimum, float(value)))
            y = plot_top + plot_height - (
                (plotted_value - axis_minimum) / (axis_maximum - axis_minimum) * plot_height
            )
            coordinate = f"{x:.2f},{y:.2f}"
            active.append(coordinate)
            points.append({"x": x, "y": y, "value": f"{float(value):.2f}", "week_start": week["week_start"]})
        if active:
            paths.append(" ".join(active))
        return paths, points

    km_series = []
    zone_colors = ("#77776f", "#e49aaa", "#df4938", "#63ad63", "#5796d2", "#d7aa00")
    km_definitions = [("total-km", "Total km", "#172b6b", "km", True)] + [
        (f"z{zone}", f"Z{zone}", color, f"zone_{zone}", False)
        for zone, color in enumerate(zone_colors, 1)
    ]
    if split_zones:
        km_definitions.insert(1, ("z0", "Z0", "#b3b3aa", "zone_0", False))
    for series_id, label, color, value_key, checked in km_definitions:
        if value_key.startswith("zone_"):
            zone = value_key.split("_", 1)[1]
            for week in weeks:
                week[value_key] = week["zone_km"].get(zone, 0.0)
        paths, points = chart_paths(value_key, axis_max_km)
        bars = [
            {
                **point,
                "height": plot_top + plot_height - point["y"],
                "max_width": column_width * 0.68,
            }
            for point in points
        ]
        km_series.append({
            "id": series_id, "label": label, "color": color, "checked": checked,
            "kind": "total" if series_id == "total-km" else "zone",
            "paths": paths, "points": points, "bars": bars,
        })

    alt_series = []
    for week in weeks:
        week["alt_total_minutes"] = sum(week["alt_zone_minutes"].values())
    alt_zone_colors = (*zone_colors, "#999999")
    alt_definitions = [("alt-total", "ALT total min", "#7b3f91", "alt_total_minutes", True)] + [
        (f"alt-z{zone}", f"ALT Z{zone}", color, f"alt_zone_{zone}", False)
        for zone, color in enumerate(alt_zone_colors, 1)
    ]
    for series_id, label, color, value_key, is_total in alt_definitions:
        if value_key.startswith("alt_zone_"):
            zone = value_key.rsplit("_", 1)[1]
            for week in weeks:
                week[value_key] = week["alt_zone_minutes"].get(zone, 0.0)
        paths, points = chart_paths(value_key, axis_max_alt)
        alt_series.append({
            "id": series_id, "label": label, "color": color,
            "kind": "total" if is_total else "zone", "checked": False,
            "bars": [
                {**point, "height": plot_top + plot_height - point["y"], "max_width": column_width * 0.68}
                for point in points
            ],
        })

    acwr_series = []
    for series_id, label, color, value_key, checked in (
        ("acwr-total", "ACWR total", "#111111", "acwr_total", True),
        ("acwr-aerobic", "ACWR aerobic Z0–Z3" if split_zones else "ACWR aerobic Z1–Z3", "#dc3545", "acwr_aerobic", False),
        ("acwr-anaerobic", "ACWR anaerobic Z4–Z6", "#198754", "acwr_anaerobic", False),
    ):
        paths, points = chart_paths(value_key, axis_max_acwr, axis_min_acwr)
        acwr_series.append({
            "id": series_id, "label": label, "color": color, "checked": checked,
            "paths": paths, "points": points,
        })

    y_ticks = []
    alt_ticks = []
    acwr_ticks = []
    for index in range(km_tick_intervals + 1):
        value = km_tick_step * index
        y_ticks.append({
            "value": f"{value:.0f}",
            "y": plot_top + plot_height - ((value / axis_max_km) * plot_height),
        })
    for index in range(alt_tick_intervals + 1):
        value = alt_tick_step * index
        alt_ticks.append({
            "value": f"{value:.0f}",
            "y": plot_top + plot_height - ((value / axis_max_alt) * plot_height),
        })
    for index in range(11):
        acwr_value = axis_min_acwr + index * 0.2
        acwr_ticks.append({
            "value": f"{acwr_value:.1f}",
            "y": plot_top + plot_height - (
                (acwr_value - axis_min_acwr) / (axis_max_acwr - axis_min_acwr) * plot_height
            ),
        })

    acwr_low_y = plot_top + plot_height - (
        (0.8 - axis_min_acwr) / (axis_max_acwr - axis_min_acwr) * plot_height
    )
    acwr_high_y = plot_top + plot_height - (
        (1.3 - axis_min_acwr) / (axis_max_acwr - axis_min_acwr) * plot_height
    )

    return render(request, "core/trainer_athlete_stats.html", {
        "stats_athletes": stats_athletes,
        "show_stats_vitals": show_stats_vitals,
        "athlete": athlete,
        "athlete_self_stats": athlete_self_stats,
        "weeks": weeks,
        "selected_months": selected_months,
        "period_index": period_index,
        "previous_period_url": (
            f"{reverse('trainer_athlete_stats', args=[athlete.id])}?"
            f"{urlencode({'months': selected_months, 'period': period_index + 1})}"
        ),
        "next_period_url": (
            f"{reverse('trainer_athlete_stats', args=[athlete.id])}?"
            f"{urlencode({'months': selected_months, 'period': period_index - 1})}"
            if period_index > 0 else ""
        ),
        "y_ticks": y_ticks,
        "alt_ticks": alt_ticks,
        "acwr_ticks": acwr_ticks,
        "km_series": km_series,
        "alt_series": alt_series,
        "acwr_series": acwr_series,
        "chart_width": chart_width,
        "chart_height": chart_height,
        "plot_left": plot_left,
        "axis_left_outer_x": 55,
        "plot_right_x": chart_width - plot_right,
        "plot_top": plot_top,
        "plot_width": plot_width,
        "plot_bottom_y": plot_top + plot_height,
        "acwr_low_y": acwr_low_y,
        "acwr_high_y": acwr_high_y,
        "acwr_high_band_height": acwr_high_y - plot_top,
        "acwr_normal_band_height": acwr_low_y - acwr_high_y,
        "acwr_low_band_height": plot_top + plot_height - acwr_low_y,
        "period_start": weeks[0]["week_start"],
        "period_end": weeks[-1]["week_start"] + timedelta(days=6),
        "average_km": f"{average_km:.0f}",
        "minimum_km": f'{minimum_week["km"]:.0f}',
        "minimum_week_start": minimum_week["week_start"],
        "maximum_km": f'{maximum_week["km"]:.0f}',
        "maximum_week_start": maximum_week["week_start"],
          "stats_diagnostics": stats_diagnostics,
          "stats_personal_slot_inventory": stats_personal_slot_inventory,
    })


def _daily_status_badge(status):
    status = (status or "").strip()
    if status == "done_as_planned":
        return {"symbol": "✓", "color": "#00cc00"}
    if status == "too_hard_fast":
        return {"symbol": "↑", "color": "#f28c28"}
    if status == "adjusted_ok":
        return {"symbol": "✓", "color": "#f28c28"}
    if status == "lighter_slower":
        return {"symbol": "↓", "color": "#f28c28"}
    if status == "not_done":
        return {"symbol": "✕", "color": "#cc0000"}
    return {"symbol": "", "color": ""}


def _daily_pain_indicator(pain):
    return {
        "no_pain": {"symbol": "🟢", "label": "Fit"},
        "some_pain": {"symbol": "🟠", "label": "Some issues, pls explain!"},
        "serious_pain": {"symbol": "🔴", "label": "Serious issue, talk to staff!"},
    }.get(pain or "", {"symbol": "", "label": ""})


@login_required
def daily_overview_view(request):
    from datetime import date
    from django.db.models import Q

    today = date.today()
    date_value = (request.GET.get("date") or today.isoformat()).strip()
    slot_filter = (request.GET.get("slots") or "both").strip().lower()
    if slot_filter not in {"am", "pm", "both"}:
        slot_filter = "both"

    try:
        d = date.fromisoformat(date_value)
    except Exception:
        d = today
        date_value = d.isoformat()

    all_athletes = list(_filter_owned(Athlete.objects.order_by("name"), request))
    all_athlete_ids = {athlete.id for athlete in all_athletes}
    # Keep quick selections scoped to the trainer currently being viewed.
    coach_settings, _ = CoachSettings.objects.get_or_create(user=_active_coach_user(request))
    dco_saved_selections = []
    for item in coach_settings.dco_saved_selections or []:
        if not isinstance(item, dict):
            continue
        selection_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        athlete_ids_for_selection = [
            int(value)
            for value in (item.get("athlete_ids") or [])
            if str(value).isdigit() and int(value) in all_athlete_ids
        ]
        if selection_id and name:
            dco_saved_selections.append({
                "id": selection_id,
                "name": name,
                "athlete_ids": athlete_ids_for_selection,
                "athlete_ids_csv": ",".join(str(value) for value in athlete_ids_for_selection),
                "is_standard": selection_id == (coach_settings.dco_standard_selection_id or ""),
            })
    standard_selection = next((item for item in dco_saved_selections if item["is_standard"]), None)

    general_plan_choices = {
        f"plan:{plan.id}": plan for plan in _trainer_planning_qs(request)
    }
    requested_selection_mode = (request.GET.get("selection") or "").strip().lower()
    selection_mode = requested_selection_mode or ("selection" if standard_selection else "all")
    selected_general_plan = general_plan_choices.get(selection_mode)
    if not selected_general_plan and selection_mode not in {"all", "selection", "planned_training"}:
        selection_mode = "all"
    selected_saved_selection_id = (request.GET.get("saved_selection") or "").strip()
    if not selected_saved_selection_id and not requested_selection_mode and standard_selection:
        selected_saved_selection_id = standard_selection["id"]

    if request.method == "POST" and request.POST.get("action") == "save_dco_selection":
        selected_ids = [
            int(value)
            for value in request.POST.getlist("athletes")
            if str(value).isdigit() and int(value) in all_athlete_ids
        ]
        selected_ids = sorted(set(selected_ids))
        selection_id = (request.POST.get("saved_selection") or "").strip()
        selection_name = (request.POST.get("selection_name") or "").strip()
        make_standard = request.POST.get("standard_selection") == "on"

        updated = False
        existing_selection_name = ""
        if selection_id:
            existing_selection_name = next(
                (item["name"] for item in dco_saved_selections if item["id"] == selection_id),
                "",
            )
        saved_rows = []
        for item in dco_saved_selections:
            row = {
                "id": item["id"],
                "name": item["name"],
                "athlete_ids": item["athlete_ids"],
            }
            if (
                selection_id
                and item["id"] == selection_id
                and (not selection_name or selection_name == existing_selection_name)
            ):
                row["name"] = selection_name or item["name"]
                row["athlete_ids"] = selected_ids
                updated = True
            saved_rows.append(row)
        if not updated and selection_name:
            selection_id = secrets.token_hex(8)
            saved_rows.append({
                "id": selection_id,
                "name": selection_name,
                "athlete_ids": selected_ids,
            })

        if make_standard and selection_id:
            coach_settings.dco_standard_selection_id = selection_id
        elif selection_id and selection_id == coach_settings.dco_standard_selection_id:
            coach_settings.dco_standard_selection_id = ""
        elif coach_settings.dco_standard_selection_id and not any(row["id"] == coach_settings.dco_standard_selection_id for row in saved_rows):
            coach_settings.dco_standard_selection_id = ""
        coach_settings.dco_saved_selections = saved_rows
        coach_settings.save(update_fields=["dco_saved_selections", "dco_standard_selection_id", "updated_at"])

        redirect_query = {
            "date": request.POST.get("date") or date_value,
            "slots": request.POST.get("slots") or slot_filter,
            "selection": "selection",
            "saved_selection": selection_id,
            "athletes": [str(value) for value in selected_ids],
        }
        return redirect(f"{reverse('daily_overview')}?{urlencode(redirect_query, doseq=True)}")

    selected_saved_selection = next((item for item in dco_saved_selections if item["id"] == selected_saved_selection_id), None)
    if selection_mode == "selection" and selected_saved_selection:
        selected_athlete_ids = set(selected_saved_selection["athlete_ids"])
    elif selected_general_plan:
        selected_athlete_ids = selected_general_plan.targeted_athlete_ids()
        selected_athlete_ids.update(
            AthleteBasePlanningSlot.objects.filter(
                block__athlete_id__in=all_athlete_ids,
                block__planning_kind=AthleteBasePlanningBlock.KIND_BASE,
                mode=AthleteBasePlanningSlot.MODE_TRAINER,
                trainer_plan=selected_general_plan,
            ).values_list("block__athlete_id", flat=True).distinct()
        )
    else:
        selected_athlete_ids = {
            int(value)
            for value in request.GET.getlist("athletes")
            if str(value).isdigit()
        }

    if selection_mode == "selection" or selected_general_plan:
        athletes = [athlete for athlete in all_athletes if athlete.id in selected_athlete_ids]
    else:
        athletes = all_athletes
        selected_athlete_ids = {athlete.id for athlete in athletes}

    show_results = request.GET.get("ok") == "1"
    athlete_ids = [a.id for a in athletes]
    training_visible_athlete_ids = {
        athlete.id
        for athlete in athletes
        if evaluation_visibility_for_request(request, athlete.owner)["training"]
    }
    check_map = {}
    for check in AthleteDayCheck.objects.filter(date=d, athlete_id__in=athlete_ids):
        if check.athlete_id in training_visible_athlete_ids:
            check_map[(check.athlete_id, int(check.slot_index or 1))] = check

    comment_map = {}
    for comment in AthleteDayComment.objects.filter(date=d, athlete_id__in=athlete_ids):
        if comment.athlete_id in training_visible_athlete_ids:
            comment_map[comment.athlete_id] = comment

    accessible_plans = list(_filter_owned(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request).exclude(name__startswith="Flex Planner"))
    flex_plan = _get_athlete_year_flex_plan(_active_coach_user(request), athletes[0] if athletes else None, d, d + timedelta(days=1))

    plan_targets = {}
    for plan in accessible_plans:
        if _is_flex_planner_plan(plan):
            continue
        try:
            target_ids = set(plan.targeted_athlete_ids())
        except Exception:
            target_ids = set()
        if target_ids:
            plan_targets[plan.id] = target_ids

    relevant_plan_ids = set()
    plan_for_athlete = {}
    if flex_plan:
        relevant_plan_ids.add(flex_plan.id)

    for athlete in athletes:
        matching_plan = None
        for plan in accessible_plans:
            if athlete.id not in plan_targets.get(plan.id, set()):
                continue
            if plan.start_date and plan.start_date > d:
                continue
            if plan.end_date and plan.end_date < d:
                continue
            matching_plan = plan
            break

        if matching_plan:
            plan_for_athlete[athlete.id] = matching_plan
            relevant_plan_ids.add(matching_plan.id)
        elif flex_plan:
            plan_for_athlete[athlete.id] = flex_plan
            relevant_plan_ids.add(flex_plan.id)

    slot_lookup = {}
    has_fix_keys = set()
    if relevant_plan_ids and athlete_ids:
        slot_qs = (
            TrainingSlot.objects
            .filter(plan_id__in=relevant_plan_ids, date=d)
            .filter(Q(athlete__isnull=True) | Q(athlete_id__in=athlete_ids))
            .prefetch_related("segments")
            .select_related("plan", "athlete")
        )
        for slot in slot_qs:
            slot_lookup[(slot.plan_id, slot.athlete_id or None, slot.date, int(slot.slot_index))] = slot
            if slot.athlete_id:
                has_fix_keys.add((slot.plan_id, slot.athlete_id, slot.date, int(slot.slot_index)))

    base_blocks_by_athlete = {}
    trainer_plan_ids = set()
    if athlete_ids:
        base_slot_qs = AthleteBasePlanningSlot.objects.select_related("trainer_plan").order_by("weekday", "slot_index")
        base_blocks = (
            AthleteBasePlanningBlock.objects
            .filter(athlete_id__in=athlete_ids, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
            .prefetch_related(Prefetch("slots", queryset=base_slot_qs, to_attr="_prefetched_base_slots"))
            .order_by("athlete_id", "sort_order", "start_month", "start_day", "id")
        )
        for block in base_blocks:
            base_blocks_by_athlete.setdefault(block.athlete_id, []).append(block)
            for base_slot in getattr(block, "_prefetched_base_slots", []):
                if base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_slot.trainer_plan_id:
                    trainer_plan_ids.add(base_slot.trainer_plan_id)

    trainer_slot_lookup = {}
    if trainer_plan_ids:
        trainer_slot_qs = (
            TrainingSlot.objects
            .filter(plan_id__in=trainer_plan_ids, athlete__isnull=True, date=d)
            .prefetch_related("segments")
            .select_related("plan")
        )
        for trainer_slot in trainer_slot_qs:
            trainer_slot_lookup[(trainer_slot.plan_id, trainer_slot.date, int(trainer_slot.slot_index))] = trainer_slot

    race_entries_by_athlete = {}
    if athlete_ids:
        race_entry_qs = (
            RaceEntry.objects
            .filter(athlete_id__in=athlete_ids, race_distance__race__date=d)
            .filter(Q(coach_selected=True) | Q(athlete_selected=True) | Q(target_selected=True))
            .select_related("race_distance", "race_distance__race")
            .order_by("race_distance__race__name", "race_distance__id")
        )
        for entry in race_entry_qs:
            race_entries_by_athlete.setdefault(entry.athlete_id, []).append(entry)

    def effective_daily_slot(athlete, slot_index):
        plan = plan_for_athlete.get(athlete.id)
        slot = None
        is_override = False
        flex_blocks_base = False

        if plan:
            override_slot = slot_lookup.get((plan.id, athlete.id, d, slot_index))
            base_slot = slot_lookup.get((plan.id, None, d, slot_index))
            slot = override_slot or base_slot
            is_override = override_slot is not None

        if flex_plan:
            flex_override_slot = slot_lookup.get((flex_plan.id, athlete.id, d, slot_index))
            if flex_override_slot is not None:
                if _slot_is_visually_empty(flex_override_slot):
                    if not _slot_has_race(slot):
                        slot = None
                        flex_blocks_base = True
                else:
                    slot = flex_override_slot
                    is_override = True

        if slot_index == 2 and not is_override:
            race_slot = _virtual_race_slot_from_entries(race_entries_by_athlete.get(athlete.id, []))
            if race_slot:
                slot = race_slot

        if not slot and not flex_blocks_base:
            base_planning_slot = _base_planning_slot_for_day(base_blocks_by_athlete, athlete.id, d, slot_index)
            if base_planning_slot:
                if base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                    slot = _virtual_slot_from_base_training(base_planning_slot.training_text, base_planning_slot.running_zero_zone)
                elif base_planning_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_planning_slot.trainer_plan_id:
                    slot = trainer_slot_lookup.get((base_planning_slot.trainer_plan_id, d, slot_index))

        slot = _clone_slot_for_display(slot)
        athlete.display_split_z0_z1 = CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
        _annotate_slot_segment_display_times(slot, athlete, day=d)
        return None if _slot_is_visually_empty(slot) else slot

    rows = []

    for athlete in athletes:

        check1 = check_map.get((athlete.id, 1))
        check2 = check_map.get((athlete.id, 2))
        status1 = check1.effective_status if check1 else ""
        status2 = check2.effective_status if check2 else ""
        slot1 = effective_daily_slot(athlete, 1)
        slot2 = effective_daily_slot(athlete, 2)

        rows.append({
            "athlete": athlete,
            "slot1": slot1,
            "slot2": slot2,
            "session_km1": _ayc_slot_session_km(slot1, athlete, getattr(athlete, "pause_mode", None) or coach_settings.pause_mode) if coach_settings.see_session_km else "",
            "session_km2": _ayc_slot_session_km(slot2, athlete, getattr(athlete, "pause_mode", None) or coach_settings.pause_mode) if coach_settings.see_session_km else "",
            "check1": check1,
            "check2": check2,
            "check1_badge": _daily_status_badge(status1),
            "check2_badge": _daily_status_badge(status2),
            "check1_pain": _daily_pain_indicator(check1.pain if check1 else ""),
            "check2_pain": _daily_pain_indicator(check2.pain if check2 else ""),
            "comment": comment_map.get(athlete.id),
        })

    if selection_mode == "planned_training":
        rows = [
            row for row in rows
            if ((slot_filter in {"am", "both"} and row["slot1"]) or (slot_filter in {"pm", "both"} and row["slot2"]))
        ]

    selection_query = {
        "date": date_value,
        "slots": slot_filter,
        "selection": selection_mode,
    }
    if selection_mode == "selection":
        if selected_saved_selection_id:
            selection_query["saved_selection"] = selected_saved_selection_id
        selection_query["athletes"] = [str(athlete_id) for athlete_id in sorted(selected_athlete_ids)]
    selection_url = f"{reverse('daily_overview')}?{urlencode(selection_query, doseq=True)}"
    day_nav_query = dict(selection_query)
    if show_results:
        day_nav_query["ok"] = "1"
    previous_day_query = dict(day_nav_query)
    previous_day_query["date"] = (d - timedelta(days=1)).isoformat()
    next_day_query = dict(day_nav_query)
    next_day_query["date"] = (d + timedelta(days=1)).isoformat()

    return render(request, "core/daily_overview.html", {
        "rows": rows,
        "date": d,
        "date_value": date_value,
        "slot_filter": slot_filter,
        "selection_mode": selection_mode,
        "general_plan_choices": general_plan_choices,
        "all_athletes": all_athletes,
        "selected_athlete_ids": selected_athlete_ids,
        "dco_saved_selections": dco_saved_selections,
        "selected_saved_selection_id": selected_saved_selection_id,
        "show_results": show_results,
        "show_am": slot_filter in {"am", "both"},
        "show_pm": slot_filter in {"pm", "both"},
        "show_session_km": coach_settings.see_session_km,
        "selection_url": selection_url,
        "previous_day_url": f"{reverse('daily_overview')}?{urlencode(previous_day_query, doseq=True)}",
        "next_day_url": f"{reverse('daily_overview')}?{urlencode(next_day_query, doseq=True)}",
    })


RELATIVE_VITAL_COLUMNS = (
    {"key": "sleep_hours", "label": "Sleep length", "suffix": " h"},
    {"key": "sleep_quality", "label": "Sleep quality", "suffix": ""},
    {"key": "morning_hr", "label": "Morning HR", "suffix": ""},
    {"key": "hrv", "label": "HRV", "suffix": ""},
)


def _relative_vital_rows(athletes, visible_athlete_ids, current_time, as_of_date=None):
    """Build the relative-extreme cells used by Vitals and Quick Coach Report."""
    vital_columns = [dict(column) for column in RELATIVE_VITAL_COLUMNS]
    vitals_today = as_of_date or (
        current_time.date() - timedelta(days=1) if current_time.hour < 8 else current_time.date()
    )
    vitals_window_start = vitals_today - timedelta(days=13)
    vital_values = {}
    vital_dates = {}
    if visible_athlete_ids:
        for vital in AthleteDailyVital.objects.filter(
            athlete_id__in=visible_athlete_ids,
            date__range=(vitals_window_start, vitals_today),
        ).only("athlete_id", "date", *(column["key"] for column in vital_columns)):
            for column in vital_columns:
                value = getattr(vital, column["key"], None)
                if value is not None:
                    vital_values.setdefault(vital.athlete_id, {}).setdefault(column["key"], []).append(float(value))
                    vital_dates.setdefault(vital.athlete_id, {}).setdefault(column["key"], []).append((float(value), vital.date))

    rows = []
    for athlete in athletes:
        if athlete.id not in visible_athlete_ids:
            continue
        cells = []
        for column in vital_columns:
            values = vital_values.get(athlete.id, {}).get(column["key"], [])
            cell = {"key": column["key"], "label": column["label"], "value": "NA", "range": "", "sample_count": len(values)}
            if len(values) >= 3:
                cell["value"] = f"{sum(values) / len(values):.1f}{column['suffix']}"
                cell["range"] = f"{min(values):.1f}–{max(values):.1f}"
                low_color, high_color = ("green", "red") if column["key"] == "morning_hr" else ("red", "green")
                for bound, value, color in (("low", min(values), low_color), ("high", max(values), high_color)):
                    latest = max(day for observed, day in vital_dates[athlete.id][column["key"]] if observed == value)
                    age = (vitals_today - latest).days
                    cell[bound] = f"{value:.1f}"
                    cell[f"{bound}_date"] = latest
                    cell[f"{bound}_class"] = (
                        f"vital-extreme-{color}-{'dark' if age == 0 else 'light'}"
                        if min(values) != max(values) and 0 <= age <= 2 else ""
                    )
            cells.append(cell)
        rows.append({"athlete": athlete, "values": cells})
    return rows, vital_columns, vitals_window_start, vitals_today


TEAM_VITAL_METRICS = {
    "today": "Today",
    "avg3": "3dAVG",
    "avg28": "4wAVG",
    "avg6m": "6mAVG",
    "sd": "SD",
    "range": "Hi-Lo",
    "percentile": "1d%",
}
DEFAULT_TEAM_VITAL_METRICS = ("today", "avg3", "avg28", "range")


def _team_vital_metrics(athletes, visible_ids, end, selected):
    start = _add_months(end, -6)
    observations = {}
    if selected and visible_ids:
        keys = [column["key"] for column in RELATIVE_VITAL_COLUMNS]
        for athlete_id, day, *values in AthleteDailyVital.objects.filter(
            athlete_id__in=visible_ids, date__range=(start, end),
        ).values_list("athlete_id", "date", *keys):
            for key, value in zip(keys, values):
                if value is not None and math.isfinite(value):
                    observations.setdefault((athlete_id, key), []).append((day, float(value)))
    rows = []
    for athlete in athletes:
        if athlete.id not in visible_ids:
            continue
        cells = []
        for column in RELATIVE_VITAL_COLUMNS:
            samples = observations.get((athlete.id, column["key"]), [])
            history = [value for _, value in samples]
            today = next((value for day, value in samples if day == end), None)
            short = [value for day, value in samples if (end - day).days < 3]
            month = [value for day, value in samples if (end - day).days < 28]
            recent = [(day, value) for day, value in samples if (end - day).days < 14]
            avg3 = mean(short) if short else None
            baseline = mean(history) if history else None
            sd = pstdev(history) if len(history) >= 2 else None
            values = {
                "today": today, "avg3": avg3, "avg28": mean(month) if month else None,
                "avg6m": baseline, "sd": sd,
                "percentile": 100 * sum((value < today) + .5 * (value == today) for value in history) / len(history)
                    if today is not None else None,
            }
            for index, metric in enumerate(selected):
                cell = {"value": "NA", "label": column["label"], "key": column["key"],
                        "group_start": index == 0, "sample_count": len(recent) if metric == "range" else None}
                if metric == "range" and len(recent) >= 3:
                    low = min(value for _, value in recent)
                    high = max(value for _, value in recent)
                    cell.update(value=f"{low:.1f}–{high:.1f}", range=True)
                    colors = ("green", "red") if column["key"] == "morning_hr" else ("red", "green")
                    for bound, value, color in zip(("low", "high"), (low, high), colors):
                        latest = max(day for day, observed in recent if observed == value)
                        age = (end - latest).days
                        cell[bound] = f"{value:.1f}"
                        cell[f"{bound}_date"] = latest
                        cell[f"{bound}_class"] = (
                            f"vital-extreme-{color}-{'dark' if age == 0 else 'light'}" if low != high and age <= 2 else ""
                        )
                elif values.get(metric) is not None:
                    if metric == "percentile":
                        cell["value"] = f"{values[metric]:.0f}%"
                    else:
                        cell["value"] = f"{values[metric]:.1f}"
                    if metric == "today" and sd:
                        deviation = (today - baseline) / sd
                        if column["key"] == "morning_hr":
                            deviation = -deviation
                        if abs(deviation) >= 1:
                            color = "green" if deviation > 0 else "red"
                            shade = "dark" if abs(deviation) > 2 else "light"
                            cell["today_class"] = f"vital-extreme-{color}-{shade}"
                cells.append(cell)
        if any(cell["value"] != "NA" for cell in cells):
            rows.append({"athlete": athlete, "values": cells})
    return rows, start


def _clean_team_vital_metrics(values):
    return list(dict.fromkeys(key for key in values if key in TEAM_VITAL_METRICS))[:4]


def _lactate_profile_watch_reps(athlete, measurements):
    session_keys = {(day, index) for day, index, _ in measurements}
    slots = TrainingSlot.objects.filter(
        athlete=athlete, plan__owner=athlete.owner,
        date__in={day for day, _ in session_keys}, slot_index__in=(1, 2),
    ).select_related("plan")
    candidates = {}
    for slot in slots:
        key = (slot.date, slot.slot_index)
        if key in session_keys:
            candidates.setdefault(key, []).append(slot)

    reps = {}
    for key, matching in candidates.items():
        flex = [slot for slot in matching if _is_flex_planner_plan(slot.plan)]
        eligible = flex or matching
        if len(eligible) != 1:
            continue
        slot = eligible[0]
        if slot.source == "planned" and isinstance(slot.watch_training_snapshot, dict):
            slot = _clone_slot_for_display(slot)
        if isinstance(slot.watch_main_reps, list):
            reps[key] = slot.watch_main_reps
    return reps


def _lactate_with_watch_fields(row, reps):
    number = row.get("rep")
    if type(number) is not int or not 1 <= number <= len(reps) or not isinstance(reps[number - 1], dict):
        return row
    watch = reps[number - 1]
    result = row.copy()
    for field, key in (
        ("length", "distance_m"), ("speed", "pace_seconds_per_km"), ("hr", "average_hr"), ("end_hr", "hr_tail"),
    ):
        value = watch.get(key)
        if result.get(field) or type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            continue
        rounded = math.floor(value + .5)
        if rounded:
            result[field] = f"{rounded // 60}:{rounded % 60:02d}" if field == "speed" else str(rounded)
    return result


def _lactate_color(value):
    try:
        amount = float(value.replace(",", "."))
    except ValueError:
        return ""
    if math.isfinite(amount) and amount >= 0:
        return ("gray", "pink", "red", "green", "blue")[
            (amount >= 1) + (amount > 2) + (amount > 4) + (amount >= 8)
        ]
    return ""


def _lactate_zone_labels(athlete):
    def threshold(text, default):
        match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(?:mmol\s*/\s*l)?\s*", text or "", re.I)
        return match[1] if match else default

    lt1 = threshold(athlete.lactate_lt1, "2.0")
    lt2 = threshold(athlete.lactate_lt2, "4.0")
    return [("gray", "0–1"), ("pink", f"1–{lt1}"), ("red", f"{lt1}–{lt2}"),
            ("green", f"{lt2}–8"), ("blue", "8+")]


@login_required
@require_http_methods(["GET", "POST"])
def daily_overview_other_view(request):
    """Show the staff overview landing page or one of its all-athlete views."""
    if request.method == "POST":
        if not (request.user.is_staff or request.user.is_superuser):
            return HttpResponse("Not allowed", status=403)
        if request.POST.get("action") != "save_vital_metrics":
            return HttpResponse("Unknown action", status=400)
        metrics = _clean_team_vital_metrics(request.POST.getlist("metric"))
        settings, _ = CoachSettings.objects.get_or_create(user=request.user)
        if settings.team_vital_metrics != metrics:
            settings.team_vital_metrics = metrics
            settings.save(update_fields=["team_vital_metrics", "updated_at"])
        return redirect(f"{reverse('daily_overview_other')}?view=vitals")

    current_time = timezone.localtime()
    today = current_time.date()
    window_start = today - timedelta(days=9)
    window_end = today
    today_slots_available = {
        1: current_time.time() >= time(12, 0),
        2: current_time.time() >= time(21, 0),
    }
    active_coach = _active_coach_user(request)
    requested_view = request.GET.get("view", "").strip().lower()
    if requested_view == "lactate_profile" and not (request.user.is_staff or request.user.is_superuser):
        return HttpResponseForbidden("Not allowed")
    athletes = list(_filter_owned(Athlete.objects.select_related("owner").order_by("name", "pk"), request))
    # Keep links/bookmarks using the old ?vital=... URL working.
    if requested_view not in {"vitals", "information_quality", "injury_issues", "quick_coach_report", "log", "lactate_profile"}:
        requested_view = "vitals" if request.GET.get("vital") else ""
    if not requested_view:
        return render(request, "core/daily_overview_other.html", {
            "overview_mode": "",
            "athletes": athletes,
        })

    athlete_ids = [athlete.id for athlete in athletes]
    training_visible_athlete_ids = {
        athlete.id
        for athlete in athletes
        if evaluation_visibility_for_request(request, athlete.owner)["training"]
    }
    if requested_view == "lactate_profile":
        from core.models import EvaluationLactateLog

        since = _add_months(today, -12)
        counts = {
            athlete.pk: 0 for athlete in athletes
            if athlete.pk in training_visible_athlete_ids and athlete.training_reports_enabled
        }
        def measurements(rows):
            return (
                row for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict) and isinstance(row.get("lactate"), str) and row["lactate"].strip()
            )

        if "athlete" in request.GET:
            athlete_id = _parse_int(request.GET["athlete"])
            selected = next((athlete for athlete in athletes if athlete.pk == athlete_id), None)
            if selected is None or selected.pk not in counts:
                return HttpResponse(status=404)
            logs = EvaluationLactateLog.objects.filter(athlete_id=selected.pk).order_by("-date", "-slot_index")
            if "session" in request.GET:
                try:
                    session_day = date.fromisoformat(request.GET["session"])
                except ValueError:
                    return HttpResponseBadRequest("Invalid session date")
                session_slot = _parse_int(request.GET.get("slot", ""))
                if session_slot not in (1, 2):
                    return HttpResponseBadRequest("Invalid session")
                entries = logs.filter(date=session_day, slot_index=session_slot).values_list("rows", flat=True).first()
                if not any(measurements(entries)):
                    return HttpResponse(status=404)
                from core.injury_overview import training_for_session

                return JsonResponse({"segments": training_for_session(
                    selected, session_day, session_slot, prefer_recorded=True,
                )})
            rows = [
                (day, slot, row)
                for day, slot, entries in logs.values_list("date", "slot_index", "rows").iterator()
                for row in sorted(measurements(entries), key=lambda row: row["rep"] if type(row.get("rep")) is int else 0,
                                  reverse=True)
            ]
            watch_reps = _lactate_profile_watch_reps(selected, rows)
            return render(request, "core/daily_overview_other.html", {
                "overview_mode": "lactate_detail",
                "lactate_athlete": selected,
                "lactate_zones": _lactate_zone_labels(selected),
                "lactate_measurements": [
                    (day, slot, {**_lactate_with_watch_fields(row, watch_reps.get((day, slot), [])),
                                 "color": _lactate_color(row["lactate"])})
                    for day, slot, row in rows
                ],
            })
        logs = EvaluationLactateLog.objects.filter(athlete_id__in=counts, date__range=(since, today))
        for athlete_id, rows in logs.values_list("athlete_id", "rows").iterator():
            counts[athlete_id] += sum(1 for _ in measurements(rows))
        return render(request, "core/daily_overview_other.html", {
            "overview_mode": requested_view,
            "lactate_since": since,
            "lactate_until": today,
            "lactate_rows": [(athlete, counts.get(athlete.pk)) for athlete in athletes],
        })

    visible_vital_athlete_ids = {
        athlete.id
        for athlete in athletes
        if evaluation_visibility_for_request(request, athlete.owner)["vitals"]
    }
    quick_report = requested_view == "quick_coach_report"
    if quick_report:
        report_periods = (24, 48, 72, 120)
        requested_hours = request.GET.get("hours", "48")
        report_hours = next((hours for hours in report_periods if str(hours) == requested_hours), 48)
        window_start = today - timedelta(days=4)
        window_end = today
        report_until = timezone.now()
        report_since = report_until - timedelta(hours=report_hours)
        evaluation_first_date = current_time.date() - timedelta(days=(report_hours // 24) - 1)
        visible_training_report_ids = {
            athlete.id for athlete in athletes
            if athlete.id in training_visible_athlete_ids and athlete.training_reports_enabled
        }
        report_evaluations = AthleteDayCheck.objects.filter(
            athlete_id__in=visible_training_report_ids,
            updated_at__range=(report_since, report_until),
            date__range=(evaluation_first_date, today),
            slot_index__in=(1, 2),
        )
        if "training_evaluation" in request.GET:
            evaluation_id = _parse_int(request.GET["training_evaluation"])
            check = get_object_or_404(
                report_evaluations.select_related("athlete__owner"), pk=evaluation_id,
            )
            if len((check.comment or "").strip()) <= 30:
                return HttpResponse(status=404)
            from core.injury_overview import training_for_evaluation
            return JsonResponse({"segments": training_for_evaluation(check)})
        current_vitals_date = current_time.date() - timedelta(days=1) if current_time.hour < 8 else current_time.date()
        first_vitals_date = current_vitals_date - timedelta(days=(report_hours // 24) - 1)
        snapshot_dates_by_athlete = {}
        for event in (
            AthleteActivityEvent.objects.filter(
                athlete_id__in=visible_vital_athlete_ids,
                category=AthleteActivityEvent.CATEGORY_VITALS,
                occurred_at__gte=report_since,
                occurred_at__lte=report_until,
            ).only("athlete_id", "occurred_at", "metadata")
        ):
            try:
                snapshot_date = date.fromisoformat(str((event.metadata or {}).get("date", "")))
            except ValueError:
                snapshot_date = timezone.localtime(event.occurred_at).date()
            if first_vitals_date <= snapshot_date <= current_vitals_date:
                snapshot_dates_by_athlete.setdefault(event.athlete_id, set()).add(snapshot_date)
        score_by_class = {
            "vital-extreme-red-dark": -3,
            "vital-extreme-red-light": -1,
            "vital-extreme-green-dark": 3,
            "vital-extreme-green-light": 1,
        }
        report_rows = {
            athlete.id: {"athlete": athlete, "vitals": [], "evaluations": [], "missed": 0}
            for athlete in athletes
        }
        for snapshot_date in sorted({day for days in snapshot_dates_by_athlete.values() for day in days}):
            snapshot_rows, _, _, _ = _relative_vital_rows(
                athletes, visible_vital_athlete_ids, current_time, as_of_date=snapshot_date,
            )
            for row in snapshot_rows:
                athlete_id = row["athlete"].id
                if snapshot_date not in snapshot_dates_by_athlete.get(athlete_id, set()):
                    continue
                score = sum(
                    score_by_class.get(cell.get(class_key, ""), 0)
                    for cell in row["values"]
                    for class_key in ("low_class", "high_class")
                )
                if score <= -5:
                    report_rows[athlete_id]["vitals"].append({"score": score, "date": snapshot_date})
        fitness_colors = {
            AthleteDayCheck.PAIN_NONE: "green",
            AthleteDayCheck.PAIN_SOME: "yellow",
            AthleteDayCheck.PAIN_SERIOUS: "red",
        }
        for check in report_evaluations.order_by("date", "slot_index"):
            evaluation_text = (check.comment or "").strip()
            if len(evaluation_text) <= 30:
                continue
            report_rows[check.athlete_id]["evaluations"].append({
                "date": check.date,
                "slot_label": "AM" if check.slot_index == 1 else "PM",
                "color": fitness_colors.get(check.pain, "unknown"),
                "evaluation_text": evaluation_text,
                "id": check.id,
            })
    if requested_view == "log":
        if not _is_coach_user(request.user):
            return HttpResponseForbidden("The activity log is available to staff only.")

        log_until = timezone.now()
        log_since = log_until - timedelta(hours=24)
        visible_week_athlete_ids = {
            athlete.id
            for athlete in athletes
            if evaluation_visibility_for_request(request, athlete.owner)["week"]
            and athlete.week_report_enabled
        }
        visible_training_report_ids = {
            athlete.id
            for athlete in athletes
            if athlete.id in training_visible_athlete_ids and athlete.training_reports_enabled
        }
        activity_events = []
        for event in (
            AthleteActivityEvent.objects
            .filter(athlete_id__in=athlete_ids, occurred_at__gte=log_since, occurred_at__lte=log_until)
            .select_related("athlete", "actor")
        ):
            if event.category == AthleteActivityEvent.CATEGORY_VITALS and event.athlete_id not in visible_vital_athlete_ids:
                continue
            if event.category == AthleteActivityEvent.CATEGORY_EVALUATION and event.athlete_id not in visible_training_report_ids:
                continue
            if event.category == AthleteActivityEvent.CATEGORY_WEEK_REPORT and event.athlete_id not in visible_week_athlete_ids:
                continue
            event.context_label = " · ".join(
                str(event.metadata.get(key))
                for key in ("date", "slot", "week_start", "activity_date")
                if event.metadata.get(key)
            )
            if event.actor_id:
                event.actor_label = event.actor.get_full_name().strip() or event.actor.get_username()
            else:
                event.actor_label = ""
            activity_events.append(event)
        return render(request, "core/daily_overview_other.html", {
            "overview_mode": "log",
            "activity_events": activity_events,
            "log_since": log_since,
            "log_until": log_until,
        })
    if requested_view == "injury_issues":
        from core.models import InjuryIssueComment
        from core.coach_identity import decorate_coach_comment
        from django.db.models import F, Window
        from django.db.models.functions import RowNumber
        visible_ids = {a.id for a in athletes if a.id in training_visible_athlete_ids
                       and a.training_reports_enabled}
        can_comment = _is_coach_user(request.user) and _active_coach_access_label(request) != "view"
        if request.method == "POST":
            if not (request.POST.get("athlete_id") or "").isdigit():
                return HttpResponse("Invalid athlete.", status=400)
            athlete = get_object_or_404(Athlete, id=_parse_int(request.POST.get("athlete_id")), id__in=visible_ids)
            if not can_comment:
                return HttpResponseForbidden("You cannot edit these coach comments.")
            text = (request.POST.get("comment") or "").strip()
            if len(text) > 5000:
                return HttpResponse("Comment is too long.", status=400)
            if text:
                InjuryIssueComment.objects.update_or_create(athlete=athlete, coach=request.user, defaults={"comment":text})
            else:
                InjuryIssueComment.objects.filter(athlete=athlete, coach=request.user).delete()
            return redirect(f"{reverse('daily_overview_other')}?view=injury_issues")
        if request.GET.get("training_evaluation"):
            if not request.GET["training_evaluation"].isdigit():
                return HttpResponse("Invalid evaluation.", status=400)
            check = get_object_or_404(AthleteDayCheck.objects.select_related("athlete__owner"),
                                      pk=_parse_int(request.GET.get("training_evaluation")),
                                      athlete_id__in=visible_ids, date__lte=today)
            from core.injury_overview import training_for_evaluation
            return JsonResponse({"segments":training_for_evaluation(check)})
        comments_by_athlete, own_comments = {}, {}
        for item in InjuryIssueComment.objects.filter(athlete_id__in=visible_ids).select_related("coach"):
            decorate_coach_comment(item)
            comments_by_athlete.setdefault(item.athlete_id, []).append(item)
            if item.coach_id == request.user.id:
                own_comments[item.athlete_id] = item.comment
        latest = AthleteDayCheck.objects.filter(athlete_id__in=visible_ids, date__lte=today).annotate(
            clean_comment=Trim("comment"),
        ).filter(Q(checked=True) | ~Q(status="") | Q(rpe__isnull=False)
                 | ~Q(pain="") | ~Q(clean_comment="")).annotate(
            recent_number=Window(expression=RowNumber(), partition_by=[F("athlete_id")],
                                 order_by=[F("date").desc(), F("slot_index").desc(), F("id").desc()]),
        ).filter(recent_number__lte=25).order_by("athlete_id", "date", "slot_index", "id")
        indicators = {}
        states = {AthleteDayCheck.PAIN_NONE: ("green", "Fit"),
                  AthleteDayCheck.PAIN_SOME: ("yellow", "Some issue"),
                  AthleteDayCheck.PAIN_SERIOUS: ("red", "Serious issue")}
        for check in latest:
            color, label = states.get(check.pain, ("unknown", "Not provided"))
            slot_label = "AM" if check.slot_index == 1 else "PM"
            indicators.setdefault(check.athlete_id, []).append({
                "color": color, "label": f"{check.date:%d-%m-%Y} {slot_label}: {label}",
                "evaluation": True, "comment": check.comment, "status": check.effective_status,
                "status_label": dict(AthleteDayCheck.STATUS_CHOICES).get(check.effective_status, "—"),
                "rpe": check.rpe,
                "training_url": f"{reverse('daily_overview_other')}?view=injury_issues&training_evaluation={check.id}",
            })
        rows = []
        for athlete in athletes:
            dots = indicators.get(athlete.id, [])
            history = [{"color": "unknown", "label": "No evaluation"}]*(25-len(dots)) + dots
            rows.append({"athlete": athlete, "visible": athlete.id in visible_ids,
                         "comments":comments_by_athlete.get(athlete.id, []),
                         "own_comment":own_comments.get(athlete.id, ""), "can_comment":can_comment and athlete.id in visible_ids,
                         "dots": history[-5:], "history_dots": history})
        return render(request, "core/daily_overview_other.html", {
            "overview_mode": requested_view, "injury_rows": rows,
        })
    plans = list(
        _filter_owned(TrainingPlan.objects.exclude(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by("name"), request)
        .exclude(name__startswith="Flex Planner")
    )
    if quick_report:
        flex_owner_by_athlete = {
            athlete.id: active_coach.id if active_coach.is_staff else athlete.owner_id
            for athlete in athletes if athlete.id in visible_training_report_ids
        }
        flex_plan_by_owner = {}
        for plan in TrainingPlan.objects.filter(
            owner_id__in=set(flex_owner_by_athlete.values()), name__startswith="Flex Planner",
        ).order_by("id"):
            flex_plan_by_owner.setdefault(plan.owner_id, plan)
        flex_plan_by_athlete = {
            athlete_id: flex_plan_by_owner.get(owner_id)
            for athlete_id, owner_id in flex_owner_by_athlete.items()
        }
    else:
        flex_plan_by_athlete = {
            athlete.id: _get_athlete_year_flex_plan(active_coach, athlete, window_start, window_end)
            for athlete in athletes
        }
    flex_plan_ids = {plan.id for plan in flex_plan_by_athlete.values() if plan}
    plan_targets = {}
    for plan in plans:
        try:
            plan_targets[plan.id] = set(plan.targeted_athlete_ids())
        except Exception:
            plan_targets[plan.id] = set()

    slot_lookup = {}
    if athlete_ids and (plans or flex_plan_ids):
        for slot in (
            TrainingSlot.objects
            .filter(
                plan_id__in=[plan.id for plan in plans] + list(flex_plan_ids),
                date__range=(window_start, window_end),
                slot_index__in=(1, 2),
            )
            .filter(Q(athlete__isnull=True) | Q(athlete_id__in=athlete_ids))
            .prefetch_related("segments")
        ):
            slot_lookup[(slot.plan_id, slot.athlete_id, slot.date, int(slot.slot_index))] = slot

    base_blocks_by_athlete = {}
    trainer_plan_ids = set()
    if athlete_ids:
        base_slot_qs = AthleteBasePlanningSlot.objects.select_related("trainer_plan").order_by("weekday", "slot_index")
        for block in (
            AthleteBasePlanningBlock.objects
            .filter(athlete_id__in=athlete_ids, planning_kind=AthleteBasePlanningBlock.KIND_BASE)
            .prefetch_related(Prefetch("slots", queryset=base_slot_qs, to_attr="_prefetched_base_slots"))
            .order_by("athlete_id", "sort_order", "start_month", "start_day", "id")
        ):
            base_blocks_by_athlete.setdefault(block.athlete_id, []).append(block)
            for base_slot in getattr(block, "_prefetched_base_slots", []):
                if base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER and base_slot.trainer_plan_id:
                    trainer_plan_ids.add(base_slot.trainer_plan_id)

    trainer_slot_lookup = {}
    if trainer_plan_ids:
        for slot in (
            TrainingSlot.objects
            .filter(
                plan_id__in=trainer_plan_ids,
                athlete__isnull=True,
                date__range=(window_start, window_end),
                slot_index__in=(1, 2),
            )
            .prefetch_related("segments")
        ):
            trainer_slot_lookup[(slot.plan_id, slot.date, int(slot.slot_index))] = slot

    check_lookup = {
        (check.athlete_id, check.date, int(check.slot_index or 1)): check
        for check in AthleteDayCheck.objects.filter(
            athlete_id__in=athlete_ids,
            date__range=(window_start, window_end),
        )
        if check.athlete_id in training_visible_athlete_ids
    }

    def effective_slot_for(athlete, day, slot_index):
        """Match AYC precedence, including an empty Flex override hiding a plan."""
        slot = direct_slot_for(athlete, day, slot_index)
        flex_plan = flex_plan_by_athlete.get(athlete.id)
        flex_override = slot_lookup.get((flex_plan.id, athlete.id, day, slot_index)) if flex_plan else None
        if flex_override is not None:
            if _slot_is_visually_empty(flex_override):
                if not _slot_has_race(slot):
                    return None, True
            else:
                return flex_override, False
        return slot, False

    def direct_slot_for(athlete, day, slot_index):
        for plan in plans:
            if athlete.id not in plan_targets.get(plan.id, set()):
                continue
            if plan.start_date and plan.start_date > day:
                continue
            if plan.end_date and plan.end_date < day:
                continue
            return (
                slot_lookup.get((plan.id, athlete.id, day, slot_index))
                or slot_lookup.get((plan.id, None, day, slot_index))
            )
        return None

    def planned_slot_for(athlete, day, slot_index):
        slot, flex_blocks_base = effective_slot_for(athlete, day, slot_index)
        if not slot and not flex_blocks_base:
            base_slot = _base_planning_slot_for_day(
                base_blocks_by_athlete, athlete.id, day, slot_index
            )
            if base_slot:
                if base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINING:
                    slot = _virtual_slot_from_base_training(base_slot.training_text, base_slot.running_zero_zone)
                elif base_slot.mode == AthleteBasePlanningSlot.MODE_TRAINER:
                    slot = trainer_slot_lookup.get((base_slot.trainer_plan_id, day, slot_index))
        return None if _slot_is_off_only(slot) else slot

    if quick_report:
        completed_days = [window_start + timedelta(days=offset) for offset in range(4)]
        for athlete in athletes:
            if athlete.id not in visible_training_report_ids:
                continue
            if any(
                check.effective_status
                for day in (*completed_days, today)
                for slot_index in (1, 2)
                if (check := check_lookup.get((athlete.id, day, slot_index)))
            ):
                continue
            for day in completed_days:
                for slot_index in (1, 2):
                    slot = planned_slot_for(athlete, day, slot_index)
                    if slot and not _slot_is_visually_empty(slot):
                        report_rows[athlete.id]["missed"] += 1
        for row in report_rows.values():
            row["vitals"].sort(key=lambda vital: vital["date"], reverse=True)
        return render(request, "core/daily_overview_other.html", {
            "overview_mode": requested_view,
            "report_hours": report_hours,
            "report_periods": report_periods,
            "report_rows": [
                row for row in report_rows.values() if row["vitals"] or row["evaluations"] or row["missed"]
            ],
        })

    # Last filled calendar date, including entries older than the ten-day score window.
    last_vital_dates = dict(
        AthleteDailyVital.objects.filter(
            athlete_id__in=visible_vital_athlete_ids, date__lte=today,
        ).filter(
            Q(sleep_hours__isnull=False) | Q(sleep_quality__isnull=False)
            | Q(morning_hr__isnull=False) | Q(hrv__isnull=False)
        ).values("athlete_id").annotate(last=Max("date")).values_list("athlete_id", "last")
    )
    last_evaluation_dates = dict(
        AthleteDayCheck.objects.filter(
            athlete_id__in=training_visible_athlete_ids, date__lte=today,
        ).annotate(clean_comment=Trim("comment")).filter(
            Q(checked=True) | ~Q(status="") | Q(rpe__isnull=False)
            | ~Q(pain="") | ~Q(clean_comment="")
        ).values("athlete_id").annotate(last=Max("date")).values_list("athlete_id", "last")
    )

    def last_date_label(dates, athlete_id):
        last = dates.get(athlete_id)
        return last.strftime("%d-%m-%Y") if last else "—"

    vital_completion_counts = {}
    if visible_vital_athlete_ids:
        for vital in AthleteDailyVital.objects.filter(
            athlete_id__in=visible_vital_athlete_ids,
            date__range=(window_start, window_end),
        ).only("athlete_id", "sleep_hours", "sleep_quality", "morning_hr", "hrv"):
            vital_completion_counts[vital.athlete_id] = vital_completion_counts.get(vital.athlete_id, 0) + sum(
                getattr(vital, field) is not None
                for field in ("sleep_hours", "sleep_quality", "morning_hr", "hrv")
            )

    counts = []
    for athlete in athletes:
        pending = 0
        evaluated = 0
        can_view_evaluations = (
            athlete.id in training_visible_athlete_ids
            and getattr(athlete, "training_reports_enabled", True)
        )
        if can_view_evaluations:
            for offset in range((window_end - window_start).days + 1):
                day = window_start + timedelta(days=offset)
                for slot_index in (1, 2):
                    if day == today and not today_slots_available[slot_index]:
                        continue
                    slot = planned_slot_for(athlete, day, slot_index)
                    if slot and not _slot_is_visually_empty(slot):
                        check = check_lookup.get((athlete.id, day, slot_index))
                        if check and check.has_evaluation:
                            evaluated += 1
                        else:
                            pending += 1

        total_sessions = pending + evaluated
        if can_view_evaluations:
            pending_count = pending
            evaluated_count = evaluated
            evaluation_percentage = round(evaluated * 100 / total_sessions) if total_sessions else None
            evaluation_tooltip = f"Open: {pending} · Evaluated: {evaluated} · Last: {last_date_label(last_evaluation_dates, athlete.id)}"
            if pending == 0:
                color = "green"
            elif pending == 1:
                color = "yellow"
            elif pending <= 3:
                color = "orange"
            else:
                color = "red"
            if evaluated >= 3:
                evaluated_color = "green"
            elif evaluated > 0:
                evaluated_color = "orange"
            else:
                evaluated_color = "red"
        else:
            # Without access to the reports, treating every planned session as
            # open would produce a misleading count (and reveal report state).
            pending_count = evaluated_count = None
            evaluation_percentage = None
            evaluation_tooltip = ""
            color = evaluated_color = ""
        can_view_vitals = athlete.id in visible_vital_athlete_ids
        vitals_filled = vital_completion_counts.get(athlete.id, 0) if can_view_vitals else None
        active_date = timezone.localtime(athlete.last_active_at).date() if athlete.last_active_at else None
        last_active_color = "green" if active_date == today else "orange" if active_date == today - timedelta(days=1) else "red"
        counts.append({
            "athlete": athlete,
            "last_active_at": athlete.last_active_at,
            "last_active_color": last_active_color,
            "pending_count": pending_count,
            "color": color,
            "evaluated_count": evaluated_count,
            "evaluated_color": evaluated_color,
            "evaluation_percentage": evaluation_percentage,
            "evaluation_total": total_sessions if can_view_evaluations else None,
            "evaluation_tooltip": evaluation_tooltip,
            "vitals_filled": vitals_filled,
            "vitals_total": 40 if can_view_vitals else None,
            "vitals_percentage": round(vitals_filled * 100 / 40) if can_view_vitals and evaluation_percentage is not None else None,
            "vitals_tooltip": f"Filled: {vitals_filled} / 40 · Last: {last_date_label(last_vital_dates, athlete.id)}" if can_view_vitals else "",
        })

    information_quality_all = {}
    for key in ("evaluation_percentage", "vitals_percentage"):
        values = [row[key] for row in counts if row[key] is not None]
        information_quality_all[key] = round(sum(values) / len(values)) if values else None

    if requested_view == "information_quality" and request.GET.get("show_na") != "1":
        counts = [row for row in counts if row['evaluation_percentage'] is not None]

    vitals_today = today - timedelta(days=current_time.hour < 8)
    vitals_window_start = None
    requested_metrics = DEFAULT_TEAM_VITAL_METRICS
    if requested_view == "vitals":
        if "metrics" in request.GET or "metric" in request.GET:
            requested_metrics = request.GET.getlist("metric")
        else:
            saved_metrics = CoachSettings.objects.filter(user=request.user).values_list("team_vital_metrics", flat=True).first()
            if isinstance(saved_metrics, list):
                requested_metrics = saved_metrics
    selected_metrics = _clean_team_vital_metrics(requested_metrics)
    metric_options = [{"key": key, "label": label, "selected": key in selected_metrics}
                      for key, label in TEAM_VITAL_METRICS.items()]
    active_metrics = [option for option in metric_options if option["selected"]]
    selected_metrics = [option["key"] for option in active_metrics]
    vital_rows = []
    if requested_view == "vitals":
        vital_rows, vitals_window_start = _team_vital_metrics(
            athletes, visible_vital_athlete_ids, vitals_today, selected_metrics,
        )

    # Meeting requests are private to the athlete's main coach. Delegated
    # coaches may see only the standard data permitted by their access level.
    coach_user = _active_coach_user(request)
    owned_meeting_requests = list(
        Athlete.objects.filter(owner=coach_user, meeting_requested_at__isnull=False)
        .order_by("name")
    )
    for athlete in owned_meeting_requests:
        age_days = max(0, (today - timezone.localtime(athlete.meeting_requested_at).date()).days)
        athlete.meeting_request_age_days = age_days
        athlete.meeting_request_color = "green" if age_days <= 2 else "orange" if age_days <= 5 else "red"

    return render(request, "core/daily_overview_other.html", {
        "athlete_rows": counts,
        "information_quality_all": information_quality_all,
        "window_start": window_start,
        "window_end": window_end,
        "vital_rows": vital_rows,
        "vital_columns": RELATIVE_VITAL_COLUMNS,
        "metric_options": metric_options,
        "active_metrics": active_metrics,
        "metric_count": len(active_metrics),
        "metric_colspan": 1 + len(RELATIVE_VITAL_COLUMNS) * len(active_metrics),
        "show_na": request.GET.get("show_na") == "1",
        "vitals_window_start": vitals_window_start,
        "vitals_window_end": vitals_today,
        "meeting_requests": owned_meeting_requests,
        "overview_mode": requested_view,
    })

"""Athlete-owned Garmin OAuth and explicit AI consent."""
import base64
import hashlib
import secrets
import json
import math
import logging
import hmac
from datetime import datetime, timedelta, timezone as datetime_timezone
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import csrf_exempt

from core.garmin_attribution import device_name, fit_garmin_label, garmin_label
from core.models import Athlete, GarminAuthorizationAttempt, GarminConnection, GarminActivitySummary
from core.views.oura import _athlete_user, apply_oura_vitals_suggestions

logger = logging.getLogger(__name__)

CONSENT_VERSION = "garmin-ai-2026-10-31"
TOKEN_URL = "https://diauth.garmin.com/di-oauth2-service/oauth/token"
REGISTRATION_URL = "https://apis.garmin.com/wellness-api/rest/user/registration"


def configured():
    return bool(settings.GARMIN_CLIENT_ID and settings.GARMIN_CLIENT_SECRET and settings.GARMIN_REDIRECT_URI)


def receiver_key():
    """Separate, unguessable receiver credential, derived from existing secrets."""
    if not configured():
        return ""
    return hmac.new(settings.GARMIN_CLIENT_SECRET.encode(),
                    ("mila-garmin-push-v1:" + settings.SECRET_KEY).encode(), hashlib.sha256).hexdigest()


def health_receiver_key():
    """Use a credential separate from the activity receiver."""
    if not configured():
        return ""
    return hmac.new(settings.GARMIN_CLIENT_SECRET.encode(),
                    ("mila-garmin-health-push-v1:" + settings.SECRET_KEY).encode(), hashlib.sha256).hexdigest()


def _health_number(value, *, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if not math.isfinite(value) or value < minimum or value > maximum:
        return None
    return value


def _health_suggestion(kind, item):
    """Validate one Garmin Health summary and retain only the four MiLa vitals."""
    if not isinstance(item, dict):
        raise ValueError()
    user_id = item.get("userId")
    day = item.get("calendarDate")
    if not isinstance(user_id, str) or not user_id or len(user_id) > 128:
        raise ValueError()
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValueError() from None

    suggestion = {"day": day}
    if kind == "sleeps":
        duration = _health_number(item.get("durationInSeconds"), minimum=0, maximum=86_400)
        if duration is not None:
            suggestion["sleep_hours"] = round(duration / 3600, 2)
        score = item.get("overallSleepScore")
        score_value = score.get("value") if isinstance(score, dict) else None
        score_value = _health_number(score_value, minimum=1, maximum=100)
        if score_value is not None:
            suggestion["sleep_quality"] = round(score_value / 10, 1)
    elif kind == "hrv":
        value = _health_number(item.get("lastNightAvg"), minimum=0, maximum=1000)
        if value is not None:
            suggestion["hrv"] = round(value)
    elif kind == "dailies":
        value = _health_number(item.get("restingHeartRateInBeatsPerMinute"), minimum=1, maximum=300)
        if value is not None:
            suggestion["morning_hr"] = round(value)
    else:
        raise ValueError()
    return user_id, suggestion


@csrf_exempt
@require_POST
def garmin_health_push_view(request, key):
    """Receive Garmin Push health summaries and fill only empty daily-vital fields."""
    from django.core.exceptions import RequestDataTooBig
    expected = health_receiver_key()
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        return HttpResponseForbidden()
    try:
        body = request.read(1_000_001)
        if len(body) > 1_000_000:
            return JsonResponse({"error": "Payload too large"}, status=413)
        payload = json.loads(body)
        if not isinstance(payload, dict) or not payload or not set(payload).issubset({"dailies", "hrv", "sleeps"}):
            raise ValueError()
        items = []
        for kind, records in payload.items():
            if not isinstance(records, list) or len(records) > 500:
                raise ValueError()
            items.extend(_health_suggestion(kind, item) for item in records)
    except RequestDataTooBig:
        return JsonResponse({"error": "Payload too large"}, status=413)
    except (json.JSONDecodeError, ValueError, TypeError, OverflowError):
        logger.warning("Garmin health push rejected status=400")
        return JsonResponse({"error": "Invalid health push"}, status=400)

    known_ids = set(GarminConnection.objects.filter(athlete__garmin_connection_enabled=True)
                    .exclude(garmin_user_id=None).values_list("garmin_user_id", flat=True))
    if any(user_id not in known_ids for user_id, _ in items):
        pending = GarminConnection.objects.filter(
            garmin_user_id=None, athlete__garmin_connection_enabled=True,
        ).order_by("pk").first()
        if pending:
            try:
                ensure_user_id(pending)
            except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError, IntegrityError):
                return JsonResponse({"error": "Identity temporarily unavailable"}, status=503)

    grouped = {}
    for user_id, suggestion in items:
        grouped.setdefault(user_id, {}).setdefault(suggestion["day"], {"day": suggestion["day"]}).update(suggestion)
    saved_count = 0
    ignored_count = 0
    for user_id, suggestions_by_day in grouped.items():
        athlete = Athlete.objects.filter(
            garmin_connection_enabled=True, garmin_connection__garmin_user_id=user_id,
        ).first()
        if athlete is None:
            ignored_count += len(suggestions_by_day)
            continue
        saved_count += len(apply_oura_vitals_suggestions(athlete, suggestions_by_day.values()))
    logger.info("Garmin health receipt summaries=%s saved_days=%s ignored_days=%s",
                len(items), saved_count, ignored_count)
    return JsonResponse({"ok": True})


def ensure_user_id(connection):
    """Resolve legacy connections through Garmin itself, never from claimed names."""
    if connection.garmin_user_id:
        return connection.garmin_user_id
    token = connection.access_token
    if connection.token_expires_at and connection.token_expires_at <= timezone.now() + timedelta(seconds=60):
        response = requests.post(TOKEN_URL, data={
            "grant_type": "refresh_token", "refresh_token": connection.refresh_token,
            "client_id": settings.GARMIN_CLIENT_ID, "client_secret": settings.GARMIN_CLIENT_SECRET,
        }, timeout=8)
        response.raise_for_status()
        payload = response.json()
        token = payload["access_token"]
        if not isinstance(token, str) or not token:
            raise ValueError("Missing access token")
        updated = GarminConnection.objects.filter(pk=connection.pk, access_token=connection.access_token,
                                                  athlete__garmin_connection_enabled=True).update(
            access_token=token, refresh_token=payload.get("refresh_token") or connection.refresh_token,
            token_expires_at=timezone.now() + timedelta(seconds=int(payload["expires_in"])),
        )
        if not updated:
            raise ValueError("Connection changed")
    response = requests.get("https://apis.garmin.com/wellness-api/rest/user/id",
                            headers={"Authorization": f"Bearer {token}"}, timeout=8, allow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    user_id = payload.get("userId") if isinstance(payload, dict) else None
    if not isinstance(user_id, str) or not user_id or len(user_id) > 128:
        raise ValueError("Missing Garmin user identity")
    updated = GarminConnection.objects.filter(pk=connection.pk, access_token=token, athlete__garmin_connection_enabled=True).update(garmin_user_id=user_id)
    if not updated:
        raise ValueError("Connection no longer active")
    return user_id


def _push_activity(item, *, details=False):
    """Validate and minimise data before any record is written."""
    if not isinstance(item, dict):
        raise ValueError()
    source = item
    if details:
        summary = item.get("summary")
        if not isinstance(summary, dict):
            raise ValueError()
        item = {**summary, **{key: item[key] for key in ("userId", "activityId", "summaryId") if key in item}}
    user_id = item.get("userId")
    activity_id = item.get("activityId") or item.get("summaryId")
    if not isinstance(user_id, str) or not user_id or len(user_id) > 128:
        raise ValueError()
    if isinstance(activity_id, bool) or not isinstance(activity_id, (str, int)) or not str(activity_id) or len(str(activity_id)) > 128:
        raise ValueError()
    start_value = item["startTimeInSeconds"]
    offset_value = item.get("startTimeOffsetInSeconds", 0)
    if isinstance(start_value, bool) or isinstance(offset_value, bool):
        raise ValueError()
    start = datetime.fromtimestamp(float(start_value), tz=datetime_timezone.utc)
    offset = int(offset_value)
    if abs(offset) > 86400:
        raise ValueError()
    distance = item.get("distanceInMeters")
    if distance is not None:
        if isinstance(distance, bool):
            raise ValueError()
        distance = float(distance)
        if not math.isfinite(distance) or distance < 0:
            raise ValueError()
    duration = item.get("durationInSeconds")
    if duration is not None:
        if isinstance(duration, bool):
            raise ValueError()
        duration = float(duration)
        if not math.isfinite(duration) or duration < 0:
            raise ValueError()
    fields = {"activity_start": start, "activity_date": (start + timedelta(seconds=offset)).date()}
    if distance is not None:
        fields["distance_m"] = distance
    if duration is not None:
        fields["duration_s"] = duration
    model = device_name(item.get("deviceName")) or device_name(source.get("deviceName"))
    if model:
        fields["device_name"] = model
    if details:
        from core.garmin_details import lap_data
        fields["analysis_data"] = lap_data(source)
        fields["analysis_data"]["details_received_at"] = timezone.now().isoformat()
    else:
        from core.cycling_power import cycling, power_fields
        if cycling(item.get("activityType")) and power_fields(item):
            from core.garmin_details import activity_metrics
            fields["analysis_data"] = {"activity_metrics": {**activity_metrics(item, []), **power_fields(item)}}
    return user_id, str(activity_id), fields


def _push_schema_hint(record):
    """Log only known field presence/types/counts, never supplied values or keys."""
    if not isinstance(record, dict):
        return "record_not_object"
    summary = record.get("summary")
    fields = summary if isinstance(summary, dict) else record
    hints = ["summary_object=" + str(isinstance(summary, dict))]
    for name in ("userId", "activityId", "summaryId", "startTimeInSeconds", "distanceInMeters", "durationInSeconds"):
        value = record.get(name, fields.get(name))
        hints.append(name + "=" + ("missing" if value is None else type(value).__name__))
    for name in ("laps", "samples"):
        value = record.get(name)
        hints.append(name + "=" + (str(len(value)) if isinstance(value, list) else "not_list"))
    return " ".join(hints)


@csrf_exempt
@require_POST
def garmin_activity_push_view(request, key):
    """Accept only authenticated Activity Summary PUSH, not arbitrary callback URLs."""
    from django.core.exceptions import RequestDataTooBig
    expected = receiver_key()
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        return HttpResponseForbidden()
    stage, kind, record_index, schema, body_size = "read", "unknown", -1, "none", 0
    try:
        body = request.read(8_000_001)
        body_size = len(body)
        if len(body) > 8_000_000:
            return JsonResponse({"error": "Payload too large"}, status=413)
        if len(body) > 1_000_000 and not body.lstrip().startswith(b'{'):
            return JsonResponse({"error": "Payload too large"}, status=413)
        stage = "json"
        payload = json.loads(body)
        stage = "envelope"
        if not isinstance(payload, dict) or not payload or not set(payload).issubset({"activities", "activityDetails"}):
            raise ValueError()
        if "activityDetails" not in payload and len(body) > 1_000_000:
            return JsonResponse({"error": "Payload too large"}, status=413)
        items = []
        for kind, records in payload.items():
            if not isinstance(records, list) or len(records) > 500:
                raise ValueError()
            stage = "record"
            for record_index, item in enumerate(records):
                schema = _push_schema_hint(item)
                items.append(_push_activity(item, details=kind == "activityDetails"))
    except RequestDataTooBig:
        return JsonResponse({"error": "Payload too large"}, status=413)
    except (ValueError, TypeError, KeyError, OverflowError, OSError) as exc:
        # Never log exception text: it can contain the rejected input value.
        reason = str(exc.args[0]) if exc.args and exc.args[0] in (
            "Missing activity totals", "Invalid activity details", "startTimeInSeconds",
        ) else type(exc).__name__
        safe_kind = kind if kind in ("activities", "activityDetails") else "unsupported"
        logger.warning("Garmin push rejected status=400 stage=%s kind=%s record=%s bytes=%s reason=%s schema=%s",
                       stage, safe_kind, record_index, body_size, reason, schema)
        return JsonResponse({"error": "Invalid activity push"}, status=400)

    known_ids = set(GarminConnection.objects.filter(athlete__garmin_connection_enabled=True)
                    .exclude(garmin_user_id=None).values_list("garmin_user_id", flat=True))
    if any(user_id not in known_ids for user_id, _, _ in items):
        # Upgrade one pre-existing OAuth connection per request; Garmin retries
        # a temporary 503 until all relevant identities are mapped. No guessed matches.
        pending = GarminConnection.objects.filter(garmin_user_id=None,
                    athlete__garmin_connection_enabled=True).order_by("pk").first()
        if pending:
            try:
                ensure_user_id(pending)
            except (requests.RequestException, ValueError, TypeError, KeyError, OverflowError, IntegrityError):
                return JsonResponse({"error": "Identity temporarily unavailable"}, status=503)
            if GarminConnection.objects.filter(garmin_user_id=None, athlete__garmin_connection_enabled=True).exists():
                return JsonResponse({"error": "Preparing existing connections"}, status=503)

    receipts = []
    with transaction.atomic():
        for user_id, activity_id, fields in items:
            # Serialize with disconnect/coach saves on the athlete row.
            athlete = Athlete.objects.select_for_update().filter(
                garmin_connection_enabled=True, garmin_connection__garmin_user_id=user_id,
            ).first()
            ref = hashlib.sha256(activity_id.encode()).hexdigest()[:12]
            if athlete is None:
                receipts.append((ref, "ignored_unknown_or_disabled", 0, 0))
                continue  # Revoked/unknown users must not acquire new data.
            analysis = fields.get("analysis_data")
            if analysis and (analysis.get("activity_metrics") or {}).get("sport"):
                from core.cycling_power import cycling
                metrics = analysis["activity_metrics"]
                if cycling(metrics["sport"]):
                    previous = GarminActivitySummary.objects.filter(
                        athlete=athlete, activity_id=activity_id).values_list("analysis_data", flat=True).first() or {}
                    # Summary and detail notifications can arrive in either order.
                    metrics = {**(previous.get("activity_metrics") or {}), **metrics}
                    fields["analysis_data"] = {**(previous if "details_received_at" not in analysis else {}),
                                               **analysis, "activity_metrics": metrics}
            GarminActivitySummary.objects.update_or_create(athlete=athlete,
                activity_id=activity_id, defaults=fields)
            analysis = fields.get("analysis_data")
            receipts.append((ref, "details_stored" if "details_received_at" in (analysis or {}) else "summary_stored",
                             len((analysis or {}).get("laps", [])), (analysis or {}).get("received_lap_count", 0)))
    # Emit only after the batch committed. References are hashes, never user IDs,
    # names, tokens, coordinates, payloads, or the private receiver URL.
    for ref, outcome, usable, supplied in receipts:
        logger.info("Garmin receipt activity_ref=%s outcome=%s usable_laps=%s supplied_laps=%s",
                    ref, outcome, usable, supplied)
    return JsonResponse({"ok": True})


def ai_allowed(athlete):
    # Query current permissions: a stale athlete instance must not restore consent.
    return bool(athlete and Athlete.objects.filter(
        pk=athlete.pk, garmin_connection_enabled=True,
        garmin_ai_consent_at__isnull=False, garmin_ai_withdrawn_at__isnull=True,
        garmin_ai_consent_version=CONSENT_VERSION,
    ).exists())


def fit_ai_allowed(athlete):
    """FIT consent is independent of Garmin OAuth and its withdrawal."""
    return bool(athlete and Athlete.objects.filter(
        Q(garmin_fit_upload_enabled=True) | Q(coros_connection_enabled=True), pk=athlete.pk,
        fit_ai_consent_at__isnull=False,
        fit_ai_withdrawn_at__isnull=True, fit_ai_consent_version=CONSENT_VERSION).exists())


def revoke_connection(athlete):
    """Block locally first, then best-effort unregister with Garmin."""
    with transaction.atomic():
        Athlete.objects.select_for_update().get(pk=athlete.pk)
        connection = GarminConnection.objects.filter(athlete=athlete).first()
        Athlete.objects.filter(pk=athlete.pk).update(garmin_ai_withdrawn_at=timezone.now())
        GarminConnection.objects.filter(athlete=athlete).delete()
    return unregister_garmin(connection)


def unregister_garmin(connection, timeout=10):
    if not connection:
        return True
    try:
        token = connection.access_token
        if connection.token_expires_at and connection.token_expires_at <= timezone.now():
            refreshed = requests.post(TOKEN_URL, data={
                "grant_type": "refresh_token", "refresh_token": connection.refresh_token,
                "client_id": settings.GARMIN_CLIENT_ID, "client_secret": settings.GARMIN_CLIENT_SECRET,
            }, timeout=timeout)
            refreshed.raise_for_status()
            token = refreshed.json()["access_token"]
        response = requests.delete(REGISTRATION_URL, headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
        return response.status_code in (200, 204, 404)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return False


def _dashboard(status):
    return redirect(f"{reverse('planning_overview')}?section=hardware&garmin={status}")


@login_required(login_url="login")
@require_POST
def garmin_connect_view(request):
    athlete = _athlete_user(request)
    if not athlete or not athlete.garmin_connection_enabled:
        return HttpResponseForbidden()
    if request.POST.get("consent_garmin_data") != "on":
        return _dashboard("consent_required")
    if not configured():
        return _dashboard("not_configured")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    now = timezone.now()
    GarminAuthorizationAttempt.objects.filter(expires_at__lte=now).delete()
    GarminAuthorizationAttempt.objects.update_or_create(athlete=athlete, defaults={
        "user": request.user, "state": state, "verifier": verifier, "code": "",
        "expires_at": now + timedelta(minutes=10), "withdrawn_at": athlete.garmin_ai_withdrawn_at,
        "ai_consent": request.POST.get("consent_garmin_ai") == "on",
    })
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return redirect("https://connect.garmin.com/oauth2Confirm?" + urlencode({
        "response_type": "code", "client_id": settings.GARMIN_CLIENT_ID,
        "redirect_uri": settings.GARMIN_REDIRECT_URI, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }))


@require_GET
def garmin_callback_view(request):
    resume = request.GET.get("resume", "")
    state = resume or request.GET.get("state", "")
    code = request.GET.get("code", "")
    if not state or len(state) > 64 or len(code) > 4096:
        return _dashboard("authorization_failed")
    attempts = GarminAuthorizationAttempt.objects.filter(state=state, expires_at__gt=timezone.now())
    if not request.user.is_authenticated:
        if not resume and code and not request.GET.get("error"):
            attempts.filter(code="").update(code=code)
        destination = _dashboard("session_expired").url
        if attempts.exclude(code="").exists():
            destination = f"{reverse('garmin_callback')}?{urlencode({'resume': state})}"
        response = redirect(f"{reverse('login')}?{urlencode({'next': destination})}")
        response["Referrer-Policy"] = "no-referrer"
        return response
    athlete = _athlete_user(request)
    if not athlete or not athlete.garmin_connection_enabled:
        return HttpResponseForbidden()
    with transaction.atomic():
        pending = attempts.select_for_update().filter(athlete=athlete, user=request.user).first()
        if not pending:
            return _dashboard("session_expired")
        code = pending.code if resume else code
        if request.GET.get("error") or not code or not configured():
            return _dashboard("authorization_failed")
        if pending.withdrawn_at != athlete.garmin_ai_withdrawn_at:
            return _dashboard("authorization_failed")
        pending.delete()
    try:
        response = requests.post(TOKEN_URL, data={
            "grant_type": "authorization_code", "client_id": settings.GARMIN_CLIENT_ID,
            "client_secret": settings.GARMIN_CLIENT_SECRET, "code": code,
            "code_verifier": pending.verifier, "redirect_uri": settings.GARMIN_REDIRECT_URI,
        }, timeout=20)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("access_token"), str) or not payload["access_token"]:
            raise ValueError("Missing access token")
        expires = timezone.now() + timedelta(seconds=max(0, int(payload.get("expires_in", 0))))
    except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError):
        return _dashboard("authorization_failed")
    with transaction.atomic():
        current = Athlete.objects.select_for_update().get(pk=athlete.pk)
        if not current.garmin_connection_enabled or current.garmin_ai_withdrawn_at != pending.withdrawn_at:
            return _dashboard("authorization_failed")
        now = timezone.now()
        GarminConnection.objects.update_or_create(athlete=current, defaults={
            "garmin_user_id": None,
            "access_token": payload["access_token"], "refresh_token": payload.get("refresh_token") or "",
            "token_expires_at": expires, "data_consent_at": now,
        })
        current.garmin_ai_consent_at = now if pending.ai_consent else None
        current.garmin_ai_consent_version = CONSENT_VERSION if pending.ai_consent else ""
        current.garmin_ai_withdrawn_at = None if pending.ai_consent else now
        current.save(update_fields=["garmin_ai_consent_at", "garmin_ai_consent_version", "garmin_ai_withdrawn_at"])
    try:
        ensure_user_id(GarminConnection.objects.get(athlete=athlete))
    except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError, GarminConnection.DoesNotExist, IntegrityError):
        pass  # Connection survives; receiver retries identity resolution.
    return _dashboard("connected")


@login_required
@require_POST
def garmin_withdraw_view(request):
    athlete = _athlete_user(request)
    if not athlete or not athlete.garmin_connection_enabled:
        return HttpResponseForbidden()
    GarminAuthorizationAttempt.objects.filter(athlete=athlete).delete()
    remote_ok = revoke_connection(athlete)
    return _dashboard("disconnected" if remote_ok else "disconnected_remote_pending")


def _coach_garmin_athletes(user):
    from core.views.common import _coach_view_owner_ids

    return Athlete.objects.filter(
        Q(owner=user) | Q(owner_id__in=_coach_view_owner_ids(user), is_private=False),
    )


@login_required
@require_GET
def garmin_connections_view(request):
    from core.access import is_coach_tools_only_user
    from core.views.common import _is_coach_user
    if _athlete_user(request) or not _is_coach_user(request.user) or is_coach_tools_only_user(request.user):
        return HttpResponseForbidden()
    athletes = _coach_garmin_athletes(request.user).annotate(
        garmin_linked=Exists(GarminConnection.objects.filter(athlete_id=OuterRef("pk"))),
    ).only("id", "name", "garmin_connection_enabled").order_by("name", "id")
    from core.views.coach import _is_product_admin
    receiver_url = None
    health_receiver_url = None
    if (request.user.is_superuser or _is_product_admin(request.user)) and configured():
        receiver_url = request.build_absolute_uri(reverse("garmin_activity_push", args=[receiver_key()]))
        health_receiver_url = request.build_absolute_uri(reverse("garmin_health_push", args=[health_receiver_key()]))
    response = render(request, "core/garmin_connections.html", {
        "athletes": athletes, "receiver_url": receiver_url,
        "health_receiver_url": health_receiver_url,
    })
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_GET
def garmin_athlete_activities_view(request, athlete_id):
    from core.access import is_coach_tools_only_user
    from core.models import GarminActivity
    from core.views.common import _is_coach_user
    if _athlete_user(request) or not _is_coach_user(request.user) or is_coach_tools_only_user(request.user):
        return HttpResponseForbidden()
    athlete = get_object_or_404(_coach_garmin_athletes(request.user).filter(
        garmin_connection_enabled=True, garmin_connection__isnull=False,
    ), pk=athlete_id)
    # Athlete ownership/access has already been checked above. Coaches may
    # retrieve this identifier for resending; OAuth tokens remain private.
    garmin_user_id = None
    identity_error = False
    try:
        garmin_user_id = ensure_user_id(GarminConnection.objects.get(athlete=athlete))
    except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError,
            GarminConnection.DoesNotExist, IntegrityError):
        identity_error = True
    last_received_at = GarminActivitySummary.objects.filter(athlete=athlete).order_by("-received_at").values_list("received_at", flat=True).first()
    activities = []
    for activity in GarminActivity.objects.filter(athlete=athlete).only("activity_start", "parsed_data", "uploaded_at"):
        parsed = activity.parsed_data or {}
        activities.append({"activity_start": activity.activity_start,
                           "attribution": fit_garmin_label(parsed.get("file_id"), parsed.get("coros_mcp_label")),
                           "date": timezone.localtime(activity.activity_start).date() if activity.activity_start else None,
                           "distance": (activity.parsed_data.get("human") or {}).get("distance") or "—",
                           "is_fit_upload": True, "received_at": activity.uploaded_at,
                           "usable_lap_count": len(activity.parsed_data.get("laps") or [])})
    for activity in GarminActivitySummary.objects.filter(athlete=athlete):
        analysis = activity.analysis_data or {}
        details_timestamp = analysis.get("details_received_at")
        try:
            details_received_at = parse_datetime(details_timestamp) if details_timestamp else None
        except (ValueError, TypeError):
            details_received_at = None
        activities.append({"activity_start": activity.activity_start, "date": activity.activity_date,
                           "attribution": garmin_label(activity.device_name),
                           "distance": f"{activity.distance_m / 1000:.2f} km" if activity.distance_m is not None else "—",
                           "received_at": activity.received_at,
                           "details_received": bool(details_timestamp),
                           "details_received_at": details_received_at,
                           "usable_lap_count": len(analysis.get("laps") or [])})
    activities.sort(key=lambda row: row["activity_start"].timestamp() if row["activity_start"] else float("-inf"), reverse=True)
    response = render(request, "core/garmin_athlete_activities.html", {
        "athlete": athlete, "activities": activities,
        "garmin_user_id": garmin_user_id, "identity_error": identity_error, "last_received_at": last_received_at,
    })
    response["Cache-Control"] = "private, no-store"
    return response

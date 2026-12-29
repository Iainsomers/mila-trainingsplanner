"""Garmin F: measurements first, immutable user template, assignments only."""
from copy import copy, deepcopy
from datetime import date
import json
import logging
import re

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import JsonResponse, QueryDict
from django.views.decorators.http import require_http_methods

from core.cycling_power import prepare_ride, ride_proposal, power_fields
from core.models import Athlete, CoachSettings, GarminFPreview
from core.garmin_d import hr_zone
from core.garmin_f import MAIN_FIELDS, SYSTEM, apply_measured_main_zones, checked_alternative_edit, checked_mapping, combine_sessions, distance_tolerance, find_laps, match_planned_laps, matches_target, model_e_suggestion, preview_distance_tolerance, recording_daypart, segment_targets, template_fields
from core.garmin_f import anchored_main_mapping, anchored_interval_margin, compact_checked_alternative, inferred_alternative_sequence, alternating_distance_mapping, paused_interval_distance_margin, paused_interval_mapping
from core.alternative import whole_alternative_minutes
from core.garmin_e import ModelFResponseError, alternative_measured_load, ask_model, lap_facts
from core.views.garmin import ai_allowed, fit_ai_allowed
from core.views.garmin_e import garmin_type_e_ayc_view, preview_digest
from core.views.polar_raw import lap_zone_paces, polar_alternative_laps, polar_sport_id, type_a_watch_loads


logger = logging.getLogger(__name__)


def record_match_sources(loads, session):
    starts = session.get("f_combined_starts") or [session["start"]]
    for load in loads:
        load["f_recording_starts"] = starts
        if session.get("garmin_attributions"):
            load["garmin_attributions"] = session["garmin_attributions"]


def has_recorded_laps(session):
    return any(part.get("watch_loads") or part.get("alternative_laps") for part in session.get("parts", []))


def continuous_easy_plan_match(plan, template, expected, facts, *, preview):
    """Match an entire easy recording, including a short GPS remainder."""
    main_keys = [key for key in MAIN_FIELDS if expected.get(key)]
    if not main_keys and preview and plan.get("wu"):
        key = "main1"
        text = plan["wu"]
        reps = segment_targets("wu", text)
    elif len(main_keys) == 1:
        key = main_keys[0]
        text = template[key]
        reps = expected[key]
    else:
        return None
    if len(reps) != 1 or reps[0][2] not in {"0", "1"} or not facts:
        return None
    meters, seconds, _ = reps[0]
    recorded_m = sum(lap["distance_m"] for lap in facts)
    if not matches_target(recorded_m, sum(lap["duration_s"] for lap in facts), meters, seconds):
        return None
    if template.get("sprint"):
        if not preview or any(lap.get("zone") not in {"Z1", "Z"} for lap in facts):
            return None
        template["sprint"] = ""
        if not meters and recorded_m >= 1:
            text = f"{round(recorded_m)}m Z{reps[0][2] if main_keys else 1}"
    if not main_keys and not re.search(r"\bz\s*1\b", text, re.I):
        text += " Z1"
    template[key] = text
    return {key: [[lap["lap"] for lap in facts]]}


def checked_planned_match(part, raw_template, *, preview=False, zone_basis="speed"):
    if (part.get("training_fields") or {}).get("alt"):
        raise ValueError
    plan = json.loads(raw_template)
    if preview and plan.get("wu") and plan.get("cd"):
        try:
            full_template = template_fields(plan)
            full_expected = {key: segment_targets(key, text) for key, text in full_template.items()}
            facts = lap_facts({"watch_loads": part.get("watch_loads")})
            alternating = alternating_distance_mapping(facts, full_expected, {}, set())
            if alternating:
                mapping, recovery = alternating
                fields, loads = checked_mapping(part, full_template, mapping, recovery, zone_basis=zone_basis,
                                                distance_margin=preview_distance_tolerance, trust_recovery=True)
                mark_overwritten_zones(loads, zone_basis)
                return full_template, mapping, recovery, fields, loads
        except ValueError:
            pass
    candidate = {**plan, "wu": "", "cd": ""}
    for key in MAIN_FIELDS:
        if isinstance(candidate.get(key), str) and re.fullmatch(r"\s*\d+(?:[.,]\d+)?\s*(?:km|m)\s*", candidate[key], re.I):
            candidate[key] += " Z1"
    template = template_fields(candidate)
    if not template.get("sprint") and not any(template.get(key) for key in MAIN_FIELDS):
        raise ValueError
    facts = lap_facts({"watch_loads": part.get("watch_loads")})
    expected = {key: segment_targets(key, text) for key, text in template.items()}
    distance_margin = preview_distance_tolerance if preview else distance_tolerance
    paused = paused_interval_mapping(facts, expected, {}, []) if preview else None
    if paused:
        mapping, excluded = paused
        fields, loads = checked_mapping(part, template, mapping, [], zone_basis=zone_basis,
                                        distance_margin=paused_interval_distance_margin, excluded=excluded)
        mark_overwritten_zones(loads, zone_basis)
        return template, mapping, [], fields, loads
    mapping = None
    if not template.get("sprint"):
        mapping = continuous_easy_plan_match(plan, template, expected, facts, preview=preview)
    if mapping is None:
        try:
            mapping = match_planned_laps(facts, expected, distance_margin=distance_margin)
        except ValueError as strict_error:
            if not template.get("sprint"):
                # The validator accepts the wider candidate only when the laps
                # establish the repeated work/recovery pattern.
                mapping = match_planned_laps(
                    facts, expected, distance_margin=lambda meters: max(distance_margin(meters), meters * .10)
                )
            elif preview:
                mapping = continuous_easy_plan_match(plan, template, expected, facts, preview=True)
            if mapping is None:
                raise strict_error
    work = [lap for groups in mapping.values() for group in groups for lap in group]
    for key, boundary in (("wu", range(1, work[0])), ("cd", range(work[-1]+1, len(facts)+1))):
        laps = list(boundary)
        if laps:
            meters = sum(facts[lap-1]["distance_m"] for lap in laps)
            seconds = sum(facts[lap-1]["duration_s"] for lap in laps)
            template[key] = f"{round(meters)}m" if meters >= 1 else f"{seconds:g}s"
            mapping[key] = [laps]
    fields, loads = checked_mapping(part, template, mapping, [], zone_basis=zone_basis, distance_margin=distance_margin)
    recovery = [i for i, load in enumerate(loads, 1) if not load.get("work_rep")]
    for lap in recovery:
        if loads[lap-1]["seconds"] <= 180 or loads[lap-1].get("f_interval_recovery"):
            continue
        before, after = loads[lap-2], loads[lap]
        if not (preview and before["work_rep"] and after["work_rep"]
                and before["f_field"] != after["f_field"]):
            raise ValueError("A recovery lap exceeds three minutes.")
    mark_overwritten_zones(loads, zone_basis)
    return template, mapping, recovery, fields, loads


def preview_identity(request, athlete, session, index):
    part = session["parts"][index]
    key = preview_digest({"date": request.GET.get("date"), "part": index,
                          "starts": session.get("f_combined_starts") or [session["start"]],
                          "polar": bool(session.get("f_is_polar"))}, [])
    digest = preview_digest({"alternative": part.get("alternative_label"),
                             **({"cycling": part["cycling"]} if part.get("cycling") else {}),
                             "hr_correction": athlete.alternative_hr_correction,
                             "zones": athlete.zone_hr_bpm,
                             "sources": session.get("garmin_attributions", [])},
                            part.get("alternative_laps") or part.get("watch_loads") or [])
    return key, digest


def signed_preview(request, athlete, result):
    return {**result, "validation": signing.dumps([request.user.pk, athlete.pk, request.GET.get("date"),
                                                   preview_digest(result["fields"], result["watch_loads"])],
                                                  salt="garmin-f-save")}


def remember_preview(request, athlete, session, result):
    key, digest = preview_identity(request, athlete, session, int(request.POST.get("part", "0")))
    GarminFPreview.objects.update_or_create(user=request.user, athlete=athlete, recording_key=key,
                                            defaults={"measurement_digest": digest, "result": result})
    return JsonResponse(signed_preview(request, athlete, result))


def alternative_response(request, athlete, fields, loads, session):
    part = session["parts"][int(request.POST.get("part", "0"))]
    if part.get("cycling"):
        for load in loads:
            for lap in load.get("alt_laps", []):
                raw = part["alternative_laps"][lap["lap"] - 1]
                if lap["seconds"] == raw["seconds"]:
                    lap.update(power_fields(raw))
                if part["cycling"]["average"] is not None:
                    lap["ride_avg_power"] = part["cycling"]["average"]
    record_match_sources(loads, session)
    result = {"ok": True, "fields": fields, "watch_loads": loads}
    if request.POST.get("action") == "ride_zones":
        result["zone_basis"] = request.POST["zone_basis"]
    return remember_preview(request, athlete, session, result)


def mark_alternative_hr_differences(athlete, part, loads):
    correction = max(0, int(athlete.alternative_hr_correction or 0))
    for load in loads:
        for lap in load["alt_laps"]:
            raw = part["alternative_laps"][lap["lap"] - 1]
            rate = raw.get("end_hr") or raw.get("average_hr")
            measured_zone = hr_zone(athlete, rate + correction) if rate and 0 < rate < 300 else None
            if measured_zone and measured_zone != lap["zone"]:
                lap["measured_zone"] = measured_zone


def polar_recordings(request, athlete):
    from core.views.coach import _polar_connection_for_athlete_request, _polar_v4_sessions_for_day

    if not athlete.polar_enabled:
        return [], ""
    _, connection = _polar_connection_for_athlete_request(request, str(athlete.pk))
    if not connection or not connection.v4_access_token:
        return [], ""
    sessions, message = _polar_v4_sessions_for_day(connection, date.fromisoformat(request.GET["date"]))
    results = []
    for session in sessions:
        if not isinstance(session, dict):
            continue
        exercises = session.get("exercises") or []
        items = [session] if session.get("laps") or not exercises else exercises
        parts = []
        for index, item in enumerate(items, 1):
            if not isinstance(item, dict):
                continue
            sport = item.get("sport") or session.get("sport")
            sport_name = sport.get("name") if isinstance(sport, dict) else sport
            sport_id = polar_sport_id(item, session)
            if not isinstance(sport, dict) and str(sport or "").isdigit():
                sport_id, sport_name = str(sport), None
            is_running = (sport_id == "1" or (not sport_id and not sport_name)
                          or (isinstance(sport_name, str) and "running" in sport_name.lower()))
            if not is_running:
                source = item
                if len(items) == 1 and item is not session and not item.get("samples"):
                    source = {**item, "samples": session.get("samples")}
                laps, totals_only = polar_alternative_laps(source)
                if not laps and len(items) == 1 and item is not session:
                    laps, totals_only = polar_alternative_laps(session)
                if laps:
                    label = sport_name.strip() if isinstance(sport_name, str) and sport_name.strip() else "Alternative"
                    if sport_id == "2" and label == "Alternative":
                        label = "Cycling"
                    parts.append({
                        **(power_fields(session) if len(items) == 1 else {}), **power_fields(item),
                        "index": index, "alternative_label": label, "alternative_laps": laps,
                        "training_fields": {"alt": label}, "f_polar_totals_only": totals_only,
                        "alternative_duration_s": sum(lap["seconds"] for lap in laps),
                    })
                continue
            loads = type_a_watch_loads(item, athlete, recorded_only=True)
            totals_only = not loads
            if totals_only:
                loads = type_a_watch_loads(item, athlete)
                if not loads and len(items) == 1 and item is not session:
                    loads = type_a_watch_loads(session, athlete)
            if loads:
                parts.append({"index": index, "watch_loads": loads, "f_polar_totals_only": totals_only})
        if parts and session.get("startTime"):
            results.append({"start": session["startTime"], "parts": parts, "f_is_polar": True})
    return results, message


def session_ai_allowed(athlete, session):
    if session.get("f_is_polar"):
        return False
    if session.get("f_combined_starts"):
        return ((not session["e_requires_fit"] or fit_ai_allowed(athlete))
                and (not session["e_requires_push"] or ai_allowed(athlete)))
    return fit_ai_allowed(athlete) if session.get("is_fit_upload") else ai_allowed(athlete)


def mark_overwritten_zones(loads, zone_basis):
    """Mark Main zones that differ from the selected measurement."""
    keys = ("hr_zone", "pace_zone") if zone_basis == "hr" else ("pace_zone",)
    zone_labels = {f"Z{zone}" for zone in "01234567"}
    for load in loads:
        if load.get("f_field") == "excluded" or load.get("segment") != "CORE" or not load.get("work_rep"):
            continue
        measured = next((load[key][1:] for key in keys if load.get(key) in zone_labels), None)
        if measured and measured != load["zone"]:
            load["f_zone_overwritten"] = True
            load["f_comparison_zone"] = measured


@login_required
@require_http_methods(["GET", "POST"])
def garmin_type_f_ayc_view(request):
    from core.views.coach import _filter_owned, _athlete_for_user, garmin_type_c_ayc_view
    athlete_id = request.GET.get("athlete", "")
    if request.user.is_staff or request.user.is_superuser:
        athlete = _filter_owned(Athlete.objects.all(), request).filter(pk=athlete_id).first() if athlete_id.isdigit() else None
    else:
        athlete = _athlete_for_user(request.user)
        if athlete and str(athlete.pk) != athlete_id:
            athlete = None
    availability_only = request.method == "GET" and request.GET.get("availability") == "1"
    if not athlete:
        return JsonResponse({"ok": False, "message": "Model F is unavailable for this athlete."}, status=403)
    measured = copy(request)
    measured.method = "GET"
    measured.GET = QueryDict("", mutable=True)
    for key in ("athlete", "date"):
        measured.GET[key] = request.GET.get(key, "")
    measured.GET["preview"] = "measured"
    measured.POST = QueryDict("")
    response = garmin_type_c_ayc_view(measured)
    if response.status_code != 200:
        return response
    data = json.loads(response.content)
    if availability_only:
        return JsonResponse({"ok": data["ok"], "starts": [
            session["start"] for session in data.get("results", [])
            if session.get("start") and recording_daypart(session["start"]) is not None and has_recorded_laps(session)
        ]})
    if request.method == "GET" and request.GET.get("raw_laps") == "1":
        return JsonResponse({"ok": data["ok"], "results": [
            {
                "start": session["start"],
                "garmin_attributions": session.get("garmin_attributions", []),
                "parts": [
                    {
                        "alternative_label": part.get("alternative_label", ""),
                        "alternative_laps": part.get("alternative_laps", []),
                        "watch_loads": part.get("watch_loads", []),
                    }
                    for part in session.get("parts", [])
                ],
            }
            for session in data.get("results", []) if session.get("start") and has_recorded_laps(session)
        ]})
    action = request.POST.get("action")
    if action != "auto_match":
        polar, polar_message = polar_recordings(request, athlete)
        if polar:
            results = data.setdefault("results", [])
            starts = {session["start"] for session in results}
            results.extend(session for session in polar if session["start"] not in starts)
            results.sort(key=lambda session: session["start"])
            data.update(ok=True, message="")
        elif polar_message and not data.get("results"):
            data["message"] = polar_message
    combined_session = None
    combine_token = request.POST.get("combine_token")
    if request.method == "POST" and (action == "combine" or combine_token):
        context = [request.user.pk, athlete.pk, request.GET.get("date")]
        try:
            if action == "combine":
                selection = json.loads(request.POST.get("sessions", "[]"))
            else:
                token_context, selection = signing.loads(combine_token, salt="garmin-f-combine", max_age=3600)
                if token_context != context:
                    raise signing.BadSignature
            combined_session = combine_sessions(data.get("results", []), selection)
        except signing.BadSignature:
            return JsonResponse({"ok": False, "message": "Reopen Model F to combine these sessions."}, status=400)
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "message": "Could not read the selected sessions."}, status=400)
        except ValueError as exc:
            return JsonResponse({"ok": False, "message": str(exc)}, status=400)
        data["results"] = [combined_session]
        if action == "combine":
            data["combine_token"] = signing.dumps(
                [context, combined_session["f_combined_starts"]], salt="garmin-f-combine")
    for session in data.get("results", []):
        for part in session.get("parts", []):
            prepare_ride(part, athlete)
            for load in part.get("watch_loads") or []:
                load["pace_zone"] = lap_zone_paces(load["meters"], load["seconds"] * 1000, athlete)[0]
                zone = hr_zone(athlete, load.get("hr_tail"), running=True)
                load["hr_zone"] = f"Z{zone}" if zone else None
    if request.method == "GET" or action == "combine":
        # Never initialize F from C's inferred training text.
        data["results"] = [session for session in data.get("results", []) if has_recorded_laps(session)]
        for session in data.get("results", []):
            session["f_ai_allowed"] = session_ai_allowed(athlete, session)
            for index, part in enumerate(session.get("parts", [])):
                key, digest = preview_identity(request, athlete, session, index)
                stored = GarminFPreview.objects.filter(user=request.user, athlete=athlete, recording_key=key, measurement_digest=digest).first()
                if stored:
                    result = stored.result
                    # Older automatic E suggestions could carry the wrong zone
                    # labels. Preserve their validated assignment and refresh
                    # those labels, while leaving manually reviewed templates alone.
                    if (result.get("message") == "Lap assignments checked."
                            and not result.get("measured_main_zones")
                            and not result.get("excluded")
                            and result.get("template") and part.get("watch_loads")
                            and len(result.get("watch_loads", [])) == len(part["watch_loads"])):
                        result = deepcopy(result)
                        result["template"], result["fields"] = apply_measured_main_zones(
                            part, result["template"], result["fields"], result["watch_loads"],
                            result.get("zone_basis", "speed"),
                        )
                        result["measured_main_zones"] = True
                    part["f_checked_preview"] = signed_preview(request, athlete, result)
                part["f_display_split_zones"] = (CoachSettings.objects.filter(user=request.user, split_z0_z1=True).exists()
                                                  if request.user.is_staff or request.user.is_superuser else athlete.split_z0_z1)
                part["f_is_alternative"] = bool((part.get("training_fields") or {}).get("alt"))
                part["f_auto_suggest"] = (
                    (session["f_ai_allowed"] or (part["f_is_alternative"] and bool(inferred_alternative_sequence(part, athlete)))) and len(session["parts"]) == 1
                    and 1 <= len(part.get("alternative_laps" if part["f_is_alternative"] else "watch_loads") or []) <= 200
                )
                part["training_fields"] = {}
        return JsonResponse(data)
    if action == "auto_match":
        if not athlete.garmin_model_f_auto_match:
            return JsonResponse({"ok": False}, status=403)
        try:
            slot = int(request.POST.get("slot", "0"))
            sessions = [s for s in data.get("results", []) if recording_daypart(s.get("start")) == slot]
            if slot not in (1, 2) or len(sessions) != 1 or len(sessions[0]["parts"]) != 1:
                raise ValueError
            _, _, _, fields, loads = checked_planned_match(sessions[0]["parts"][0], request.POST.get("template", "{}"))
        except (ValueError, KeyError, TypeError):
            return JsonResponse({"ok": False})
        for load in loads:
            load["f_auto_slot"] = slot
        record_match_sources(loads, sessions[0])
        token = signing.dumps([request.user.pk, athlete.pk, request.GET.get("date"),
                               preview_digest(fields, loads)], salt="garmin-f-save")
        return JsonResponse({"ok": True, "fields": fields, "watch_loads": loads, "validation": token})
    try:
        session = next(s for s in data.get("results", []) if s.get("start") == request.POST.get("start"))
        index = int(request.POST.get("part", "0"))
        if index < 0:
            raise ValueError("Recording not found.")
        part = session["parts"][index]
    except (ValueError, KeyError, IndexError, StopIteration):
        return JsonResponse({"ok": False, "message": "The selected recording or part could not be found. Reopen the recording."}, status=400)
    is_alternative = bool((part.get("training_fields") or {}).get("alt"))
    if action == "ride_zones":
        try:
            fields, loads = ride_proposal(part, request.POST.get("zone_basis"))
        except ValueError as exc:
            return JsonResponse({"ok": False, "message": str(exc)})
        return alternative_response(request, athlete, fields, loads, session)
    if action == "match_plan":
        try:
            if is_alternative:
                from core.garmin_f import checked_planned_alternative
                fields, loads = checked_planned_alternative(part, json.loads(request.POST.get("template", "{}"))["alt"])
                mark_alternative_hr_differences(athlete, part, loads)
                return alternative_response(request, athlete, fields, loads, session)
            template, mapping, recovery, fields, loads = checked_planned_match(
                part, request.POST.get("template", "{}"), preview=True,
                zone_basis=request.POST.get("zone_basis", "speed"),
            )
        except (ValueError, KeyError, TypeError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else ""
            message = "The planned training did not match the recorded laps."
            return JsonResponse({"ok": False, "message": f"{message} {detail}".strip()})
        excluded = [i for i, load in enumerate(loads, 1) if load.get("f_field") == "excluded"]
        loads = [load for load in loads if load.get("f_field") != "excluded"]
        record_match_sources(loads, session)
        message = "Planned training matched. Review the laps before saving."
        if json.loads(request.POST["template"]).get("sprint") and not template.get("sprint"):
            message = "Planned easy run matched. Planned sprints were not found in this recording."
        return remember_preview(request, athlete, session, {"ok": True, "message": message,
                             "template": template, "mapping": mapping, "recovery": recovery, "excluded": excluded,
                             "zone_basis": request.POST.get("zone_basis", "speed"), "fields": fields, "watch_loads": loads})
    excluded = []
    if action == "polar_totals" and is_alternative:
        laps = part.get("alternative_laps") or []
        if not (session.get("f_is_polar") and part.get("f_polar_totals_only") and len(laps) == 1):
            return JsonResponse({"ok": False, "message": "No Polar session totals available."}, status=400)
        lap = laps[0]
        average_hr = lap.get("average_hr")
        correction = max(0, int(athlete.alternative_hr_correction or 0))
        zone = hr_zone(athlete, average_hr + correction) if average_hr and 0 < average_hr < 300 else None
        zone = str(zone or 1)
        label = f"{part['alternative_label']} {whole_alternative_minutes(lap['seconds'])}' Z{zone}"
        entries = [{"ids": [1], "zone": zone, "role": "Work", "explicit_zone": True}]
        loads = [alternative_measured_load(part, entries, label)]
        return alternative_response(request, athlete, {"alt": label}, loads, session)
    if action == "polar_totals":
        loads = part.get("watch_loads") or []
        if not (session.get("f_is_polar") and part.get("f_polar_totals_only") and len(loads) == 1):
            return JsonResponse({"ok": False, "message": "No Polar session totals available."}, status=400)
        lap = loads[0]
        zone = lap.get("hr_zone") if request.POST.get("zone_basis") == "hr" else None
        zone = zone or lap.get("pace_zone")
        if zone not in {"Z0", "Z1", "Z2", "Z3", "Z4", "Z5", "Z6"}:
            return JsonResponse({"ok": False, "message": "Enter a zone for the Polar recording."})
        template = dict(wu="", main1=f"{round(lap['meters'])}m {zone}", main2="", main3="", cd="")
        mapping, recovery = {"main1": [[1]]}, []
    elif action == "suggest" or (action == "retry_alternative" and is_alternative):
        if is_alternative:
            inferred = inferred_alternative_sequence(part, athlete)
            if inferred:
                fields, loads = inferred
                mark_alternative_hr_differences(athlete, part, loads)
                return alternative_response(request, athlete, fields, loads, session)
        permitted = session_ai_allowed(athlete, session)
        if not permitted:
            return JsonResponse({"ok": False, "message": "AI permission is required."}, status=403)
        laps = part.get("alternative_laps" if is_alternative else "watch_loads") or []
        if len(session["parts"]) != 1 or not 1 <= len(laps) <= 200:
            return JsonResponse({"ok": False, "message": "Model E cannot generate a proposal for this part."}, status=400)
        suggestion_request = copy(request)
        suggestion_request.GET = measured.GET.copy()
        suggestion_request.GET["suggestion_session"] = session["start"]
        suggestion_request.GET["consumer"] = "model_f"
        suggestion_request.POST = QueryDict("analyze=1" if action == "retry_alternative" else "analyze=auto")
        suggestion = garmin_type_e_ayc_view(suggestion_request, model_f_session=combined_session)
        if suggestion.status_code == 409:
            return JsonResponse({"ok": False, "message": "Model E is still working. You can fill in the template in the meantime."}, status=409)
        if suggestion.status_code != 200:
            return JsonResponse({"ok": False, "message": "Could not load the Model E proposal."}, status=502)
        try:
            proposal = json.loads(suggestion.content)["results"][0]["parts"][0]
            if is_alternative:
                fields = proposal.get("training_fields") or {}
                if proposal.get("e_usable") and fields.get("strength"):
                    return alternative_response(request, athlete, {"strength": fields["strength"]}, [], session)
                text = fields.get("alt")
                loads = proposal.get("watch_loads") or proposal.get("alternative_measured_loads")
                if not proposal.get("e_usable") or not text or not loads:
                    return JsonResponse({"ok": False, "message": "Model E has no checked Alternative proposal."})
                return alternative_response(request, athlete, compact_checked_alternative(part, loads), loads, session)
            template, mapping = model_e_suggestion(part, proposal)
        except ValueError as exc:
            return JsonResponse({"ok": False, "message": str(exc)})
        except (KeyError, IndexError, TypeError):
            return JsonResponse({"ok": False, "message": "Model E did not return a usable proposal."})
        recovery = []
    elif action == "check_alternative" and is_alternative:
        try:
            edits = json.loads(request.POST.get("blocks", "[]"))
            excluded = json.loads(request.POST.get("excluded", "[]"))
            fields, loads = checked_alternative_edit(part, edits, athlete, excluded=excluded)
        except ValueError as exc:
            return JsonResponse({"ok": False, "message": str(exc)}, status=400)
        mark_alternative_hr_differences(athlete, part, loads)
        return alternative_response(request, athlete, fields, loads, session)
    elif is_alternative:
        return JsonResponse({"ok": False, "message": "Use the checked Alternative proposal."}, status=400)
    else:
        try:
            template = template_fields(json.loads(request.POST.get("template", "{}")))
            mapping = json.loads(request.POST.get("mapping", "{}"))
            recovery = json.loads(request.POST.get("recovery", "[]"))
            excluded = json.loads(request.POST.get("excluded", "[]"))
            if not isinstance(excluded, list) or any(type(lap) is not int for lap in excluded):
                raise ValueError("Enter valid excluded laps.")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "message": "Could not read the template or lap assignments."}, status=400)
        except ValueError as exc:
            return JsonResponse({"ok": False, "message": str(exc)}, status=400)
    if isinstance(mapping, dict):
        for key in ("wu", "cd"):
            groups = mapping.get(key)
            if (isinstance(groups, list) and len(groups) > 1
                    and all(isinstance(group, list) and len(group) == 1 and type(group[0]) is int for group in groups)
                    and len(segment_targets(key, template[key])) == 1):
                ids = [group[0] for group in groups]
                if all(right == left + 1 for left, right in zip(ids, ids[1:])):
                    mapping[key] = [ids]
    if action == "match" and not session_ai_allowed(athlete, session):
        return JsonResponse({"ok": False, "message": "AI permission is required. You can assign laps manually."}, status=403)
    ignore_distance_deviation = action == "manual" and request.POST.get("ignore_distance_deviation") == "1"
    paused = None
    anchored_cadence = False
    if not ignore_distance_deviation and action in {"manual", "match"} and not recovery and isinstance(mapping, dict) and not set(mapping) - set(template):
        try:
            facts = lap_facts(part)
        except (ValueError, KeyError, TypeError):
            facts = []
        expected = {key: segment_targets(key, value) for key, value in template.items()}
        if all(isinstance(groups, list) for groups in mapping.values()):
            paused = paused_interval_mapping(facts, expected, mapping, excluded)
        if paused:
            mapping, excluded = paused
    if action in {"manual", "match"} and not paused and (action == "match" or recovery or (isinstance(mapping, dict) and any(mapping.get(key) for key in MAIN_FIELDS))):
        if not isinstance(mapping, dict) or set(mapping) - set(template) or not isinstance(recovery, list):
            return JsonResponse({"ok": False, "message": "Assign source laps to each segment."}, status=400)
        if any(not isinstance(groups, list) or any(
            not isinstance(group, list) or not group or any(type(lap) is not int for lap in group)
            for group in groups
        ) for groups in mapping.values()) or any(type(lap) is not int for lap in recovery):
            return JsonResponse({"ok": False, "message": "The assigned lap groups contain invalid lap numbers."}, status=400)
        try:
            facts = lap_facts({"watch_loads": part.get("watch_loads")})
        except (ValueError, KeyError, TypeError):
            return JsonResponse({"ok": False, "message": "The recording contains incomplete lap measurements."}, status=400)
        if not facts:
            return JsonResponse({"ok": False, "message": "No usable running laps are available."}, status=400)
        for fact, load in zip(facts, part["watch_loads"]):
            fact["requires_segment"] = any(
                load.get(key) in {"Z3", "Z4", "Z5", "Z6", "Z7"} for key in ("pace_zone", "hr_zone")
            )
        expected = {key: segment_targets(key, value) for key, value in template.items()}
        # An explicit recovery correction supersedes a previously suggested work assignment.
        fixed_recovery = set(recovery)
        for key, groups in mapping.items():
            if any(fixed_recovery.intersection(group) for group in groups):
                mapping[key] = []
        # A supplied first Main lap fixes the phase of a work/recovery rhythm.
        first_main = next((key for key in MAIN_FIELDS if expected.get(key)), None)
        anchored = bool(first_main and mapping.get(first_main))
        alternating = alternating_distance_mapping(
            facts, expected, mapping, set(recovery) | set(excluded),
            distance_margin=anchored_interval_margin if anchored else preview_distance_tolerance,
        )
        if anchored and not alternating:
            alternating = anchored_main_mapping(facts, expected, mapping, set(recovery) | set(excluded))
        anchored_cadence = bool(anchored and alternating)
        if alternating:
            mapping, inferred_recovery = alternating
            recovery = sorted(set(recovery) | set(inferred_recovery))
        else:
            mapping = find_laps(
                facts, expected, mapping, set(recovery) | set(excluded), template,
                distance_margin=preview_distance_tolerance,
            )
        context = {
            "immutable_template": template,
            "expanded_targets": {
                key: [
                    {"meters": m, "min_meters": max(0, m - preview_distance_tolerance(m)),
                     "max_meters": m + preview_distance_tolerance(m)} if m else {"seconds": s}
                    for m, s, _ in reps
                ] for key, reps in expected.items()
            },
            "fixed_groups": {key: groups for key, groups in mapping.items() if groups},
            "fixed_recovery": recovery,
            "excluded_laps": excluded,
        }
        if action == "match" and any(expected[key] and not mapping.get(key) for key in template):
            partial = {"ok": False, "mapping": mapping, "recovery": recovery}
            try:
                answer = ask_model(facts, [], context, system_prompt=SYSTEM, model_f=True)
            except ModelFResponseError as exc:
                logger.warning("Model F API issue: %s", exc)
                return JsonResponse({**partial, "message": str(exc) + " You can assign source laps manually."}, status=502)
            except TimeoutError:
                logger.warning("Model F AI matching timed out")
                return JsonResponse({**partial, "message": "AI matching timed out. Check the suggested source laps or try again."}, status=504)
            except OSError:
                return JsonResponse({**partial, "message": "The AI service is unavailable or rejected the request. You can assign the source laps manually."}, status=502)
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                logger.warning("Model F AI response validation failed: %s", type(exc).__name__)
                return JsonResponse({**partial, "message": "Model F returned an invalid AI result. You can assign the source laps manually."}, status=502)
            suggested = answer.get("mapping")
            if isinstance(suggested, dict):
                for key in template:
                    groups = suggested.get(key)
                    if template[key] and not mapping.get(key) and isinstance(groups, list) and all(
                        isinstance(group, list) and group and all(type(lap) is int for lap in group)
                        for group in groups
                    ):
                        mapping[key] = groups
    prefill = {"template": template} if action in {"suggest", "polar_totals"} else {}
    zone_basis = request.POST.get("zone_basis", "speed")
    try:
        fields, loads = checked_mapping(part, template, mapping, recovery, zone_basis=zone_basis,
                                        distance_margin=paused_interval_distance_margin if paused else anchored_interval_margin if anchored_cadence else (
                                            preview_distance_tolerance if prefill or action in {"manual", "match"} else distance_tolerance),
                                        excluded=excluded, allow_reviewed_deviations=action in {"suggest", "manual", "match"},
                                        ignore_distance_deviation=ignore_distance_deviation,
                                        trust_recovery=action in {"manual", "match"})
    except ValueError as exc:
        return JsonResponse({**prefill, "ok": False, "message": str(exc), "mapping": mapping, "recovery": recovery})
    rezone = action == "suggest" or (action in {"manual", "match"} and request.POST.get("rezone") == "1")
    if rezone:
        template, fields = apply_measured_main_zones(part, template, fields, loads, zone_basis)
    recovery = [i for i, load in enumerate(loads, 1) if load.get("f_field") == "recovery"]
    mark_overwritten_zones(loads, zone_basis)
    loads = [load for load in loads if load.get("f_field") != "excluded"]
    record_match_sources(loads, session)
    message = "Lap assignments checked." if prefill or rezone else "Lap assignments checked. Your template is unchanged."
    if action == "polar_totals":
        message = "Continuous run from Polar session totals. Review before saving."
    return remember_preview(request, athlete, session, {**prefill, "template": template, "ok": True, "message": message,
                         "mapping": mapping, "recovery": recovery, "excluded": excluded, "zone_basis": zone_basis,
                         "ignore_distance_deviation": ignore_distance_deviation,
                         "measured_main_zones": rezone,
                         "fields": fields, "watch_loads": loads})

"""Garmin F: measurements first, immutable user template, assignments only."""
from copy import copy
import json

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import JsonResponse, QueryDict
from django.views.decorators.http import require_http_methods

from core.models import Athlete
from core.garmin_d import hr_zone
from core.garmin_f import FIELDS, SYSTEM, checked_mapping, distance_tolerance, find_laps, segment_targets, template_fields
from core.garmin_e import ask_model, lap_facts
from core.views.garmin import ai_allowed, fit_ai_allowed
from core.views.garmin_e import preview_digest
from core.views.polar_raw import lap_zone_paces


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
    if not athlete or not athlete.garmin_model_f_enabled:
        return JsonResponse({"ok": False, "message": "Model F is niet beschikbaar voor deze atleet."}, status=403)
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
    for session in data.get("results", []):
        for part in session.get("parts", []):
            for load in part.get("watch_loads") or []:
                load["pace_zone"] = lap_zone_paces(load["meters"], load["seconds"] * 1000, athlete)[0]
                zone = hr_zone(athlete, load.get("hr_tail"))
                load["hr_zone"] = f"Z{zone}" if zone else None
    if request.method == "GET":
        # Never initialize F from C's inferred training text.
        for session in data.get("results", []):
            session["f_ai_allowed"] = fit_ai_allowed(athlete) if session.get("is_fit_upload") else ai_allowed(athlete)
            for part in session.get("parts", []):
                part["training_fields"] = {}
        return JsonResponse(data)
    try:
        template = template_fields(json.loads(request.POST.get("template", "{}")))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "message": "De template kon niet worden gelezen. Open de opname opnieuw."}, status=400)
    except ValueError as exc:
        return JsonResponse({"ok": False, "message": str(exc)}, status=400)
    try:
        session = next(s for s in data.get("results", []) if s.get("start") == request.POST.get("start"))
        index = int(request.POST.get("part", "0"))
        if index < 0:
            raise ValueError("Opname niet gevonden.")
        part = session["parts"][index]
    except (ValueError, KeyError, IndexError, StopIteration):
        return JsonResponse({"ok": False, "message": "De gekozen opname of het trainingsdeel is niet gevonden. Open de opname opnieuw."}, status=400)
    try:
        mapping = json.loads(request.POST.get("mapping", "{}"))
        recovery = json.loads(request.POST.get("recovery", "[]"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "message": "De handmatige rondetoewijzing kon niet worden gelezen."}, status=400)
    if request.POST.get("action") == "match":
        permitted = fit_ai_allowed(athlete) if session.get("is_fit_upload") else ai_allowed(athlete)
        if not permitted:
            return JsonResponse({"ok": False, "message": "AI-toestemming ontbreekt. Je kunt de rondes handmatig koppelen."}, status=403)
        if not isinstance(mapping, dict) or set(mapping) - set(FIELDS) or not isinstance(recovery, list):
            return JsonResponse({"ok": False, "message": "Geef per segment de bronrondes aan."}, status=400)
        if any(not isinstance(groups, list) or any(
            not isinstance(group, list) or not group or any(type(lap) is not int for lap in group)
            for group in groups
        ) for groups in mapping.values()) or any(type(lap) is not int for lap in recovery):
            return JsonResponse({"ok": False, "message": "De ingevulde rondegroepen bevatten ongeldige rondenummers."}, status=400)
        try:
            facts = lap_facts({"watch_loads": part.get("watch_loads")})
        except (ValueError, KeyError, TypeError):
            return JsonResponse({"ok": False, "message": "De opname bevat onvolledige rondemetingen."}, status=400)
        if not facts:
            return JsonResponse({"ok": False, "message": "Geen bruikbare hardlooprondes beschikbaar."}, status=400)
        expected = {key: segment_targets(key, value) for key, value in template.items()}
        mapping = find_laps(facts, expected, mapping, set(recovery))
        context = {
            "immutable_template": template,
            "expanded_targets": {
                key: [
                    {"meters": m, "min_meters": max(0, m - distance_tolerance(m)),
                     "max_meters": m + distance_tolerance(m)} if m else {"seconds": s}
                    for m, s, _ in reps
                ] for key, reps in expected.items()
            },
            "fixed_groups": {key: groups for key, groups in mapping.items() if groups},
            "fixed_recovery": recovery,
        }
        if any(expected[key] and not mapping.get(key) for key in FIELDS):
            partial = {"ok": False, "mapping": mapping, "recovery": recovery}
            try:
                answer = ask_model(facts, [], context, system_prompt=SYSTEM)
            except TimeoutError:
                return JsonResponse({**partial, "message": "De AI-koppeling duurde te lang. Controleer de voorgestelde bronrondes of probeer opnieuw."}, status=504)
            except OSError:
                return JsonResponse({**partial, "message": "De AI-service is niet bereikbaar of heeft het verzoek geweigerd. Je kunt de bronrondes handmatig koppelen."}, status=502)
            except (ValueError, TypeError, KeyError, IndexError):
                return JsonResponse({**partial, "message": "Garmin F kon geen bruikbaar antwoord van de AI ophalen. Je kunt de bronrondes handmatig koppelen."}, status=502)
            suggested = answer.get("mapping")
            if isinstance(suggested, dict):
                for key in FIELDS:
                    groups = suggested.get(key)
                    if template[key] and not mapping.get(key) and isinstance(groups, list) and all(
                        isinstance(group, list) and group and all(type(lap) is int for lap in group)
                        for group in groups
                    ):
                        mapping[key] = groups
    try:
        fields, loads = checked_mapping(part, template, mapping, recovery, zone_basis=request.POST.get("zone_basis", "speed"))
    except ValueError as exc:
        return JsonResponse({"ok": False, "message": str(exc), "mapping": mapping, "recovery": recovery})
    recovery = [i for i, load in enumerate(loads, 1) if load.get("f_field") == "recovery"]
    token = signing.dumps([request.user.pk, athlete.pk, request.GET.get("date"), preview_digest(fields, loads)], salt="garmin-f-save")
    return JsonResponse({"ok": True, "message": "Rondes gekoppeld. Je template is ongewijzigd.", "mapping": mapping, "recovery": recovery,
                         "fields": fields, "watch_loads": loads, "validation": token})

"""Opt-in Garmin E: free conversation over measured, server-owned recordings."""
from copy import copy, deepcopy
from functools import partial
import hashlib
import json
import re
from time import monotonic

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db.models import Q
from django.http import JsonResponse, QueryDict
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from core.models import Athlete, GarminEConversation
from core.training_text import display_pause_times
from core.garmin_e import (
    apply_explicit_zone_labels,
    alternative_final_recovery_proposal,
    ask_model,
    checked_proposal,
    complete_partial_running_proposal,
    correct_short_rep_distance,
    explicit_distance_sets,
    explicit_running_plan,
    distance_set_notation,
    explicit_alternative_compact_proposal,
    alternative_display_sections,
    alternative_recovery_split,
    correct_alternative_final_lap,
    lap_facts,
    localize_garmin_e_notice,
    prefer_measured_time_groups,
)
from core.views.garmin import ai_allowed, fit_ai_allowed


def preview_digest(fields, loads):
    def canonical(value):
        if isinstance(value,dict):
            return {key:canonical(item) for key,item in value.items()}
        if isinstance(value,list):
            return [canonical(item) for item in value]
        # Browsers do not preserve Python's 38 versus 38.0 spelling.
        # Normalize only equal integral numbers; never round measured fractions.
        if isinstance(value,float) and value.is_integer():
            return int(value)
        return value
    return hashlib.sha256(json.dumps(canonical([fields,loads]),
        sort_keys=True,separators=(",",":")).encode()).hexdigest()


def conversation_identity(user_id, athlete_id, start, facts):
    fingerprint = hashlib.sha256(json.dumps([facts,[]],
        sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return hashlib.sha256(str((user_id,athlete_id,start,fingerprint)).encode()).hexdigest()


def visible_history(history):
    return [{"role":m["role"],"content":m["content"]} for m in history if not m.get("automatic")]


@login_required
@require_http_methods(["GET","POST"])
def garmin_type_e_ayc_view(request, *, model_f_session=None):
    from core.views.coach import _filter_owned, _athlete_for_user, garmin_type_c_ayc_view
    model_f_consumer = request.GET.get("consumer") == "model_f"
    request_model = partial(ask_model, model_f=True) if model_f_consumer else ask_model
    athlete_id = request.GET.get("athlete","")
    if request.user.is_staff or request.user.is_superuser:
        athlete = _filter_owned(Athlete.objects.all(),request).filter(pk=athlete_id).first() if athlete_id.isdigit() else None
    else:
        athlete = _athlete_for_user(request.user)
        if athlete and str(athlete.pk) != athlete_id:
            athlete = None
    if not athlete:
        return JsonResponse({"ok":False,"message":"Athlete not found.","results":[]},status=404)
    GarminEConversation.objects.filter(user=request.user,updated_at__lt=timezone.now()-timezone.timedelta(days=7)).delete()
    # The measured C reader is reused solely to decode recordings, never its chat.
    measured_request = copy(request)
    measured_request.method = "GET"
    measured_request.GET = QueryDict("",mutable=True)
    for key in ("athlete","date"):
        measured_request.GET[key] = request.GET.get(key,"")
    measured_request.GET["preview"] = "measured"
    measured_request.POST = QueryDict("")
    if model_f_session is None:
        response = garmin_type_c_ayc_view(measured_request)
        if response.status_code != 200:
            return response
        data = json.loads(response.content)
    else:
        data = {"results": [deepcopy(model_f_session)]}
    results = data.get("results",[])
    selection_text = request.POST.get("combine")
    combine_token = request.POST.get("combine_token") or request.GET.get("combine_token")
    combining = bool(selection_text)
    combined_seed = None
    if selection_text or combine_token:
        try:
            if selection_text:
                if len(selection_text)>4000:
                    raise ValueError("Choose at most five activities.")
                selection = json.loads(selection_text)
            else:
                signed = signing.loads(combine_token,salt="garmin-e-combine",max_age=86400)
                if signed[:3]!=[request.user.pk,athlete.pk,request.GET.get("date")]:
                    raise ValueError("Reopen Garmin E and combine these activities again.")
                selection = signed[3]
            from core.garmin_e_combine import combine_recordings, shifted_main_proposal
            main_starts = [item.get("start") for item in selection
                           if isinstance(item,dict) and item.get("role") in ("main", "sprint")] if isinstance(selection,list) else []
            main_states = {}
            for main_source in results:
                main_start = main_source.get("start")
                if main_start not in main_starts or len(main_source.get("parts") or []) != 1:
                    continue
                raw_part = main_source["parts"][0]
                # The checked E proposal is authoritative for Combine. A fresh
                # measured decode can still have an empty Main description;
                # requiring that raw description here would make the saved,
                # validated proposal impossible to retrieve.
                if raw_part.get("watch_loads"):
                    identity = conversation_identity(request.user.pk,athlete.pk,main_start,lap_facts(raw_part))
                    stored = GarminEConversation.objects.filter(user=request.user,athlete=athlete,activity_key=identity).first()
                    if stored and (stored.state.get("part") or {}).get("e_usable"):
                        main_states[main_start] = stored.state
                        main_source["parts"] = [deepcopy(stored.state["part"])]
            combined,ordered,ranges = combine_recordings(results,selection)
            combined["e_combine_token"] = signing.dumps(
                [request.user.pk,athlete.pk,request.GET.get("date"),ordered],salt="garmin-e-combine")
            main_state = main_states.get(main_starts[0]) if main_starts else None
            if combined["parts"][0]["training_fields"].get("sprint") and request.method == "POST" and not combining:
                return JsonResponse({"ok": False, "message": "Edit the source recordings and combine them again."}, status=400)
            if len(main_starts) >= 2:
                candidate = deepcopy(combined["parts"][0])
                candidate.update(e_usable=True, ai_structure_status="e_validated",
                                 e_zone_note="The combined work recordings retain their checked zones.")
                combined_seed = dict(proposal=None, part=candidate, basis="auto", history=[])
            elif main_state and main_state.get("proposal"):
                try:
                    proposal = shifted_main_proposal(main_state["proposal"],ranges)
                    # Composition does not reinterpret an already checked Main.
                    # All source recordings were loaded server-side; keep its
                    # fields, zones, work/recovery flags and measured laps.
                    candidate = deepcopy(combined["parts"][0])
                    candidate.update(e_usable=True, e_zone_basis=main_state["basis"],
                        ai_structure_status="e_validated")
                    for key in ("e_zone_note", "e_update_note"):
                        if key in main_state["part"]:
                            candidate[key] = main_state["part"][key]
                    combined_seed = dict(proposal=proposal,part=candidate,basis=main_state["basis"],
                        history=[{"role":"assistant","content":"The checked Main has been combined with the selected WU/CD. All measured laps have been retained and renumbered."}])
                except (ValueError,KeyError,TypeError):
                    pass
            results = [combined]
        except (signing.BadSignature,ValueError,KeyError,TypeError) as exc:
            return JsonResponse({"ok":False,"message":str(exc) or "Invalid combination.","results":[]},status=400)
    message = None
    analyzing = request.POST.get("analyze") in {"auto","1"}
    auto_analysis = request.POST.get("analyze") == "auto"
    if request.method == "POST" and not combining:
        if not analyzing:
            try:
                incoming = json.loads(request.POST.get("chat",""))
                message = incoming[-1]["content"]
                if (len(request.POST.get("chat","")) > 30000 or incoming[-1]["role"] != "user"
                        or not isinstance(message,str) or not 1 <= len(message.strip()) <= 3000):
                    raise ValueError
                message = message.strip()
            except (ValueError,TypeError,KeyError,IndexError):
                return JsonResponse({"ok":False,"message":"Please send a shorter message.","results":[]},status=400)
        results = [s for s in results if s.get("start") == request.GET.get("suggestion_session")]
        if len(results)!=1:
            return JsonResponse({"ok":False,"message":"Activity not found. Reopen Garmin E.","results":[]},status=404)
    push_permission, fit_permission = ai_allowed(athlete), fit_ai_allowed(athlete)
    for session in results:
        permitted = fit_permission if session.get("is_fit_upload") else push_permission
        if session.get("e_combine_token") or model_f_session is not None:
            permitted = ((not session["e_requires_fit"] or fit_permission) and
                         (not session["e_requires_push"] or push_permission))
        for part in session.get("parts",[]):
            part["e_usable"] = False
            part["e_zone_basis"] = "auto"
            part.pop("training_alternatives",None)
            if len(session.get("parts",[])) != 1:
                part["ai_structure_status"] = "e_unavailable"
                continue
            fields = part.get("training_fields") or {}
            label = part.get("alternative_label")
            if label in {"Strength Training", "Strength", "Pilates"} and part.get("alternative_duration_s"):
                seconds = max(1, round(part["alternative_duration_s"]))
                minutes, remainder = divmod(seconds, 60)
                duration = f"{minutes}'{remainder:02d}\"" if remainder else f"{minutes}'"
                strength = f"{'Pilates' if label == 'Pilates' else 'Strength Training'} {duration}"
                part.update(training_fields={"strength": strength}, description=strength, watch_loads=[],
                            e_usable=permitted, ai_structure_status="e_validated" if permitted else "e_unavailable")
                part.pop("analysis_note", None)
                continue
            is_alternative = bool(fields.get("alt"))
            # Chat is most valuable when fixed recognition could not name a
            # Main yet. Valid measured running laps are enough to open E; only
            # a checked proposal may later enable Use/Add.
            if not (part.get("watch_loads")
                    or (is_alternative and part.get("alternative_laps"))):
                part["ai_structure_status"] = "e_unavailable"
                continue
            try:
                facts = lap_facts(part)
            except (ValueError,KeyError,TypeError):
                continue
            if not 1 <= len(facts) <= 200:
                part["ai_structure_status"] = "e_unavailable"
                continue
            if not permitted:
                part["ai_structure_status"] = "e_unavailable"
                part["chat_reply"] = "AI permission is required before MiLa can analyze or discuss this FIT recording. You can enable it on your COROS or FIT upload page."
                continue
            # Keep existing conversation identities stable across save-format fixes.
            identity = conversation_identity(request.user.pk,athlete.pk,session.get("start"),facts)
            conversation,_ = GarminEConversation.objects.get_or_create(user=request.user,athlete=athlete,
                activity_key=identity,defaults={"state":combined_seed or {}})
            if combining and combined_seed:
                GarminEConversation.objects.filter(pk=conversation.pk).update(state=combined_seed, updated_at=timezone.now())
                conversation.state = deepcopy(combined_seed)
            state = conversation.state or {"history":[],"part":deepcopy(part),"proposal":None,"basis":"auto"}
            # One complete Alternative lap needs no model interpretation or interval
            # split. Validate it through the same compiler, including old conversations
            # that only discussed it and never returned a usable assignment.
            if (request.method == "GET" and is_alternative and len(facts)==1
                    and (not state["part"].get("e_usable") or (
                        not state["part"].get("watch_loads")
                        and (state["part"].get("training_fields") or {}).get("alt") ==
                            f"{part.get('alternative_label', 'Alternative')} Work {facts[0]['duration_s']:g}s"
                        and facts[0]["duration_s"] >= 60
                    )) and not state.get("pending")
                    and state["basis"] in {"auto","hr"}
                    and abs(facts[0]["duration_s"]-float(part.get("alternative_duration_s") or 0))<.001):
                seconds = facts[0]["duration_s"]
                target = max(1,round(seconds/60)*60)
                if abs(target-seconds)>max(15,target*.06):
                    target = max(1,round(seconds))
                proposal = {"reps":[{"laps":[1],"target_seconds":target}]}
                try:
                    candidate = checked_proposal(part,proposal,athlete=athlete,zone_basis="hr")
                    compact = {**proposal,"format":"compact"}
                    try:
                        candidate = checked_proposal(part,compact,athlete=athlete,zone_basis="hr")
                        proposal = compact
                    except ValueError:
                        pass  # Missing HR/limits: keep exact measured duration without a zone.
                    updated_state = deepcopy(state)
                    updated_state.update(part=candidate,proposal=proposal,basis="hr")
                    updated_state["history"].append({"role":"assistant","content":
                        f"Lap 1 contains one recorded block of {seconds:g} seconds. "
                        "This block is ready to use. No separate intervals were recorded within this lap. "
                        "The measured duration and heart rate are preserved."})
                    GarminEConversation.objects.filter(pk=conversation.pk,state=conversation.state).filter(
                        Q(busy_until__isnull=True)|Q(busy_until__lt=timezone.now())).update(
                            state=updated_state,updated_at=timezone.now())
                    conversation.refresh_from_db()
                    state = conversation.state or state
                except (ValueError,KeyError,TypeError,OverflowError):
                    pass  # Unsupported measurements still require the ordinary E analysis.
            if (request.GET.get("preview") == "measured" or combining) and message is None and not analyzing:
                if state["history"] or state["part"].get("e_usable"):
                    session["parts"] = [state["part"]]
                    session["parts"][0]["e_history"] = visible_history(state["history"])
                else:
                    part["ai_structure_status"] = "e_ready"
                    part["e_auto_analyze"] = True
                continue
            if message is None and state["history"] and (not analyzing or auto_analysis):
                cached = {**state["part"], "e_history": visible_history(state["history"])}
                if (request.GET.get("consumer") == "model_f" and is_alternative and cached.get("e_usable")
                        and not cached.get("watch_loads") and not cached.get("alternative_measured_loads")):
                    try:
                        refreshed = checked_proposal(part, state["proposal"], athlete=athlete,
                                                     zone_basis=state["basis"])
                        cached["alternative_measured_loads"] = refreshed.get("alternative_measured_loads", [])
                    except (ValueError, KeyError, TypeError):
                        pass
                session["parts"] = [cached]
                continue
            acquired = GarminEConversation.objects.filter(pk=conversation.pk).filter(
                Q(busy_until__isnull=True)|Q(busy_until__lt=timezone.now())).update(
                    busy_until=timezone.now()+timezone.timedelta(seconds=70))
            if not acquired:
                return JsonResponse({"ok":False,"message":"Garmin E is still answering. Please wait.","results":[]},status=409)
            conversation.refresh_from_db()
            state = conversation.state or {"history":[],"part":deepcopy(part),"proposal":None,"basis":"auto"}
            try:
                declined = bool(message and re.fullmatch(r"(?:nee|no|cancel|annuleer)[.!]?",message,re.I))
                pending_transfer = (state.get("pending") or {}).get("final_recovery")
                if declined:
                    state.pop("pending",None)
                confirmed = bool(state.get("pending") and message and re.fullmatch(
                    r"(?:ja|yes|zeker|ok|doe maar|ja doe dat)(?:[.!]|,? (?:klopt|graag|doen|dat klopt))?",
                    message.strip(), re.I))
                initial_analysis = message is None
                turn = {"role":"user","content":message or
                    "Analyze the whole recording and explain the pattern. Provide a complete usable proposal when the measured laps support it."}
                if initial_analysis:
                    turn["automatic"] = True
                history = state["history"] + [turn]
                language_message = next((entry["content"] for entry in reversed(history)
                                         if entry["role"] == "user" and not entry.get("automatic")), None)
                compact_requested = bool(is_alternative and any(
                    m["role"]=="user" and re.search(r"compact|notatie|\d+\s*['′].*(?://|[×x*]\s*\()|\d+\s*[×x*]\s*\d+:\d{2}|\bwu\s+\d+:\d{2}",m["content"],re.I)
                    for m in history))
                current = {"training":state["part"].get("training_fields") if state["part"].get("e_usable") else None,
                           "zone_basis":state["basis"],"hr_limits":athlete.zone_hr_bpm,
                           "activity_type":part.get("alternative_label") if is_alternative else "Running",
                           "alternative_hr_correction":athlete.alternative_hr_correction if is_alternative else None,
                           "requested_presentation":"compact" if compact_requested else None,
                           "initial_analysis":initial_analysis,
                           "checked_assignment":state["proposal"],"pending_confirmation":state.get("pending")}
                deadline = monotonic()+26
                initial_retry_used = False
                explicit_compact = (
                    (explicit_alternative_compact_proposal(
                        facts, message, previous_alt=(state["part"].get("training_fields") or {}).get("alt", ""),
                    ) or alternative_display_sections(message)
                     or alternative_recovery_split(message, state["history"], state["proposal"], facts)
                     or correct_alternative_final_lap(facts, message, state["proposal"]))
                    if is_alternative else None
                )
                if is_alternative and confirmed and pending_transfer:
                    explicit_compact = state["pending"]["proposal"]
                retry_alternative = re.compile(
                    r"\s*(?:(?:ok|ja|zo|yes|okay)[,\s]+)*(?:"
                    r"(?:en\s+)?(?:nu\s+)?dat\s+(?:ook\s+)?als\s+preview|doe\s+dat"
                    r"|apply\s+(?:it|that)(?:\s+to\s+the\s+preview)?"
                    r"|probeer(?:\s+nu)?\s+(?:nog\s+eens|opnieuw)|try\s+again"
                    r"|(?:je\s+moet\s+)?(?:aanpassingen|correcties)\s+van\s+minder\s+dan\s+1\s*%"
                    r"\s+van\s+de\s+totale\s+tijd\s+(?:gewoon\s+)?accepteren)\s*[.!]?\s*",
                    re.I,
                )
                if (is_alternative and not explicit_compact and not state.get("pending")
                        and retry_alternative.fullmatch(message or "")):
                    previous_message = next((
                        entry["content"] for entry in reversed(state["history"])
                        if entry["role"] == "user" and not entry.get("automatic")
                        and not retry_alternative.fullmatch(entry["content"])
                    ), "")
                    previous_alt = (state["part"].get("training_fields") or {}).get("alt", "")
                    explicit_compact = (
                        explicit_alternative_compact_proposal(facts, previous_message, previous_alt=previous_alt)
                        or alternative_display_sections(previous_message)
                        or alternative_recovery_split(previous_message, state["history"], state["proposal"], facts)
                        or correct_alternative_final_lap(facts, previous_message, state["proposal"])
                        or explicit_alternative_compact_proposal(facts, "", previous_alt=previous_alt, retry_preview=True)
                    )
                if is_alternative and not explicit_compact and message:
                    transfer = re.search(
                        r"(?:pak|haal|neem|take|move)\s+(?:er\s+)?(\d+)\s*['′’]\s*(?:van|from)\b",
                        message, re.I,
                    )
                    source_minutes = round(facts[-1]["duration_s"] / 60)
                    if transfer and re.search(
                            rf"\b(?:cd|cool[ -]?down|(?:die|the)\s+{source_minutes}\s*['′’])",
                            message[transfer.end():], re.I):
                        for earlier in reversed(state["history"]):
                            if earlier.get("role") == "user" and (explicit_compact := explicit_alternative_compact_proposal(
                                    facts, earlier["content"], cooldown_transfer=int(transfer[1]) * 60)):
                                break
                cooldown_laps = (state["proposal"] or {}).get("cooldown_laps")
                if cooldown_laps is None:
                    cooldown_laps = [index for index, load in enumerate(part.get("watch_loads") or [], 1)
                                     if load.get("segment") == "CD"]
                literal_plan = explicit_running_plan(facts, message, cooldown_laps=cooldown_laps) if not is_alternative else None
                explicit_distance = literal_plan
                explanation_only = bool(message and re.match(
                    r"\s*(?:waarom|hoe komt het|why|how come)\b", message, re.I,
                ))
                local_basis = state["basis"]
                local_reply = "The checked proposal shows the corrected sprint distance."
                set_request = distance_set_notation(message or "") if not is_alternative else None
                full_mixed_request = set_request and re.match(
                    r"^\s*\d+\s*m\s*(?:z1|(?:wu|warm[ -]?up)(?:\s*z[12])?)\s*//", message, re.I,
                )
                if not set_request and message and not is_alternative and re.search(
                    r"\b(?:probeer|opnieuw|try again|(?:zegt|zeg) het maar je doet het niet|dat zeg je maar doe je niet)\b",
                    message, re.I,
                ):
                    set_request = next((
                        notation for turn in reversed(state["history"])
                        if turn["role"] == "user" and (notation := distance_set_notation(turn["content"]))
                    ), None)
                if literal_plan:
                    local_reply = "The checked preview uses your warmup and work blocks in the order you supplied."
                    local_basis = state["basis"] if state["proposal"] else "pace"
                elif message and not is_alternative and not explanation_only and not full_mixed_request:
                    base = state["proposal"] or complete_partial_running_proposal(part, {
                        "warmup_laps": [i for i, load in enumerate(part["watch_loads"], 1)
                                        if load.get("segment") == "WU"],
                    })
                    explicit_distance = correct_short_rep_distance(base, message)
                    if explicit_distance is None and set_request:
                        explicit_distance = explicit_distance_sets(base, set_request)
                        if explicit_distance is not None:
                            local_reply = "The requested set structure is shown in the checked preview."
                    if explicit_distance is not None and not state["proposal"]:
                        # The measured preview uses pace zones. A local sprint
                        # correction must not introduce HR reclassification.
                        local_basis = "pace"
                    elif state["proposal"] and re.fullmatch(
                        r"\s*(?:kijk naar|gebruik)\s+(?:de\s+)?(?:snelheid|tempo)(?:\s+voor de zones)?[.!]?\s*",
                        message, re.I,
                    ):
                        explicit_distance = base
                        local_basis = "pace"
                        local_reply = "The zones have been recalculated using pace."
                    elif explicit_distance is None and state["proposal"]:
                        corrected, changed = apply_explicit_zone_labels(base, message)
                        if changed:
                            explicit_distance = corrected
                            local_reply = "The checked proposal shows the requested zone correction."
                    if explicit_distance is not None:
                        try:
                            checked_proposal(part, explicit_distance, athlete=athlete, zone_basis=local_basis)
                        except (ValueError, TypeError, KeyError, OverflowError, ZeroDivisionError):
                            explicit_distance = None
                try:
                    answer = ({"reply": "The cooldown stays as shown in the checked preview.", "intent": "discuss"}
                    if declined and pending_transfer else {
                        "reply": "The requested notation fits the measured laps and is shown in the checked preview.",
                        "intent": "update", "zone_basis": "hr", "proposal": explicit_compact,
                    } if explicit_compact else {
                        "reply": local_reply,
                        "intent": "update", "zone_basis": local_basis, "proposal": explicit_distance,
                    } if explicit_distance else {
                        "reply": "The requested set structure could not be applied. The distances do not identify one valid sequence of work reps.",
                        "intent": "discuss", "zone_basis": state["basis"], "proposal": None,
                    } if set_request and not explanation_only else request_model(
                        facts, history, current,
                        "Answer the user's question directly from the current preview and lap facts. Do not propose changes.",
                        timeout=16,
                    ) if explanation_only else request_model(facts, history, current, timeout=16))
                except OSError:
                    remaining = deadline-monotonic()
                    if remaining < 3:
                        raise
                    answer = request_model(
                        facts, history, current,
                        "The previous service request timed out. Answer concisely now; return a complete proposal "
                        "when supported and do not repeat the conversation.",
                        timeout=min(8, remaining),
                    )
                    initial_retry_used = True
                if explanation_only:
                    answer = {"reply": answer["reply"], "zone_basis": state["basis"]}
                    compact_requested = False
                if (message and not is_alternative and state["proposal"]
                        and answer.get("intent") == "zone_basis"
                        and answer.get("zone_basis") in {"auto", "pace", "hr"}):
                    explicit_distance = deepcopy(state["proposal"])
                    answer = {**answer, "intent": "update", "proposal": explicit_distance,
                              "confirmation_required": False}
                proposal = answer.get("proposal")
                def apply_conversation_corrections(value):
                    if not isinstance(value, dict):
                        return value
                    value = deepcopy(value)
                    if isinstance(value.get("presentation"), dict):
                        value["presentation"].pop("cooldown_transfer", None)
                        value["presentation"].pop("interval_work_zone", None)
                    prior = state.get("proposal") or {}
                    for key in ("explicit_role_zones", "explicit_lap_zones", "zone_labels", "explicit_sprint_sequences"):
                        value.pop(key, None)
                        if key in prior:
                            value[key] = deepcopy(prior[key])
                    # The checked proposal carries accepted corrections. A
                    # rejected earlier request must not block this turn again.
                    value, _ = apply_explicit_zone_labels(value, message)
                    return value
                basis = answer.get("zone_basis",state["basis"])
                if isinstance(proposal, dict) and explicit_distance is None:
                    proposal = deepcopy(proposal)
                    prior_roles = (state.get("proposal") or {}).get("explicit_role_zones")
                    proposal.pop("explicit_role_zones", None)
                    if isinstance(prior_roles, dict):
                        proposal["explicit_role_zones"] = deepcopy(prior_roles)
                    prior_labels = (state.get("proposal") or {}).get("zone_labels")
                    if isinstance(prior_labels, list):
                        proposal["zone_labels"] = deepcopy(prior_labels)
                    else:
                        proposal.pop("zone_labels", None)
                labeled_proposal, explicit_zone_update = (proposal, False) if explanation_only or explicit_distance is not None or explicit_compact else apply_explicit_zone_labels(
                    proposal if proposal is not None else state.get("proposal"), message
                )
                explicit_sprint_update = bool(
                    explicit_zone_update
                    and re.search(r"\([^()]*\d+\s*m?\s*[-–—/]", message or "", re.I)
                    and re.search(r"\bz\s*6\b", message or "", re.I)
                )
                if explicit_zone_update:
                    proposal = labeled_proposal
                action_requested = bool(message and not explanation_only and (
                    re.search(r"\b(?:voorstel|proposal|gebruik|gebruiken|use|usen|apply|toepassen|overnemen|aanpassen|corrigeer|update|maak\s+er|make\s+it|zet\s+het|noteer)\b",message,re.I)
                    or explicit_zone_update
                    or (re.fullmatch(r"(?:ja|yes|ok|doe maar)[.!]?",message,re.I) and state["history"]
                        and re.search(r"voorstel|gebruik|use|apply|toepassen",state["history"][-1]["content"],re.I))))
                wants_update = (initial_analysis or action_requested or answer.get("intent") == "update" or
                    (compact_requested and (state.get("proposal") or {}).get("format")!="compact"))
                if declined and pending_transfer:
                    wants_update = False
                repair_used = initial_retry_used
                if confirmed:
                    proposal = state["pending"]["proposal"]
                    basis = state["pending"]["basis"]
                error, candidate = None, None
                time_group_adjusted = False
                if basis not in {"auto","pace","hr"}:
                    raise ValueError("Garmin E returned an invalid zone basis.")
                if proposal is None and basis != state["basis"]:
                    proposal = state["proposal"]
                if (proposal is None and wants_update) or (compact_requested and isinstance(proposal,dict) and proposal.get("format")!="compact"):
                    remaining = deadline-monotonic()
                    if remaining >= 3:
                        answer = request_model(facts,history,current,
                            ("Initial analysis must immediately provide a usable complete proposal when the measured pattern is clear. Do not ask the user whether to create it. "
                             if initial_analysis else
                             "The user wants the agreed correction in the usable preview, but no proposal was returned. ") +
                            "Return intent:update and the FULL updated lap assignment, preserving untouched laps. "
                            "For requested compact Alternative notation include proposal.format=compact and presentation targets/zones matching the request and measured evidence. "
                            "If unsupported, explain the concrete measurement mismatch without claiming an update.",
                            timeout=min(20,remaining))
                        proposal = answer.get("proposal")
                        basis = answer.get("zone_basis",state["basis"])
                        repair_used = True
                if proposal is not None:
                    try:
                        if explicit_distance is None and not explicit_compact:
                            proposal = apply_conversation_corrections(proposal)
                        if wants_update:
                            proposal = complete_partial_running_proposal(part, proposal)
                        if explicit_distance is None:
                            proposal, time_group_adjusted = prefer_measured_time_groups(part, proposal)
                        if compact_requested and proposal.get("format")!="compact":
                            raise ValueError("De gevraagde compacte notatie ontbreekt nog in de laptoewijzing.")
                        candidate = checked_proposal(part,proposal,athlete=athlete,zone_basis=basis,
                            confirmed_overrun=confirmed or answer.get("confirmation_required") is True)
                    except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError) as exc:
                        error = str(exc)
                        # One repair, with the original facts and concrete measurement feedback.
                        remaining = deadline-monotonic()
                        if remaining >= 3 and not repair_used and not explicit_compact:
                            answer = request_model(facts,history,current,error,timeout=min(20,remaining))
                            proposal = answer.get("proposal")
                            basis = answer.get("zone_basis",state["basis"])
                            if proposal is not None:
                                try:
                                    proposal = apply_conversation_corrections(proposal)
                                    if wants_update:
                                        proposal = complete_partial_running_proposal(part, proposal)
                                    proposal, time_group_adjusted = prefer_measured_time_groups(part, proposal)
                                    if compact_requested and proposal.get("format")!="compact":
                                        raise ValueError("De gevraagde compacte notatie ontbreekt nog in de laptoewijzing.")
                                    candidate = checked_proposal(part,proposal,athlete=athlete,zone_basis=basis,
                                        confirmed_overrun=answer.get("confirmation_required") is True)
                                    error = None
                                except (ValueError,TypeError,KeyError,OverflowError,ZeroDivisionError) as exc:
                                    error = str(exc)
                reply = answer["reply"]
                if candidate and is_alternative and proposal.get("format") == "compact":
                    reply = "The checked preview shows: " + candidate["training_fields"]["alt"]
                if candidate and explicit_sprint_update:
                    reply = ("The checked preview shows one short sprint block. "
                             "The sprint and recovery laps remain in their recorded order.")
                if wants_update and not candidate and not error and answer.get("intent") == "update":
                    reply = "The checked proposal is unchanged." + (" The requested change did not produce a usable proposal." if not error else "")
                if candidate and time_group_adjusted:
                    reply += "\n\nThe work blocks have nearly identical whole-minute durations, so the checked proposal shows timed reps."
                if error:
                    reply = "The proposal could not be applied to the measured laps: " + error
                if candidate and answer.get("confirmation_required") is True and not confirmed:
                    state["pending"] = {"proposal":proposal,"basis":basis}
                    candidate = None
                    reply += "\n\nReply affirmatively if you want to use this proposal. The measured times are preserved."
                final_recovery = None
                if (is_alternative and not declined and not confirmed and not explanation_only
                        and answer.get("confirmation_required") is not True):
                    if candidate and explicit_compact and (proposal.get("presentation") or {}).get("cooldown_transfer"):
                        final_recovery = proposal
                        candidate = None
                        reply = "The current preview stays as shown."
                    else:
                        base = proposal if candidate else state.get("proposal")
                        final_recovery = alternative_final_recovery_proposal(facts, base)
                        if final_recovery:
                            try:
                                split_candidate = checked_proposal(part, final_recovery, athlete=athlete, zone_basis=basis)
                            except (ValueError, TypeError, KeyError, OverflowError):
                                final_recovery = None
                            else:
                                targets = {rep["target_seconds"] for rep in base["reps"]}
                                if candidate and not explicit_compact and len(targets) == 1 and len(base["reps"]) >= 3:
                                    seconds = final_recovery["presentation"]["cooldown_transfer"]
                                    candidate, proposal = split_candidate, final_recovery
                                    final_recovery = None
                                    reply = (f"The checked preview uses {seconds} seconds from the start of cooldown "
                                             f"as the final recovery.\n\n{candidate['training_fields']['alt']}")
                    if final_recovery:
                        seconds = final_recovery["presentation"]["cooldown_transfer"]
                        period = "first minute" if seconds == 60 else f"first {seconds} seconds"
                        reply += (f"\n\nI can use the {period} of the cooldown as the final Z1 recovery. "
                                  "The remaining time stays in cooldown, and the total measured time stays the same. "
                                  "Reply yes to apply this split.")
                updated = candidate or deepcopy(state["part"])
                updated.pop("e_history",None)
                if not candidate and wants_update and not state.get("pending"):
                    if not error and not final_recovery:
                        reply = "The checked proposal is unchanged because the requested change did not produce a complete lap assignment."
                    reply += ("\n\nThe previous checked proposal is still available below."
                              if state["part"].get("e_usable") else
                              "\n\nThere is no usable checked proposal yet.")
                updated["e_update_note"] = ("Proposal updated from the measured laps." if candidate else
                    "Proposal unchanged. See the reply above." if wants_update else "")
                if reply != answer["reply"] or explicit_compact or explicit_distance or (set_request and not explanation_only):
                    reply = localize_garmin_e_notice(reply, language_message)
                updated["chat_reply"] = reply
                if candidate:
                    state.pop("pending",None)
                    updated["e_validation"] = signing.dumps(
                        [request.user.pk,athlete.pk,request.GET.get("date"),preview_digest(
                            updated["training_fields"],updated["watch_loads"])],salt="garmin-e-save")
                    state.update(proposal=proposal,basis=basis)
                if final_recovery:
                    state["pending"] = {"proposal": final_recovery, "basis": basis, "final_recovery": True}
                updated["e_final_recovery_pending"] = bool((state.get("pending") or {}).get("final_recovery"))
                history.append({"role":"assistant","content":reply})
                state.update(part=updated,history=history[-20:])
                GarminEConversation.objects.filter(pk=conversation.pk).update(state=state,updated_at=timezone.now())
                session["parts"] = [{**updated,"e_history":visible_history(state["history"])}]
            except TimeoutError:
                updated = deepcopy(state["part"])
                updated["chat_reply"] = localize_garmin_e_notice(
                    "Garmin E timed out. Your conversation and last checked proposal are preserved. Try again.", message)
                updated["ai_structure_status"] = "e_error"
                session["parts"] = [updated]
            except (OSError,ValueError,KeyError,TypeError,IndexError):
                updated = deepcopy(state["part"])
                updated["chat_reply"] = localize_garmin_e_notice(
                    "Garmin E could not finish this message. Your last checked proposal is preserved. Try again.", message)
                updated["ai_structure_status"] = "e_error"
                session["parts"] = [updated]
            finally:
                GarminEConversation.objects.filter(pk=conversation.pk).update(busy_until=None)
    for session in results:
        for part in session.get("parts",[]):
            part["description_label"] = "Checked E preview" if part.get("e_usable") else "Measured preview"
            if part.get("description"):
                part["description"] = display_pause_times(part["description"])
            if part.get("e_usable"):
                if session.get("garmin_attributions"):
                    for load in part["watch_loads"]:
                        load["garmin_attributions"] = session["garmin_attributions"]
                part["e_validation"] = signing.dumps(
                    [request.user.pk,athlete.pk,request.GET.get("date"),
                     preview_digest(part["training_fields"],part["watch_loads"])],salt="garmin-e-save")
    return JsonResponse({"ok":True,"results":results,"model":"E","message":data.get("message","")})

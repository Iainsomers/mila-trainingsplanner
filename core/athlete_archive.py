"""Portable, athlete-scoped archive. Only explicitly listed columns leave MiLa."""
import json
from datetime import timedelta
from tempfile import TemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Prefetch, Q
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from core import models as m
from core.views.calendar import _ayc_slot_loads_for_totals, _base_planning_slot_for_day


def archive(athlete, account):
    result = TemporaryFile()
    try:
        with ZipFile(result, 'w', compression=ZIP_DEFLATED, compresslevel=3) as files:
            book = Workbook(write_only=True)
            _populate(book, files, athlete, account)
            with files.open('MiLa.xlsx', 'w') as stream:
                book.save(stream)
        result.seek(0)
        return result
    except Exception:
        result.close()
        raise


def _populate(book, files, athlete, account):
    def sheet(title, fields):
        page = book.create_sheet(title)
        page.freeze_panes = 'A2'
        names = fields.split()
        for i, name in enumerate(names, 1):
            page.column_dimensions[get_column_letter(i)].width = (
                55 if name.endswith(('text', 'notes', 'comment', 'details', 'answers')) else max(17, len(name)+3)
            )

        row_number = 0

        def append(values, header=False):
            nonlocal row_number
            row_number += 1
            cells = []
            for value in values:
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False)
                if isinstance(value, str):
                    value = ILLEGAL_CHARACTERS_RE.sub('', value)
                    if len(value) > 32000:
                        path = f'Details/{title}-{row_number}-{len(cells)}.txt'
                        files.writestr(path, value)
                        value = path
                if getattr(value, 'tzinfo', None):
                    value = value.isoformat()
                cell = WriteOnlyCell(page, value=value)
                if isinstance(value, str):
                    cell.data_type = 's'  # Never evaluate athlete input as a spreadsheet formula.
                if header:
                    cell.font = Font(bold=True, color='FFFFFF')
                    cell.fill = PatternFill('solid', fgColor='174765')
                cells.append(cell)
            page.append(cells)
        append([n.replace('__', ' ').replace('_', ' ').title() for n in names], True)
        return append

    def table(title, model, fields, **filters):
        write = sheet(title, fields)
        rows = model.objects.filter(**(filters or {'athlete': athlete}))
        for row in rows.values_list(*fields.split()).iterator(chunk_size=100):
            write(row)

    info = sheet('Overview', 'field details')
    info(('Athlete', athlete.name))
    info(('Sessions', 'Stored versions include group plans and personal changes. Do not sum versions.'))
    info(('History', 'Group assignments reflect current membership. See Diary for completion and Base for recurring rules.'))
    info(('Stats', 'Weekly load uses planner rules. Planned sessions can count even without a completion check.'))
    info(('Files', 'FIT contains original uploads. Details contains values too long for Excel.'))
    for field in athlete._meta.fields:
        if field.name.startswith(('pr_', 'target_pr_', 'zone_', 'lactate_')) or field.name in ('vdot', 'cycling_ftp'):
            info((field.name, getattr(athlete, field.name)))

    sessions = sheet('Sessions', 'id date period version source running_m watch_plan_snapshot watch_training_snapshot segment_order main_pace_adjustments watch_main_reps watch_loads')
    segments = sheet('Segments', 'session date period order type text zone special pace reps distance_m duration_s norm_distance_m alternative_details strength')
    loads = sheet('Loads', 'session date period kind zone meters seconds details')
    weeks = {}
    dates = set()
    pause = (athlete.pause_mode or m.CoachSettings.objects.filter(user_id=athlete.owner_id)
             .values_list('pause_mode', flat=True).first() or m.CoachSettings.PAUSE_MODE_ALWAYS_STATIC)
    programs = {}
    for slot in _slots(athlete):
        dates.add(slot.date)
        period = 'AM' if slot.slot_index == 1 else 'PM'
        key = (slot.id, slot.date, period)
        data = _ayc_slot_loads_for_totals(slot, athlete, pause)
        meters = sum(float(x.get('meters') or 0) for x in data if x.get('kind') != 'alt')
        version = 'Personal' if slot.athlete_id else 'Group'
        sessions((*key, version, slot.get_source_display(), meters, slot.watch_plan_snapshot,
                  slot.watch_training_snapshot, slot.segment_order, slot.main_pace_adjustments,
                  slot.watch_main_reps, slot.watch_loads))
        for seg in slot.segments.all():
            strength = ''
            program = seg.standard_strength_program_id
            if program:
                if program not in programs:
                    programs[program] = list(m.StandardStrengthExercise.objects.filter(
                        program_id=program).order_by('order').values('exercise', 'sets', 'reps'))
                strength = programs[program]
            segments((*key, seg.order, seg.get_type_display(), seg.text, seg.zone, seg.special,
                      seg.t_type, seg.reps, seg.distance_m, seg.duration_s, seg.norm_distance_m,
                      seg.watch_alternative_data, strength))
        for item in data:
            loads((*key, *(item.get(k) for k in ('kind', 'zone', 'meters', 'seconds')), item))

    diary = sheet('Diary', 'date period checked status rpe pain comment watch_activity_id watch_activity_summary watch_activity_payload')
    for check in athlete.day_checks.order_by('date', 'slot_index').iterator(chunk_size=100):
        diary((check.date, 'AM' if check.slot_index == 1 else 'PM', check.checked,
               check.get_status_display(), check.rpe, check.pain, check.comment,
               check.watch_activity_id, check.watch_activity_summary, check.watch_activity_payload))
        dates.add(check.date)
        year, week, _ = check.date.isocalendar()
        stats = weeks.setdefault((year, week), [0, 0, 0])
        stats[0] += int(check.checked)
        if check.rpe is not None:
            stats[1] += check.rpe
            stats[2] += 1
    summary = sheet('Weekly', 'year iso_week checked average_rpe')
    for key, (count, total, n) in weeks.items():
        summary((*key, count, total/n if n else None))
    totals = sheet('Stats', 'week_start running_km z0_km z1_km z2_km z3_km z4_km z5_km z6_km alternative_minutes_by_zone')
    for week in _stats(athlete, dates, pause):
        totals((week['week_start'], week['km'], *(week['zone_km'].get(str(z), 0) for z in range(7)),
                week['alt_zone_minutes']))
    table('Logs', m.TrainingLog, 'slot_id slot__date slot__slot_index completed rpe notes')
    table('Base', m.AthleteBasePlanningSlot,
          'block__planning_kind block__effective_from block__start_month block__start_day block__end_month block__end_day weekday slot_index mode training_text running_zero_zone',
          block__athlete=athlete)
    table('Year', m.YearPlannerEntry, 'date training_type whereabouts_type note')
    table('Whereabouts', m.YearPlannerWhereabout, 'start_date end_date whereabouts_type note')
    table('Phases', m.AthleteWeekPhaseOverride, 'week_start phase')
    table('Vitals', m.AthleteDailyVital, 'date sleep_hours sleep_quality morning_hr hrv oura_fields')
    table('Recovery', m.MySasyConnection, 'measurements')
    table('Lactate', m.EvaluationLactateLog, 'date slot_index rows')
    table('Week reports', m.AthleteWeekReport, 'week_start comm_athlete match_report injuries')
    table('Questions', m.EvaluationQuestion, 'questionnaire__title id text matrix_columns',
          questionnaire_id__in=m.EvaluationResponse.objects.filter(athlete=athlete).values('questionnaire_id'))
    table('Evaluations', m.EvaluationResponse, 'submitted_at questionnaire__title answers')
    table('Focus', m.AthleteFocusPoint, 'point_key custom_label priority athlete_comment')
    if account:
        table('Comments', m.AthleteDayComment, 'date text', athlete=athlete, created_by=account)
        table('Replies', m.EvaluationReaction, 'evaluation__date evaluation__slot_index created_at text',
              evaluation__athlete=athlete, author=account)
    table('Attendance', m.RaceAttendance, 'race__date race__name race__race_type')
    table('Races', m.RaceEntry, 'race_distance__race__date race_distance__race__name race_distance__distance race_distance__custom_distance_m race_distance__category coach_selected athlete_selected target_selected')
    table('Garmin', m.GarminActivitySummary, 'activity_id activity_start activity_date distance_m duration_s device_name analysis_data')
    table('Uploads', m.GarminActivity, 'id activity_start original_filename uploaded_at parsed_data')
    for pk, raw in athlete.garmin_activities.values_list('pk', 'raw_file').iterator(chunk_size=1):
        files.writestr(f'FIT/{pk}.fit', bytes(raw))


def _slots(athlete):
    blocks = list(m.AthleteBasePlanningBlock.objects.filter(
        athlete=athlete, planning_kind=m.AthleteBasePlanningBlock.KIND_BASE
    ).prefetch_related(Prefetch('slots', to_attr='_prefetched_base_slots')).order_by('sort_order', 'start_month', 'start_day', 'id'))
    base_ids = {s.trainer_plan_id for b in blocks for s in b._prefetched_base_slots if s.trainer_plan_id}
    plans = set(m.TrainingPlan.objects.filter(
        Q(athletes=athlete) | Q(groups__athletes=athlete)
    ).values_list('pk', flat=True))
    assigned = Q(athletes=athlete) | Q(groups__athletes=athlete) | Q(logs__athlete=athlete)
    direct = set(m.TrainingSlot.objects.filter(assigned, athlete=None).values_list('pk', flat=True))
    shared = Q(plan_id__in=plans | base_ids) | Q(pk__in=direct)
    slots = m.TrainingSlot.objects.filter(Q(athlete=athlete) | (Q(athlete=None) & shared))
    for slot in slots.select_related('plan').prefetch_related('segments').order_by('date', 'slot_index', 'pk').iterator(chunk_size=100):
        if not slot.athlete_id and slot.plan_id in base_ids - plans:
            rule = _base_planning_slot_for_day({athlete.pk: blocks}, athlete.pk, slot.date, slot.slot_index)
            if not (rule and rule.mode == 'trainer' and rule.trainer_plan_id == slot.plan_id):
                if slot.pk not in direct:
                    continue
        yield slot


def _stats(athlete, dates, pause):
    # Reuse the planner's precedence rules for Flex, base and personal overrides.
    from core.views.coach import _athlete_week_distance_history
    if not dates:
        return
    plans = list(m.TrainingPlan.objects.filter(
        Q(athletes=athlete) | Q(groups__athletes=athlete) | Q(slots__athlete=athlete)
    ).exclude(plan_kind=m.TrainingPlan.PLAN_KIND_YEAR_BASIS).order_by('name').distinct())
    start, end = min(dates), max(dates)
    start -= timedelta(days=start.weekday())
    end -= timedelta(days=end.weekday())
    while start <= end:
        count = min(52, (end - start).days // 7 + 1)
        last = start + timedelta(weeks=count - 1)
        yield from _athlete_week_distance_history(
            athlete, plans, last, week_count=count, pause_mode=pause, flex_owner_id=athlete.owner_id,
        )
        start = last + timedelta(weeks=1)

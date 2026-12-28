"""Owner-only export and explicit, fail-closed athlete offboarding."""
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import CASCADE
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from core.access import is_coach_tools_only_user
from core.athlete_archive import archive
from core.models import Athlete, CoachSettings, CorosMCPConnection, GarminConnection, OuraConnection, TrainingLog
from .athlete_identity import _login_candidates, _normalize_athlete_login_value as normalize
from .common import _active_coach_user
from .garmin import unregister_garmin
from .oura import unregister_oura
from .coros_mcp import unregister_coros


def _owned(request, pk, lock=False):
    if _active_coach_user(request).pk != request.user.pk:
        raise Http404
    qs = Athlete.objects.select_for_update() if lock else Athlete.objects.all()
    return get_object_or_404(qs, owner=request.user, pk=pk)


def _account(athlete, lock=False):
    # Legacy logins have no foreign key. Never choose the first of several matches.
    name = normalize(athlete.name)
    names = [(pk, normalize(label)) for pk, label in Athlete.objects.values_list('pk', 'name')]
    ambiguous = 'A login cannot be identified uniquely. Ask an administrator to check the names and logins.'
    if not name or any(pk != athlete.pk and n == name for pk, n in names):
        return None, ambiguous
    users = get_user_model().objects.all()
    matches = []
    for user in users.only('username', 'email', 'first_name', 'last_name'):
        keys = {normalize(v) for v in _login_candidates(user)} - {''}
        if name in keys:
            if matches or any(pk != athlete.pk and n in keys for pk, n in names):
                return None, ambiguous
            matches.append(user)
    if not matches:
        return None, ''
    user = matches[0]
    if lock:
        user = users.select_for_update().get(pk=user.pk)
        keys = {normalize(v) for v in _login_candidates(user)} - {''}
        if name not in keys or any(pk != athlete.pk and n in keys for pk, n in names):
            return None, ambiguous
    if (user.is_staff or user.is_superuser or is_coach_tools_only_user(user)
            or user.groups.exists() or user.user_permissions.exists()):
        return None, ambiguous
    # Account deletion must never cascade into another athlete's data or shared plans.
    for rel in user._meta.related_objects:
        if rel.on_delete != CASCADE:
            continue
        model = rel.related_model
        if model._meta.model_name in {'polarconnection', 'coachsettings', 'wishlike', 'planlike', 'userwish'}:
            continue
        rows = model.objects.filter(**{rel.field.name: user})
        if any(f.name == 'athlete' for f in model._meta.fields):
            rows = rows.exclude(athlete=athlete)
        if rows.exists():
            return None, 'This login owns other data. Ask an administrator to review it before deletion.'
    return user, ''


def _key(athlete):
    return f'athlete-export-{athlete.pk}'


def _receipt(athlete, user):
    identifying_fields = (athlete.owner_id, athlete.pk, athlete.name, user.pk if user else None,
                          user.username if user else None)
    return salted_hmac('athlete-export', repr(identifying_fields)).hexdigest()


def _page(request, athlete, user, problem, error=''):
    if user and not request.user.has_perm('auth.delete_user'):
        problem = 'An administrator with permission to delete user accounts must handle this login.'
    return render(request, 'core/athlete_data.html', {
        'athlete': athlete, 'has_login': bool(user), 'problem': problem, 'error': error,
        'exported': request.session.get(_key(athlete)) == _receipt(athlete, user),
    }, status=400 if error else 200)


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def athlete_data(request, athlete_id):
    athlete = _owned(request, athlete_id)
    user, problem = _account(athlete)
    if request.method == 'POST':
        file = archive(athlete, user)
        request.session[_key(athlete)] = _receipt(athlete, user)
        return FileResponse(file, as_attachment=True, filename=f'MiLa-{athlete.pk}.zip')
    return _page(request, athlete, user, problem)


def _clean_selections(pk):
    def without_id(values):
        return [v for v in values if str(v) != str(pk)]

    for settings in CoachSettings.objects.select_for_update().order_by('pk'):
        changed = []
        ids = settings.dco_train_athlete_ids or []
        if without_id(ids) != ids:
            settings.dco_train_athlete_ids = without_id(ids)
            changed.append('dco_train_athlete_ids')
        for row in settings.dco_saved_selections or []:
            if isinstance(row, dict) and isinstance(row.get('athlete_ids'), list):
                ids = row['athlete_ids']
                if without_id(ids) != ids:
                    row['athlete_ids'] = without_id(ids)
                    changed.append('dco_saved_selections')
        if changed:
            settings.save(update_fields=set(changed))


@login_required
@never_cache
@require_POST
def coach_athlete_delete_view(request, athlete_id):
    connections = []
    error = _delete(request, athlete_id, connections)
    if error is not None:
        return error
    failed = [name for name, revoke, connection in connections if not revoke(connection, timeout=4)]
    return render(request, 'core/athlete_data.html', {'deleted': True, 'failed': failed})


@transaction.atomic
def _delete(request, athlete_id, connections):
    athlete = _owned(request, athlete_id, lock=True)
    user, problem = _account(athlete, lock=True)
    if TrainingLog.objects.filter(slot__athlete=athlete).exclude(athlete=athlete).exists():
        problem = 'Another athlete has logs on a personal session. Ask an administrator to review it.'
    key = _key(athlete)
    if (problem or request.session.get(key) != _receipt(athlete, user)
            or request.POST.get('name') != athlete.name or request.POST.get('received') != 'yes'
            or (user and (not request.user.has_perm('auth.delete_user')
                          or request.POST.get('login') != user.username))
            or (not user and request.POST.get('no_login') != 'yes')):
        return _page(request, athlete, user, problem, 'Nothing deleted. Check the export, name and login confirmation.')
    for label, model, revoke in (
        ('Garmin', GarminConnection, unregister_garmin),
        ('Oura', OuraConnection, unregister_oura),
        ('COROS', CorosMCPConnection, unregister_coros),
    ):
        connection = model.objects.select_for_update().filter(athlete=athlete).first()
        if connection:
            connections.append((label, revoke, connection))
    _clean_selections(athlete.pk)
    athlete.delete()
    if user:
        user.delete()
    request.session.pop(key, None)

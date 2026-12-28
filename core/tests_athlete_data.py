from datetime import date
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from core import models as m


class AthleteDataTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('owner', is_staff=True, is_superuser=True)
        self.login = users.create_user('test.runner')
        self.a = m.Athlete.objects.create(owner=self.owner, name='Test Runner', birth_year=2001, gender='X')
        self.b = m.Athlete.objects.create(owner=self.owner, name='Other Runner', birth_year=2002, gender='X')
        self.client.force_login(self.owner)
        self.url = reverse('athlete_data', args=[self.a.pk])
        self.delete = reverse('coach_athlete_delete', args=[self.a.pk])
        self.confirm = dict(name=self.a.name, received='yes', login=self.login.username)
        self.plan = m.TrainingPlan.objects.create(owner=self.owner, name='Shared')
        self.plan.athletes.add(self.a, self.b)
        self.day = date(2020, 1, 1)
        for athlete, text in [(None, 'Group run'), (self.a, '=1+2'), (self.b, 'Private run')]:
            slot = self.plan.slots.create(date=self.day, slot_index=1, athlete=athlete)
            slot.segments.create(type='CORE', text=text, distance_m=1200)
        self.a.day_checks.create(date=self.day, checked=True, rpe=5, updated_by=self.login)
        self.a.week_reports.create(week_start=self.day, comm_trainer='Secret note', comm_athlete='Feeling fine')
        self.a.garmin_activities.create(raw_file=b'original', original_filename='../bad.fit')

    def download(self):
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        return ZipFile(BytesIO(b''.join(response.streaming_content)))

    def test_archive(self):
        m.GarminConnection.objects.create(athlete=self.a, access_token='Secret token', data_consent_at=timezone.now())
        self.a.day_comments.create(date=self.day, text='Own words', created_by=self.login)
        self.a.daily_vitals.create(date=self.day, hrv=50)
        self.a.garmin_activities.update(parsed_data={'detail': 'x'*40000})
        with self.download() as files:
            self.assertEqual(files.read(f'FIT/{self.a.garmin_activities.get().pk}.fit'), b'original')
            self.assertTrue(any(f.startswith('Details/') for f in files.namelist()))
            book = load_workbook(BytesIO(files.read('MiLa.xlsx')))
            values = [cell.value for page in book for row in page for cell in row]
            for value in ('Group run', 'Main', '=1+2', 'Feeling fine', 'Own words', 50):
                self.assertIn(value, values)
            for value in ('Secret token', 'Private run', 'Secret note'):
                self.assertNotIn(value, values)
            self.assertFalse(any(c.data_type == 'f' for row in book['Segments'] for c in row))
            self.assertEqual(book['Weekly']['D2'].value, 5)

    def test_owner_only(self):
        for user in (self.login, get_user_model().objects.create_user('other', is_staff=True)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.post(self.url).status_code, 404)
            self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 404)

    def test_confirmations(self):
        self.assertEqual(self.client.get(self.delete).status_code, 405)
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 400)
        self.download().close()
        for field in self.confirm:
            self.assertEqual(self.client.post(self.delete, {**self.confirm, field: ''}).status_code, 400)
        self.a.refresh_from_db()

    def test_delete(self):
        self.download().close()
        self.assertContains(self.client.get(self.url), 'Review permanent deletion')
        m.GarminConnection.objects.create(athlete=self.a, access_token='Secret token', data_consent_at=timezone.now())
        with patch('core.views.garmin.requests.delete') as delete:
            delete.return_value.status_code = 204
            self.assertContains(self.client.post(self.delete, self.confirm), 'Athlete deleted')
            delete.assert_called_once()
        self.assertFalse(m.Athlete.objects.filter(pk=self.a.pk).exists())
        self.assertFalse(get_user_model().objects.filter(pk=self.login.pk).exists())
        self.assertFalse(m.GarminActivity.objects.exists())
        self.assertEqual(self.plan.athletes.get(), self.b)
        self.assertEqual(self.plan.slots.count(), 2)

    def test_ambiguous(self):
        self.download().close()
        self.b.name = 'Test_Runner'
        self.b.save()
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 400)
        self.login.refresh_from_db()

    def test_shared_login(self):
        self.download().close()
        self.b.day_checks.create(date=self.day, updated_by=self.login)
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 400)
        self.b.day_checks.get()

    def test_settings(self):
        self.assertContains(self.client.get(reverse('coach_athlete_edit', args=[self.a.pk])), self.url)

    def test_no_login(self):
        self.login.delete()
        self.download().close()
        form = dict(name=self.a.name, received='yes')
        self.assertEqual(self.client.post(self.delete, form).status_code, 400)
        self.assertContains(self.client.post(self.delete, dict(form, no_login='yes')), 'Athlete deleted')

    def test_no_user_permission(self):
        self.owner.is_superuser = False
        self.owner.save()
        self.download().close()
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 400)
        self.login.refresh_from_db()

    def test_view_as(self):
        viewer = get_user_model().objects.create_user('viewer', is_staff=True)
        m.CoachAccess.objects.create(owner=self.owner, grantee=viewer, can_edit=True)
        self.client.force_login(viewer)
        session = self.client.session
        session['active_coach_owner_id'] = self.owner.pk
        session.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 404)

    def test_external_failure_and_selection_cleanup(self):
        self.download().close()
        settings, _ = m.CoachSettings.objects.get_or_create(user=self.owner)
        settings.dco_train_athlete_ids = [self.a.pk, self.b.pk]
        settings.dco_saved_selections = [{'athlete_ids': [str(self.a.pk), self.b.pk]}]
        settings.save()
        m.OuraConnection.objects.create(athlete=self.a, access_token='oura', health_data_consent_at=timezone.now())
        m.CorosMCPConnection.objects.create(athlete=self.a, access_token='coros', consented_at=timezone.now())
        with patch('core.views.oura.requests.get') as get, patch('core.views.coros_mcp.requests.post') as post:
            get.return_value.status_code = 403
            post.return_value.status_code = 200
            self.assertContains(self.client.post(self.delete, self.confirm), 'not confirmed by Oura')
            post.assert_called_once()
        settings.refresh_from_db()
        self.assertEqual(settings.dco_train_athlete_ids, [self.b.pk])
        self.assertEqual(settings.dco_saved_selections, [{'athlete_ids': [self.b.pk]}])
        self.assertFalse(m.OuraConnection.objects.exists())
        self.assertFalse(m.CorosMCPConnection.objects.exists())

    def test_account_replaced_after_export(self):
        self.download().close()
        self.login.delete()
        replacement = get_user_model().objects.create_user('test.runner')
        self.assertEqual(self.client.post(self.delete, self.confirm).status_code, 400)
        replacement.refresh_from_db()
        self.a.refresh_from_db()

    def test_base_planning_only_on_assigned_day(self):
        plan = m.TrainingPlan.objects.create(owner=self.owner, name='Base group')
        block = m.AthleteBasePlanningBlock.objects.create(
            athlete=self.a, start_month=1, start_day=1, end_month=12, end_day=31,
            planning_kind=m.AthleteBasePlanningBlock.KIND_BASE)
        block.slots.create(weekday=self.day.weekday(), slot_index=1, mode='trainer', trainer_plan=plan)
        for index in (1, 2):
            plan.slots.create(date=self.day, slot_index=index).segments.create(type='CORE', text=f'Base {index}')
        with self.download() as files:
            book = load_workbook(BytesIO(files.read('MiLa.xlsx')))
            texts = [cell.value for cell in book['Segments']['F']]
            self.assertIn('Base 1', texts)
            self.assertNotIn('Base 2', texts)

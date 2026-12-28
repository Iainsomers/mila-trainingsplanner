from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.models import (
    Athlete, AthleteBasePlanningBlock, AthleteBasePlanningSlot, CoachAccess, CoachSettings,
    MissingScheduleAcknowledgement, PlanMembership, RaceAttendance, RaceEvent, TrainingPlan, TrainingSlot,
)


class MissingScheduleTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="reminder-coach", is_staff=True)
        self.other = get_user_model().objects.create_user(username="other-coach", is_staff=True)
        self.athlete = Athlete.objects.create(owner=self.coach, name="A Runner", birth_year=2000, gender="X")
        self.second = Athlete.objects.create(owner=self.coach, name="B Runner", birth_year=2000, gender="X")
        self.foreign = Athlete.objects.create(owner=self.other, name="Foreign Runner", birth_year=2000, gender="X")
        self.settings = CoachSettings.objects.create(user=self.coach)
        self.flex = TrainingPlan.objects.create(owner=self.coach, name=f"Flex Planner {self.coach.pk}")
        self.client.force_login(self.coach)
        self.today = date(2026, 12, 31)
        self.clock = patch("core.views.missing_schedule.timezone.localdate", return_value=self.today)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.url = reverse("missing_schedule")

    def missing(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return [athlete['id'] for athlete in response.json()['athletes']]

    def slot(self, plan, day, index=2, athlete=None, text="OFF"):
        slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=index, athlete=athlete)
        if text:
            slot.segments.create(type="CORE", text=text, order=1)
        return slot

    def save_choice(self, athlete, action, day=None):
        return self.client.post(self.url, {"athlete": athlete.pk, "action": action, "day": (day or self.today).isoformat()})

    def test_windows_and_am_or_pm(self):
        self.assertEqual(self.missing(), [self.athlete.pk, self.second.pk])
        self.slot(self.flex, self.today, athlete=self.athlete)
        self.slot(self.flex, self.today + timedelta(days=3), athlete=self.athlete)
        self.slot(self.flex, self.today + timedelta(days=7), index=1, athlete=self.second)
        self.assertEqual(self.missing(), [self.athlete.pk, self.second.pk])
        for days, expected in ((3, [self.second.pk]), (7, []), (1, [self.athlete.pk, self.second.pk])):
            response = self.client.post(reverse("settings"), {"action": "autosave", "field": "missing_schedule_days", "value": str(days)})
            self.assertEqual(response.status_code, 204)
            self.assertEqual(self.missing(), expected)
        self.slot(self.flex, self.today + timedelta(days=1), index=1, athlete=self.athlete)
        self.assertEqual(self.missing(), [self.second.pk])
        self.assertEqual(self.client.post(reverse("settings"), {"action": "autosave", "field": "missing_schedule_days", "value": "2"}).status_code, 400)

    def test_inherited_group_base_training_and_empty_override(self):
        tomorrow = self.today + timedelta(days=1)
        plan = TrainingPlan.objects.create(owner=self.coach, name="Group schedule", plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        PlanMembership.objects.create(plan=plan, athlete=self.athlete)
        self.slot(plan, tomorrow)
        block = AthleteBasePlanningBlock.objects.create(athlete=self.second, start_month=1, start_day=1, end_month=12, end_day=31)
        AthleteBasePlanningSlot.objects.create(block=block, weekday=tomorrow.weekday(), slot_index=1, mode="training", training_text="CORE=30' Z1")
        self.assertEqual(self.missing(), [])
        self.slot(self.flex, tomorrow, athlete=self.athlete, text="")
        self.assertEqual(self.missing(), [self.athlete.pk])
        self.slot(self.flex, tomorrow, index=1, athlete=self.second, text="")
        self.assertEqual(self.missing(), [self.athlete.pk, self.second.pk])

    def test_base_group_assignment_and_race(self):
        tomorrow = self.today + timedelta(days=1)
        plan = TrainingPlan.objects.create(owner=self.coach, name="Assigned group", plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        block = AthleteBasePlanningBlock.objects.create(athlete=self.athlete, start_month=1, start_day=1, end_month=12, end_day=31)
        AthleteBasePlanningSlot.objects.create(block=block, weekday=tomorrow.weekday(), slot_index=2, mode="trainer", trainer_plan=plan)
        self.slot(plan, tomorrow)
        race = RaceEvent.objects.create(owner=self.coach, name="New Year's race", date=tomorrow)
        RaceAttendance.objects.create(race=race, athlete=self.second)
        self.assertEqual(self.missing(), [])
        self.slot(plan, tomorrow, athlete=self.athlete, text="")
        self.assertEqual(self.missing(), [self.athlete.pk])

    def test_acknowledgement_expires_and_is_scoped(self):
        self.assertEqual(self.save_choice(self.athlete, "noted").status_code, 200)
        self.assertEqual(self.save_choice(self.second, "month_off").status_code, 200)
        self.assertEqual(self.missing(), [])
        self.assertEqual(self.save_choice(self.second, "noted").status_code, 200)
        self.assertEqual(MissingScheduleAcknowledgement.objects.get(athlete=self.second).suppressed_until, date(2027, 1, 31))
        self.assertEqual(self.save_choice(self.foreign, "noted").status_code, 404)
        self.clock.stop()
        with patch("core.views.missing_schedule.timezone.localdate", return_value=date(2027, 1, 1)):
            self.assertEqual(self.missing(), [self.athlete.pk])
            self.assertEqual(self.save_choice(self.athlete, "noted").status_code, 409)
        with patch("core.views.missing_schedule.timezone.localdate", return_value=date(2027, 1, 31)):
            self.assertEqual(self.missing(), [self.athlete.pk, self.second.pk])
        self.clock.start()
        CoachAccess.objects.create(owner=self.other, grantee=self.coach, can_edit=False)
        session = self.client.session
        session["active_coach_owner_id"] = self.other.pk
        session.save()
        self.assertEqual(self.save_choice(self.athlete, "noted").status_code, 404)
        self.client.force_login(get_user_model().objects.create_user(username="athlete-only"))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_shared_coach_view_uses_owner_settings_and_shared_choices(self):
        colleague = get_user_model().objects.create_user(username="second-viewer", is_staff=True)
        access = CoachAccess.objects.create(owner=self.other, grantee=self.coach, can_edit=False)
        CoachAccess.objects.create(owner=self.other, grantee=colleague, can_edit=True)
        private = Athlete.objects.create(owner=self.other, name="Private Runner", birth_year=2000, gender="X", is_private=True)
        shared_second = Athlete.objects.create(owner=self.other, name="Second Shared", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=self.other, missing_schedule_days=3)
        shared_flex = TrainingPlan.objects.create(owner=self.other, name=f"Flex Planner {self.other.pk}")
        self.slot(shared_flex, self.today + timedelta(days=3), athlete=shared_second)
        session = self.client.session
        session["active_coach_owner_id"] = self.other.pk
        session.save()
        self.assertEqual(self.missing(), [self.foreign.pk])
        self.assertContains(self.client.get(reverse("settings")), f'data-url="{self.url}?coach={self.other.pk}"')
        self.assertEqual(self.save_choice(private, "month_off").status_code, 404)
        scoped_url = f"{self.url}?coach={self.other.pk}"
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.pk
        session.save()
        self.assertEqual(self.client.post(scoped_url, {"athlete": self.foreign.pk, "action": "month_off", "day": self.today.isoformat()}).status_code, 200)
        self.assertTrue(MissingScheduleAcknowledgement.objects.filter(coach=self.other, athlete=self.foreign).exists())
        self.assertEqual(self.missing(), [self.athlete.pk, self.second.pk])
        access.delete()
        self.assertEqual(self.client.get(scoped_url).status_code, 403)
        self.assertEqual(self.client.post(scoped_url, {"athlete": self.foreign.pk, "action": "noted", "day": self.today.isoformat()}).status_code, 403)
        self.client.force_login(colleague)
        self.assertEqual(self.client.get(scoped_url).json()["athletes"], [])
        self.client.force_login(self.other)
        self.assertEqual(self.missing(), [private.pk])

    def test_popup_and_settings_are_rendered(self):
        page = self.client.get(reverse("settings"))
        self.assertContains(page, 'The following athletes have no schedule:')
        self.assertContains(page, 'One whole day')
        self.assertContains(page, '3 whole days')
        self.assertContains(page, 'One whole week')
        self.assertContains(page, 'data-bs-keyboard="false"')

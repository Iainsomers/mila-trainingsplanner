from django.contrib.auth import get_user_model
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import json
import os
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.template.loader import get_template, render_to_string
from django.utils import timezone
from django.urls import reverse

from core.models import Athlete, AthleteBasePlanningBlock, AthleteBasePlanningSlot, AthleteDailyVital, AthleteDayCheck, AthleteWeekReport, AthleteFocusPoint, CoachAccess, CoachEvaluationSharing, CoachSettings, EvaluationQuestion, EvaluationQuestionnaire, EvaluationResponse, FocusPointComment, Group, MatchAthleteRecord, MatchOverview, NewFeature, PlanLike, PlanMembership, PlannedChange, PolarConnection, RaceEntry, RaceEvent, RaceEventDistance, StandardStrengthProgram, Team, TrainingPlan, TrainingSegment, TrainingSlot, UserWish, WishLike, YearPlannerEntry, YearPlannerWhereabout
from core.focus_point_import import FOCUS_POINT_HEADERS
from core.views.calendar import _annotate_slot_segment_display_times, _ayc_pause_distance_m, _ayc_slot_loads_for_totals, _ayc_slot_session_km, _clone_slot_for_display, _segment_hr_label, _segment_rep_time_label, _virtual_slot_from_base_training, _watch_actual_time_label, _watch_segment_loads, _whereabout_dots
from core.views.coach import (
    _athlete_week_distance_history,
    _effective_week_distance_m,
    _build_alternative_watch_suggestion,
    _build_polar_v4_lap_suggestion,
    _polar_v4_normalize_exercise_samples,
    _polar_v4_sample_activities,
    _planned_interval_structure,
    _parse_match_athlete_records,
    _parse_match_participants,
    _parse_match_schedule,
    _parse_pr_time_to_seconds,
    _race_line_text,
    _race_selected_count,
    _watch_activities_for_plan,
    _watch_plan_is_clear_mismatch,
    _watch_v4_sessions_for_plan,
)
from core.views.polar_raw import type_a_description, type_a_training_fields


def _focus_comments_xlsx(rows):
    """Build a small standards-compliant enough inline-string XLSX test fixture."""
    headers = ["", *FOCUS_POINT_HEADERS.keys()]

    def column_name(number):
        result = ""
        while number:
            number, remainder = divmod(number - 1, 26)
            result = chr(65 + remainder) + result
        return result

    all_rows = [headers, *rows]
    xml_rows = []
    for row_index, values in enumerate(all_rows, start=1):
        cells = []
        for column_index, value in enumerate(values, start=1):
            if value is None or value == "":
                continue
            reference = f"{column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{reference}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
            )
        xml_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    worksheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    )
    workbook = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Comments" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    relationships = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
    return output.getvalue()


class SecurityHeadersTests(TestCase):
    def test_security_headers_are_present(self):
        response = self.client.get("/login/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(
            response["Cross-Origin-Opener-Policy"],
            "same-origin-allow-popups",
        )


class NewPlansWishesTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username="admin",
            password="secret",
            is_staff=True,
            is_superuser=True,
        )
        self.user = get_user_model().objects.create_user(
            username="wish-user",
            password="secret",
            first_name="Wish",
            last_name="Owner",
        )
        self.other_user = get_user_model().objects.create_user(
            username="wish-liker",
            password="secret",
            first_name="Like",
            last_name="Person",
        )

    def test_dashboard_and_wishes_page_are_available_to_every_user(self):
        self.client.force_login(self.user)

        dashboard = self.client.get("/")
        self.assertContains(dashboard, "New, Plans, Wishes")
        self.assertNotContains(dashboard, "Go to admin")

        response = self.client.get("/new-plans-wishes/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Here you can see what new features")
        self.assertNotContains(response, "Add new feature")

    def test_only_admin_account_sees_admin_dashboard_card(self):
        self.client.force_login(self.admin)
        admin_dashboard = self.client.get("/")
        self.assertContains(admin_dashboard, 'href="/admin/"')
        self.assertContains(admin_dashboard, 'class="card h-100 dashboard-tile"')

    def test_user_can_only_have_three_active_wishes(self):
        self.client.force_login(self.user)
        for number in range(3):
            response = self.client.post(
                "/new-plans-wishes/",
                {"action": "add_wish", "title": f"Wish {number}"},
            )
            self.assertEqual(response.status_code, 302)

        response = self.client.post(
            "/new-plans-wishes/",
            {"action": "add_wish", "title": "Fourth wish"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "up to 3 active wishes")
        self.assertEqual(UserWish.objects.filter(author=self.user, status=UserWish.STATUS_ACTIVE).count(), 3)

    def test_wish_author_and_admin_can_edit_but_other_users_cannot(self):
        wish = UserWish.objects.create(author=self.user, title="Original", description="Old details")

        self.client.force_login(self.user)
        owner_page = self.client.get(f"/new-plans-wishes/?section=wishes&edit_wish={wish.id}")
        self.assertContains(owner_page, 'name="action" value="update_wish"')
        owner_save = self.client.post("/new-plans-wishes/", {
            "action": "update_wish",
            "wish_id": wish.id,
            "title": "Owner edit",
            "description": "Updated by owner",
        })
        self.assertEqual(owner_save.status_code, 302)
        wish.refresh_from_db()
        self.assertEqual((wish.title, wish.description), ("Owner edit", "Updated by owner"))

        self.client.force_login(self.other_user)
        other_page = self.client.get(f"/new-plans-wishes/?section=wishes&edit_wish={wish.id}")
        self.assertNotContains(other_page, 'name="action" value="update_wish"')
        other_save = self.client.post("/new-plans-wishes/", {
            "action": "update_wish",
            "wish_id": wish.id,
            "title": "Unauthorized edit",
            "description": "Should not save",
        })
        self.assertEqual(other_save.status_code, 403)
        wish.refresh_from_db()
        self.assertEqual(wish.title, "Owner edit")

        self.client.force_login(self.admin)
        admin_page = self.client.get(f"/new-plans-wishes/?section=wishes&edit_wish={wish.id}")
        self.assertContains(admin_page, 'name="action" value="update_wish"')
        admin_save = self.client.post("/new-plans-wishes/", {
            "action": "update_wish",
            "wish_id": wish.id,
            "title": "Admin edit",
            "description": "Updated by admin",
        })
        self.assertEqual(admin_save.status_code, 302)
        wish.refresh_from_db()
        self.assertEqual((wish.title, wish.description), ("Admin edit", "Updated by admin"))

    def test_wishes_are_anonymous_except_for_admin_and_can_be_liked(self):
        wish = UserWish.objects.create(author=self.user, title="Dark mode")
        self.client.force_login(self.other_user)

        response = self.client.get("/new-plans-wishes/")
        self.assertContains(response, "Dark mode")
        self.assertNotContains(response, "Wish Owner")

        like_response = self.client.post(
            "/new-plans-wishes/",
            {"action": "toggle_like", "wish_id": wish.id},
        )
        self.assertEqual(like_response.status_code, 302)
        self.assertTrue(WishLike.objects.filter(wish=wish, user=self.other_user).exists())

        self.client.force_login(self.admin)
        admin_response = self.client.get("/new-plans-wishes/")
        self.assertContains(admin_response, "Wish Owner")
        self.assertContains(admin_response, "Like Person")

        self.client.force_login(self.user)
        own_wish_response = self.client.post(
            "/new-plans-wishes/",
            {"action": "toggle_like", "wish_id": wish.id},
        )
        self.assertEqual(own_wish_response.status_code, 302)
        self.assertFalse(WishLike.objects.filter(wish=wish, user=self.user).exists())

    def test_admin_can_turn_a_wish_into_a_prioritised_plan(self):
        wish = UserWish.objects.create(author=self.user, title="Weekly progress chart", description="Show a simple trend.")
        self.client.force_login(self.admin)

        response = self.client.post(
            "/new-plans-wishes/",
            {"action": "add_plan", "source_wish": wish.id, "urgency": "gold"},
        )

        self.assertEqual(response.status_code, 302)
        wish.refresh_from_db()
        self.assertEqual(wish.status, UserWish.STATUS_PLANNED)
        plan = PlannedChange.objects.get(source_wish=wish)
        self.assertEqual(plan.title, "Weekly progress chart")
        self.assertEqual(plan.urgency, PlannedChange.URGENCY_GOLD)

        self.client.force_login(self.user)
        like_response = self.client.post(
            "/new-plans-wishes/",
            {"action": "toggle_plan_like", "plan_id": plan.id},
        )
        self.assertEqual(like_response.status_code, 302)
        self.assertTrue(PlanLike.objects.filter(plan=plan, user=self.user).exists())

        self.client.force_login(self.admin)
        delete_response = self.client.post(
            "/new-plans-wishes/",
            {"action": "delete_plan", "plan_id": plan.id},
        )
        self.assertEqual(delete_response.status_code, 302)
        wish.refresh_from_db()
        self.assertEqual(wish.status, UserWish.STATUS_PLANNED)
        self.assertFalse(PlannedChange.objects.filter(id=plan.id).exists())

    def test_plans_are_sorted_by_medal_then_oldest_first(self):
        older_gold = PlannedChange.objects.create(title="Older gold", urgency=PlannedChange.URGENCY_GOLD)
        newer_gold = PlannedChange.objects.create(title="Newer gold", urgency=PlannedChange.URGENCY_GOLD)
        silver = PlannedChange.objects.create(title="Silver", urgency=PlannedChange.URGENCY_SILVER)
        no_medal = PlannedChange.objects.create(title="No medal")
        PlannedChange.objects.filter(id=older_gold.id).update(created_at=timezone.now() - timedelta(days=4))
        PlannedChange.objects.filter(id=newer_gold.id).update(created_at=timezone.now() - timedelta(days=2))
        self.client.force_login(self.user)

        response = self.client.get("/new-plans-wishes/")
        ordered_titles = [plan.title for plan in response.context["planned_changes"]]
        self.assertEqual(ordered_titles, ["Older gold", "Newer gold", "Silver", "No medal"])

    def test_admin_can_edit_a_plan(self):
        plan = PlannedChange.objects.create(title="Old title", description="Old details", urgency=PlannedChange.URGENCY_BRONZE)
        self.client.force_login(self.admin)

        edit_page = self.client.get(f"/new-plans-wishes/?section=plans&edit={plan.id}")
        self.assertContains(edit_page, "Old title")
        self.assertContains(edit_page, "Save")

        response = self.client.post("/new-plans-wishes/", {
            "action": "update_plan",
            "plan_id": plan.id,
            "title": "Updated title",
            "description": "Updated details",
            "urgency": PlannedChange.URGENCY_GOLD,
        })
        self.assertEqual(response.status_code, 302)
        plan.refresh_from_db()
        self.assertEqual(plan.title, "Updated title")
        self.assertEqual(plan.urgency, PlannedChange.URGENCY_GOLD)


class EvaluationFeedbackTests(TestCase):
    def test_athlete_reads_only_own_coach_feedback(self):
        self.response.coach_feedback = {str(self.text.id): {"coach_comment": "Own coach comment", "plan": "Own plan"}}
        self.response.save(update_fields=["coach_feedback"])
        other = Athlete.objects.create(owner=self.coach, name="Other feedback athlete", birth_year=2000, gender="X")
        EvaluationResponse.objects.create(questionnaire=self.form, athlete=other, coach_feedback={str(self.text.id): {"plan": "Private other plan"}})
        self.client.force_login(self.athlete_user)
        page = self.client.get(f"/evaluations/{self.form.id}/?athlete={other.id}&response={self.response.id}")
        self.assertContains(page, "Own coach comment")
        self.assertContains(page, "Own plan")
        self.assertNotContains(page, "Private other plan")
        self.assertNotContains(page, 'data-feedback-field=')
        denied = self.client.post(self.url, {"key": str(self.text.id), "field": "plan", "value": "Changed plan"})
        self.assertEqual(denied.status_code, 403)
        self.response.refresh_from_db()
        self.assertEqual(self.response.coach_feedback[str(self.text.id)]["plan"], "Own plan")

    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="Honore_Hoedt", is_staff=True)
        self.athlete_user = get_user_model().objects.create_user(username="feedbackathlete")
        self.athlete = Athlete.objects.create(owner=self.coach, name="feedbackathlete", birth_year=2000, gender="X")
        self.form = EvaluationQuestionnaire.objects.create(owner=self.coach, title="Evaluatie seizoen 2025-2026")
        self.text = EvaluationQuestion.objects.create(questionnaire=self.form, text="How was training?")
        self.matrix = EvaluationQuestion.objects.create(questionnaire=self.form, text="Development", question_type="matrix", matrix_columns=["2026"], matrix_rows=["Strength", "Endurance"])
        self.response = EvaluationResponse.objects.create(questionnaire=self.form, athlete=self.athlete, answers={str(self.text.id): "Good", str(self.matrix.id): {"0:0": "Improving"}})
        self.url = f"/evaluations/response/{self.response.id}/feedback/"
        self.client.force_login(self.coach)

    def test_feedback_saves_per_question_and_matrix_row_without_changing_answers(self):
        answers, submitted = self.response.answers, self.response.submitted_at
        for key, field, value in ((str(self.text.id), "coach_comment", "Coach advice"), (str(self.text.id), "plan", "Next steps"), (f"{self.matrix.id}:0", "plan", "Strength plan"), (f"{self.matrix.id}:1", "coach_comment", "Endurance advice")):
            saved = self.client.post(self.url, {"key": key, "field": field, "value": value})
            self.assertEqual(saved.status_code, 200)
        self.response.refresh_from_db()
        self.assertEqual(self.response.answers, answers)
        self.assertEqual(self.response.submitted_at, submitted)
        self.assertEqual(self.response.coach_feedback[str(self.text.id)], {"coach_comment": "Coach advice", "plan": "Next steps"})
        page = self.client.get(f"/evaluations/?filled={self.form.id}&response={self.response.id}")
        for value in ("Coach comment", "Plan", "Coach advice", "Strength plan", "Endurance advice", "Good", "Improving"):
            self.assertContains(page, value)
        self.client.force_login(self.athlete_user)
        fill = self.client.get(f"/evaluations/{self.form.id}/")
        self.assertContains(fill, "Coach advice")
        self.assertContains(fill, "Strength plan")
        self.assertContains(fill, "Endurance advice")
        self.assertNotContains(fill, 'data-feedback-field=')
        self.client.post(f"/evaluations/{self.form.id}/", {f"question_{self.text.id}": "Updated answer"})
        self.response.refresh_from_db()
        self.assertEqual(self.response.coach_feedback[str(self.text.id)]["plan"], "Next steps")

    def test_improvement_rows_preserve_every_existing_response_and_feedback_key(self):
        from core.views.coach import _evaluation_matrix_display_rows
        self.matrix.text = "Verbeterpunten-Geef korte input in kernwoorden"
        self.matrix.matrix_rows = ["Uithoudingsvermogen Z1-2-3,", "Uithoudingsvermogen Z4-5,", "Snelheid,", "Andere verbeterpunten"]
        self.matrix.save()
        other = Athlete.objects.create(owner=self.coach, name="Second filled athlete", birth_year=2000, gender="X")
        second = EvaluationResponse.objects.create(questionnaire=self.form, athlete=other)
        snapshots = {}
        for response in (self.response, second):
            response.answers = {str(self.matrix.id): {f"{r}:0": f"Answer {response.id}-{r}" for r in range(4)}}
            response.coach_feedback = {f"{self.matrix.id}:{r}": {"coach_comment": f"Comment {response.id}-{r}", "plan": f"Plan {response.id}-{r}"} for r in range(4)}
            response.save()
            snapshots[response.id] = (response.answers, response.coach_feedback, response.submitted_at)
        rows = _evaluation_matrix_display_rows(self.matrix)
        self.assertEqual([label for _, label in rows], ["Algemeen", "Uithoudingsvermogen Z1-2-3,", "Uithoudingsvermogen Z4-5,", "Atletische vorming", "Kracht", "Snelheid,", "Andere verbeterpunten"])
        page = self.client.get("/evaluations/")
        for response in page.context["responses"]:
            matrix = next(row for row in response.answer_rows if row["question"].pk == self.matrix.pk)
            self.assertEqual(len(matrix["matrix_rows"]), 7)
            for row in matrix["matrix_rows"]:
                key = row["feedback_key"]
                if key in snapshots[response.pk][1]:
                    original_index = key.split(":")[1]
                    self.assertEqual(row["cells"], [snapshots[response.pk][0][str(self.matrix.pk)][original_index+":0"]])
                    self.assertEqual(row["plan"], snapshots[response.pk][1][key]["plan"])
            response.refresh_from_db()
            self.assertEqual((response.answers, response.coach_feedback, response.submitted_at), snapshots[response.pk])
        key = f"{self.matrix.pk}:extra_kracht"
        self.assertEqual(self.client.post(self.url, {"key": key, "field": "plan", "value": "New strength plan"}).status_code, 200)
        self.response.refresh_from_db()
        self.assertEqual(self.response.answers, snapshots[self.response.pk][0])
        for old_key, value in snapshots[self.response.pk][1].items():
            self.assertEqual(self.response.coach_feedback[old_key], value)
        self.client.force_login(self.athlete_user)
        page = self.client.get(f"/evaluations/{self.form.pk}/")
        self.assertContains(page, "New strength plan")
        self.assertContains(page, f'name="question_{self.matrix.pk}_extra_algemeen_0"')
        data = {f"question_{self.matrix.pk}_{r}_0": f"Answer {self.response.pk}-{r}" for r in range(4)}
        data[f"question_{self.matrix.pk}_extra_algemeen_0"] = "General athlete answer"
        self.client.post(f"/evaluations/{self.form.pk}/", data)
        self.response.refresh_from_db()
        for old_key, value in snapshots[self.response.pk][0][str(self.matrix.pk)].items():
            self.assertEqual(self.response.answers[str(self.matrix.pk)][old_key], value)
        self.assertEqual(self.response.coach_feedback[key]["plan"], "New strength plan")

    def test_extra_rows_do_not_affect_other_forms_or_duplicate_existing_labels(self):
        from core.views.coach import _evaluation_matrix_display_rows
        self.matrix.text = "Verbeterpunten"
        self.matrix.matrix_rows = ["Algemeen", "Uithoudingsvermogen Z4-5", "Atletische vorming", "Kracht"]
        self.assertEqual(_evaluation_matrix_display_rows(self.matrix), list(enumerate(self.matrix.matrix_rows)))
        self.form.title = "Another form"
        self.form.save()
        self.matrix.matrix_rows = ["Uithoudingsvermogen Z4-5"]
        self.assertEqual(_evaluation_matrix_display_rows(self.matrix), list(enumerate(self.matrix.matrix_rows)))

    def test_feedback_rejects_invalid_rows_and_unauthorized_users(self):
        for key, field in ((f"{self.matrix.id}:8", "plan"), (str(self.text.id), "answers")):
            self.assertEqual(self.client.post(self.url, {"key": key, "field": field, "value": "Invalid"}).status_code, 400)
        self.client.force_login(self.athlete_user)
        self.assertEqual(self.client.post(self.url, {"key": str(self.text.id), "field": "plan", "value": "Unauthorized"}).status_code, 403)
        other = get_user_model().objects.create_user(username="feedbackother", is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.post(self.url, {"key": str(self.text.id), "field": "plan", "value": "Unauthorized"}).status_code, 404)
        self.response.refresh_from_db()
        self.assertEqual(self.response.coach_feedback, {})

    def test_feedback_is_limited_to_named_form_and_requires_edit_access(self):
        other_form = EvaluationQuestionnaire.objects.create(owner=self.coach, title="Another evaluation")
        question = EvaluationQuestion.objects.create(questionnaire=other_form, text="Other question")
        response = EvaluationResponse.objects.create(questionnaire=other_form, athlete=self.athlete, answers={str(question.id): "Other answer"})
        other_url = f"/evaluations/response/{response.id}/feedback/"
        self.assertEqual(self.client.post(other_url, {"key": str(question.id), "field": "plan", "value": "No"}).status_code, 403)
        page = self.client.get("/evaluations/")
        self.assertNotContains(page, f'class="evaluation-feedback-form" action="{other_url}"')
        self.assertContains(page, "Other answer")
        delegate = get_user_model().objects.create_user(username="feedbackdelegate", is_staff=True)
        access = CoachAccess.objects.create(owner=self.coach, grantee=delegate, can_edit=False)
        self.client.force_login(delegate)
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.id
        session.save()
        payload = {"key": str(self.text.id), "field": "plan", "value": "Delegated plan"}
        self.assertEqual(self.client.post(self.url, payload).status_code, 403)
        page = self.client.get("/evaluations/")
        self.assertContains(page, "readonly")
        access.can_edit = True
        access.save()
        self.assertEqual(self.client.post(self.url, payload).status_code, 200)


class TrackTimerTests(TestCase):
    def test_timer_page_is_available_from_planning(self):
        user = get_user_model().objects.create_user(username="timer-user", password="secret", is_staff=True)
        self.client.force_login(user)

        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotContains(dashboard, 'href="/coach-tools/"')
        self.assertContains(self.client.get('/planning/'), 'href="/coach-tools/"')

        tools = self.client.get("/coach-tools/")
        self.assertEqual(tools.status_code, 200)
        self.assertContains(tools, "Timer")
        self.assertNotContains(tools, "Match overview")
        self.assertNotContains(tools, "PR-database")

        timer = self.client.get("/timer/")
        self.assertEqual(timer.status_code, 200)
        self.assertContains(timer, "Track Timer")
        self.assertContains(timer, "1600m")
        self.assertContains(timer, 'id="timerTarget"')
        self.assertContains(timer, 'id="targetPaceLine"')
        self.assertContains(timer, "Target")
        self.assertContains(timer, "min/km")
        self.assertContains(timer, "Athlete 3")
        self.assertNotContains(timer, "Athlete 4")
        self.assertContains(timer, "track-measure-line")

    def test_coach_tools_only_user_is_limited_to_coach_tools(self):
        user = get_user_model().objects.create_user(username="coachtools", password="secret")
        self.client.force_login(user)

        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Coach tools dashboard")
        self.assertContains(dashboard, 'href="/coach-tools/"')
        self.assertNotContains(dashboard, "Go to planning")
        self.assertNotContains(dashboard, "Open Polar")
        self.assertNotContains(dashboard, "Go to admin")

        planning = self.client.get("/planning/")
        self.assertEqual(planning.status_code, 302)
        self.assertEqual(planning["Location"], "/coach-tools/")

        tools = self.client.get("/coach-tools/")
        self.assertEqual(tools.status_code, 200)
        self.assertContains(tools, "Timer")
        self.assertNotContains(tools, "Match overview")
        self.assertNotContains(tools, "PR-database")

        create_response = self.client.post("/coach-tools/match-overview/new/")
        self.assertEqual(create_response.status_code, 302)
        self.assertTrue(MatchOverview.objects.filter(owner=user).exists())

    def test_coach_tools_only_user_uses_iain_match_data(self):
        owner = get_user_model().objects.create_user(username="Iain_somers", password="secret", is_staff=True)
        user = get_user_model().objects.create_user(username="coachtools", password="secret")
        match = MatchOverview.objects.create(owner=owner, name="Shared match")
        self.client.force_login(user)

        list_response = self.client.get("/coach-tools/match-overview/")
        self.assertContains(list_response, "Shared match")

        create_response = self.client.post("/coach-tools/match-overview/new/")
        self.assertEqual(create_response.status_code, 302)
        self.assertEqual(MatchOverview.objects.filter(owner=owner).count(), 2)
        self.assertFalse(MatchOverview.objects.filter(owner=user).exists())

        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertEqual(detail.status_code, 200)

    def test_evaluations_coach_creates_and_athlete_fills_questionnaire(self):
        coach = get_user_model().objects.create_user(username="eval-coach", password="secret", is_staff=True)
        athlete_user = get_user_model().objects.create_user(username="eval_athlete", password="secret")
        athlete = Athlete.objects.create(owner=coach, name="eval athlete", birth_year=2000, gender="X")
        self.client.force_login(coach)

        dashboard = self.client.get("/")
        self.assertNotContains(dashboard, ">Evaluations<")
        self.assertContains(self.client.get("/planning/"), ">Evaluations<")

        create_response = self.client.post(
            "/evaluations/",
            {
                "title": "Wellbeing",
                "description": "Short check",
                "questions": "How do you feel?\nAny pain?",
                "matrix_title": "Development",
                "matrix_columns": "2025\n2026",
                "matrix_rows": "Strength\nEndurance",
                "is_active": "on",
            },
        )

        self.assertEqual(create_response.status_code, 302)
        questionnaire = EvaluationQuestionnaire.objects.get(title="Wellbeing")
        self.assertEqual(questionnaire.questions.count(), 3)
        matrix_question = questionnaire.questions.get(question_type=EvaluationQuestion.TYPE_MATRIX)
        self.assertEqual(matrix_question.matrix_columns, ["2025", "2026"])
        self.assertEqual(matrix_question.matrix_rows, ["Strength", "Endurance"])

        self.client.force_login(athlete_user)
        athlete_list = self.client.get("/evaluations/")
        self.assertContains(athlete_list, "Wellbeing")

        fill_page = self.client.get(f"/evaluations/{questionnaire.id}/")
        self.assertContains(fill_page, "evaluation-matrix-answer")
        self.assertContains(fill_page, "resizeMatrixAnswer")

        fill_response = self.client.post(
            f"/evaluations/{questionnaire.id}/",
            {
                f"question_{questionnaire.questions.first().id}": "Good",
                f"question_{questionnaire.questions.filter(question_type='text').last().id}": "No pain",
                f"question_{matrix_question.id}_0_0": "Solid",
                f"question_{matrix_question.id}_0_1": "Improved",
                f"question_{matrix_question.id}_1_1": "Strong",
            },
        )

        self.assertEqual(fill_response.status_code, 302)
        response = EvaluationResponse.objects.get(questionnaire=questionnaire, athlete=athlete)
        self.assertIn("Good", response.answers.values())
        self.assertEqual(response.answers[str(matrix_question.id)]["0:1"], "Improved")

        self.client.force_login(coach)
        coach_list = self.client.get("/evaluations/")
        self.assertContains(coach_list, "1 filled")
        self.assertContains(coach_list, f"questionnaireCollapse{questionnaire.id}")
        self.assertContains(coach_list, f"filledQuestionnaireCollapse{questionnaire.id}")
        self.assertContains(coach_list, "eval athlete")
        self.assertContains(coach_list, "No pain")

        filled_list = self.client.get(f"/evaluations/?filled={questionnaire.id}")
        self.assertContains(filled_list, "eval athlete")
        self.assertContains(filled_list, "No pain")

        coach_detail = self.client.get(f"/evaluations/?filled={questionnaire.id}&response={response.id}")
        self.assertContains(coach_detail, "eval athlete")
        self.assertContains(coach_detail, "Good")
        self.assertContains(coach_detail, "No pain")
        self.assertContains(coach_detail, "Development")
        self.assertContains(coach_detail, "Improved")

        delete_response = self.client.post(
            "/evaluations/",
            {"delete_questionnaire": str(questionnaire.id)},
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(EvaluationQuestionnaire.objects.filter(id=questionnaire.id).exists())
        self.assertFalse(EvaluationResponse.objects.filter(id=response.id).exists())

    def test_evaluation_questionnaire_can_target_groups_and_individual_athletes(self):
        coach = get_user_model().objects.create_user(username="audience-coach", password="secret", is_staff=True)
        first_user = get_user_model().objects.create_user(username="audience-first", password="secret")
        second_user = get_user_model().objects.create_user(username="audience-second", password="secret")
        first = Athlete.objects.create(owner=coach, name="Audience First", birth_year=2000, gender="X")
        second = Athlete.objects.create(owner=coach, name="Audience Second", birth_year=2001, gender="X")
        questionnaire = EvaluationQuestionnaire.objects.create(
            owner=coach,
            title="Selected audience",
            available_to_all=False,
        )
        questionnaire.available_to_athletes.add(first)
        EvaluationQuestion.objects.create(questionnaire=questionnaire, text="How are you?")

        self.client.force_login(first_user)
        self.assertContains(self.client.get("/evaluations/"), "Selected audience")
        self.assertEqual(self.client.get(f"/evaluations/{questionnaire.id}/").status_code, 200)

        self.client.force_login(second_user)
        self.assertNotContains(self.client.get("/evaluations/"), "Selected audience")
        self.assertEqual(self.client.get(f"/evaluations/{questionnaire.id}/").status_code, 404)

        self.client.force_login(coach)
        create_response = self.client.post(
            "/evaluations/",
            {
                "title": "One athlete only",
                "questions": "How was training?",
                "audience_mode": "selected",
                "available_athletes": [str(second.id)],
                "is_active": "on",
            },
        )
        self.assertEqual(create_response.status_code, 302)
        created = EvaluationQuestionnaire.objects.get(title="One athlete only")
        self.assertFalse(created.available_to_all)
        self.assertQuerySetEqual(created.available_to_athletes.all(), [second], transform=lambda item: item)

    def test_evaluation_title_and_audience_edit_preserves_submitted_answers(self):
        coach = get_user_model().objects.create_user(username="evaluation-edit-coach", password="secret", is_staff=True)
        first_user = get_user_model().objects.create_user(username="evaluation-edit-first", password="secret")
        second_user = get_user_model().objects.create_user(username="evaluation-edit-second", password="secret")
        first = Athlete.objects.create(owner=coach, name="Evaluation Edit First", birth_year=2000, gender="X")
        second = Athlete.objects.create(owner=coach, name="Evaluation Edit Second", birth_year=2001, gender="X")
        questionnaire = EvaluationQuestionnaire.objects.create(
            owner=coach,
            title="Original title",
            available_to_all=False,
        )
        questionnaire.available_to_athletes.add(first)
        question = EvaluationQuestion.objects.create(questionnaire=questionnaire, text="How did it go?")
        old_response = EvaluationResponse.objects.create(
            questionnaire=questionnaire,
            athlete=first,
            answers={str(question.id): "I felt good"},
        )

        self.client.force_login(coach)
        edit_page = self.client.get(f"/evaluations/?edit={questionnaire.id}")
        self.assertContains(edit_page, "Edit questionnaire")
        self.assertContains(edit_page, "Original title")
        self.assertContains(edit_page, "Evaluation Edit First")
        self.assertContains(edit_page, "Save changes")

        update = self.client.post(
            "/evaluations/",
            {
                "update_questionnaire": str(questionnaire.id),
                "title": "Updated title",
                "audience_mode": "selected",
                "available_athletes": [str(second.id)],
                "is_active": "on",
            },
        )
        self.assertEqual(update.status_code, 302)
        questionnaire.refresh_from_db()
        self.assertEqual(questionnaire.title, "Updated title")
        self.assertQuerySetEqual(questionnaire.available_to_athletes.all(), [second], transform=lambda item: item)
        self.assertTrue(EvaluationResponse.objects.filter(pk=old_response.pk).exists())
        self.assertEqual(EvaluationResponse.objects.get(pk=old_response.pk).answers[str(question.id)], "I felt good")

        self.client.force_login(first_user)
        self.assertNotContains(self.client.get("/evaluations/"), "Updated title")
        self.assertEqual(self.client.get(f"/evaluations/{questionnaire.id}/").status_code, 404)
        self.client.force_login(second_user)
        self.assertContains(self.client.get("/evaluations/"), "Updated title")
        self.client.force_login(coach)
        self.assertContains(self.client.get(f"/evaluations/?filled={questionnaire.id}"), "Evaluation Edit First")

    def test_evaluation_copy_sources_require_edit_access_and_copy_structure_only(self):
        coach = get_user_model().objects.create_user(username="copy-target", password="secret", is_staff=True)
        editable = get_user_model().objects.create_user(username="copy-editable", password="secret", is_staff=True)
        view_only = get_user_model().objects.create_user(username="copy-view-only", password="secret", is_staff=True)
        CoachAccess.objects.create(owner=editable, grantee=coach, can_edit=True)
        CoachAccess.objects.create(owner=view_only, grantee=coach, can_edit=False)
        source = EvaluationQuestionnaire.objects.create(owner=editable, title="English SEAS")
        text_question = EvaluationQuestion.objects.create(questionnaire=source, text="How do you feel?", order=1)
        EvaluationQuestion.objects.create(
            questionnaire=source,
            text="Progress",
            order=2,
            question_type=EvaluationQuestion.TYPE_MATRIX,
            matrix_columns=["2025", "2026"],
            matrix_rows=["Strength"],
        )
        source_athlete = Athlete.objects.create(owner=editable, name="Copy source athlete", birth_year=2000, gender="X")
        EvaluationResponse.objects.create(questionnaire=source, athlete=source_athlete, answers={str(text_question.id): "Private answer"})
        hidden = EvaluationQuestionnaire.objects.create(owner=view_only, title="No edit access")

        self.client.force_login(coach)
        copy_page = self.client.get(f"/evaluations/?new=1&copy={source.id}")
        self.assertContains(copy_page, "English SEAS")
        self.assertNotContains(copy_page, "No edit access")
        self.assertContains(copy_page, "Available to")

        response = self.client.post(
            "/evaluations/",
            {
                "title": "English SEAS copy",
                "description": "Translated version",
                "questions": "How do you feel?",
                "matrix_title": "Progress",
                "matrix_columns": "2025\n2026",
                "matrix_rows": "Strength",
                "audience_mode": "all",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        copied = EvaluationQuestionnaire.objects.get(owner=coach, title="English SEAS copy")
        self.assertEqual(copied.questions.count(), 2)
        self.assertEqual(copied.questions.get(question_type=EvaluationQuestion.TYPE_MATRIX).matrix_columns, ["2025", "2026"])
        self.assertFalse(copied.responses.exists())
        self.assertTrue(EvaluationQuestionnaire.objects.filter(pk=source.pk, owner=editable).exists())
        self.assertTrue(EvaluationQuestionnaire.objects.filter(pk=hidden.pk, owner=view_only).exists())

    def test_pr_database_lists_records_with_freshness_colors(self):
        user = get_user_model().objects.create_user(username="pr-db-coach", password="secret", is_staff=True)
        fresh = MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Fresh Athlete",
            records=_parse_match_athlete_records("40 meter\t7,05\t20/06/2026"),
        )
        stale = MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Stale Athlete",
            records=_parse_match_athlete_records("600 meter\t2:25,13\t13/09/2025"),
        )
        MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Id Only Athlete",
            atletiek_nu_id="911547",
            records={},
        )
        MatchAthleteRecord.objects.filter(id=stale.id).update(updated_at=timezone.now() - timedelta(days=100))
        self.client.force_login(user)

        response = self.client.get("/coach-tools/pr-database/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "PR-database")
        self.assertContains(response, f'href="/coach-tools/pr-database/{fresh.id}/"')
        self.assertContains(response, "Fresh Athlete")
        self.assertContains(response, "match-pr-fresh")
        self.assertContains(response, "Stale Athlete")
        self.assertContains(response, "match-pr-stale")
        self.assertNotContains(response, "0 PRs")
        self.assertContains(response, "Atletiek.nu fetch list")
        self.assertContains(response, "Id Only Athlete\t911547")

    def test_pr_database_detail_shows_current_prs(self):
        user = get_user_model().objects.create_user(username="pr-db-detail-coach", password="secret", is_staff=True)
        record = MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Elodie Costerus",
            records=_parse_match_athlete_records(
                "40 meter\t7,05\t20/06/2026\n"
                "Verspringen\n"
                "Ontbrekende windmeting\t2,97\n"
                "n/a\t04/10/2025"
            ),
        )
        self.client.force_login(user)

        response = self.client.get(f"/coach-tools/pr-database/{record.id}/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Elodie Costerus")
        self.assertContains(response, "Last PR update")
        self.assertContains(response, "40 meter")
        self.assertContains(response, "7.05")
        self.assertContains(response, "Verspringen")
        self.assertContains(response, "2.97")

    def test_pr_database_import_updates_only_known_athlete_pbs(self):
        user = get_user_model().objects.create_user(username="pr-db-import-coach", password="secret", is_staff=True)
        MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Logan Bosch",
            records=_parse_match_athlete_records(
                "40 meter\t8,20\t20/06/2026\n"
                "Vortex\t20,00\t20/06/2026"
            ),
        )
        self.client.force_login(user)

        response = self.client.post("/coach-tools/pr-database/add-pbs/", {
            "results_text": """
U8 Mannen - Meerkamp
# Naam 40m 600m Vortex Ver Punten totaal
11 Nederland<br><span class='subtext'>Europe</span> Logan Bosch 7,93 2:27,42 19,36 2,41 1155
12 Nederland<br><span class='subtext'>Europe</span> Unknown Runner 7,70 2:20,00 21,00 2,60 1300
""",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<strong>3</strong> PBs updated")
        self.assertContains(response, "Missing athletes")
        self.assertContains(response, "Unknown Runner")
        self.assertFalse(MatchAthleteRecord.objects.filter(owner=user, athlete_name="Unknown Runner").exists())
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Logan Bosch")
        self.assertEqual(record.records["40meter"]["value"], "7.93")
        self.assertEqual(record.records["600meter"]["value"], "2:27.42")
        self.assertEqual(record.records["vortexwerpen"]["value"], "20.00")
        self.assertEqual(record.records["verspringen"]["value"], "2.41")

    def test_pr_database_import_accepts_local_atletiek_fetch_output(self):
        user = get_user_model().objects.create_user(username="pr-db-batch-coach", password="secret", is_staff=True)
        self.client.force_login(user)

        response = self.client.post("/coach-tools/pr-database/add-pbs/", {
            "action": "import_fetched_prs",
            "results_text": """
MILA_ATLETIEK_PB_EXPORT_V1
ATHLETE	Fenna Coevoet	911547
60 meter
9,54	03/04/2026
Verspringen
3,93	24/01/2026
END
""",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<strong>2</strong> PBs updated")
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Fenna Coevoet")
        self.assertEqual(record.atletiek_nu_id, "911547")
        self.assertEqual(record.records["60meter"]["value"], "9.54")
        self.assertEqual(record.records["verspringen"]["display_date"], "01/2026")

    def test_pr_database_import_auto_detects_space_separated_fetch_output(self):
        user = get_user_model().objects.create_user(username="pr-db-space-batch-coach", password="secret", is_staff=True)
        self.client.force_login(user)

        response = self.client.post("/coach-tools/pr-database/add-pbs/", {
            "action": "process_results",
            "results_text": """
MILA_ATLETIEK_PB_EXPORT_V1
ATHLETE Aurora Somers 906160
80 meter
11,11	01/09/2026
END
""",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<strong>1</strong> PB updated")
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Aurora Somers")
        self.assertEqual(record.atletiek_nu_id, "906160")
        self.assertEqual(record.records["80meter"]["value"], "11.11")


class MatchOverviewTests(TestCase):
    def test_match_overview_page_processes_pasted_atletiek_data(self):
        user = get_user_model().objects.create_user(
            username="match-coach",
            password="secret",
            is_staff=True,
        )
        self.client.force_login(user)

        create_response = self.client.post("/coach-tools/match-overview/new/")
        self.assertEqual(create_response.status_code, 302)
        match = MatchOverview.objects.get(owner=user)

        schedule = """
| [19:00](x) | [Groep 1](x) | [Verspringen](x) | |
| [19:30](x) | | [80 meter horden](x) | |
| [21:50](x) | | [80 meter](x) | |
| [22:00](x) | | [100 meter](x) | |
"""
        participants = """
26 Nederland<br><span class='subtext'>Europe</span> Aurora Somers AV Atverni 80m
 80mH
80 meter
80 meter horden
U16 Vrouwen
199 Nederland<br><span class='subtext'>Europe</span> Lene Prins AV Atverni 1000m
 Speer
1000 meter
U16 Vrouwen
"""

        response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
            "name": "Test match",
            "schedule_text": schedule,
            "participants_text": participants,
            "action": "process",
        })

        self.assertEqual(response.status_code, 200)
        match.refresh_from_db()
        self.assertEqual(match.name, "Test match")
        self.assertEqual(len(match.rows), 2)
        self.assertEqual(match.rows[0]["event_name"], "80 meter horden")
        self.assertEqual(match.rows[0]["event_detail"], "")
        self.assertNotContains(response, "id=\"scheduleText\"")
        self.assertNotContains(response, "id=\"participantsText\"")
        rows = response.context["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["athlete"] for row in rows], ["Aurora Somers", "Aurora Somers"])
        self.assertEqual([row["event"] for row in rows], ["80 meter horden", "80 meter"])
        self.assertContains(response, "80 meter horden")
        self.assertContains(response, "80 meter")

    def test_match_overview_notes_are_saved(self):
        user = get_user_model().objects.create_user(
            username="match-notes-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="Notes match",
            schedule_text="19:30\t\t80 meter horden\t 4 series",
            participants_text="26\tAurora Somers\tAV Atverni\t80mH\n80 meter horden\nU16 Vrouwen",
            rows=[{
                "time": "19:30",
                "athlete": "Aurora Somers",
                "category": "U16 Vrouwen",
                "event": "80 meter horden",
                "note": "",
            }],
        )
        self.client.force_login(user)

        response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
            "action": "save_notes",
            "result_0": "13.42",
            "note_0": "PR candidate",
            "done_0": "1",
            "pb_0": "1",
        })

        self.assertEqual(response.status_code, 302)
        match.refresh_from_db()
        self.assertEqual(match.rows[0]["result"], "13.42")
        self.assertEqual(match.rows[0]["note"], "PR candidate")
        self.assertEqual(match.rows[0]["done"], True)
        self.assertEqual(match.rows[0]["pb"], True)

        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertContains(detail, "13.42")
        self.assertContains(detail, "PR candidate")
        self.assertContains(detail, "checked")
        self.assertContains(detail, "matchNotesForm")
        self.assertContains(detail, "Saving...")
        self.assertNotContains(detail, "Before race")
        self.assertNotContains(detail, "PR, SB, DNS, note")
        self.assertNotContains(detail, "Save notes")
        self.assertNotContains(detail, "<th>Category</th>")
        self.assertNotContains(detail, "<th>Pre-note</th>")
        self.assertContains(detail, "<th>PR</th>")
        self.assertContains(detail, "<th>Result</th>")
        self.assertContains(detail, "<th>Trainer notes</th>")
        self.assertContains(detail, "<th>Done?</th>")
        self.assertNotContains(detail, "id=\"scheduleText\"")

    def test_match_overview_can_be_deleted_from_list(self):
        user = get_user_model().objects.create_user(
            username="match-delete-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(owner=user, name="Delete me")
        keep_match = MatchOverview.objects.create(owner=user, name="Keep me")
        self.client.force_login(user)

        list_response = self.client.get("/coach-tools/match-overview/")
        self.assertContains(list_response, "Delete me")
        self.assertContains(list_response, "Del")

        response = self.client.post(f"/coach-tools/match-overview/{match.id}/delete/")

        self.assertEqual(response.status_code, 302)
        self.assertFalse(MatchOverview.objects.filter(id=match.id).exists())
        self.assertTrue(MatchOverview.objects.filter(id=keep_match.id).exists())

    def test_match_parser_keeps_multiple_events_as_separate_rows(self):
        schedule = _parse_match_schedule("""
| [19:30](x) | | [80 meter horden](x) | |
| [21:50](x) | | [80 meter](x) | |
""")
        rows = _parse_match_participants("""
26 Nederland<br><span class='subtext'>Europe</span> Aurora Somers AV Atverni 80m
 80mH
80 meter
80 meter horden
U16 Vrouwen
""", schedule)

        self.assertEqual([row["time"] for row in rows], ["19:30", "21:50"])
        self.assertEqual([row["athlete"] for row in rows], ["Aurora Somers", "Aurora Somers"])

    def test_match_parser_accepts_tab_schedule_and_partial_bib_rows(self):
        schedule = _parse_match_schedule("""
18:45		110 meter horden	 3 series
19:05		100 meter horden	 4 series
19:00	Groep 1 aanvang 1,03m	Hoogspringen
Hoog 1	 13 atleten
21:30	Groep 3	Verspringen
Ver 1	 16 atleten
21:15		400 meter	 7 series
""")
        rows = _parse_match_participants("""
Aimee Bonouvrie	AV Atverni	 100mH
 Ver
100 meter horden
Verspringen groep 3
U18 Vrouwen
522	 Thomas Pronk	AV Atverni	 400m
 Hoog
400 meter
Hoogspringen groep 2 aanvang 1,23m
U18 Mannen
""", schedule)

        self.assertEqual([row["athlete"] for row in rows], ["Aimee Bonouvrie", "Thomas Pronk", "Aimee Bonouvrie"])
        self.assertEqual([row["event"] for row in rows], ["100 meter horden", "400 meter", "Verspringen Groep 3"])

    def test_match_parser_ignores_short_only_abbreviations(self):
        schedule = _parse_match_schedule("""
19:30		80 meter horden	 4 series
21:50		80 meter	 3 series
""")
        rows = _parse_match_participants("""
26	Nederland<br><span class='subtext'>Europe</span> Aurora Somers	AV Atverni	 80m
 80mH
U16 Vrouwen
""", schedule)

        self.assertEqual(rows, [])

    def test_match_parser_does_not_cross_match_groups_between_events(self):
        schedule = _parse_match_schedule("""
19:00	Groep 1	Kogelstoten	 16 atleten
20:15	Groep 2	Kogelstoten	 17 atleten
21:30	Groep 3	Kogelstoten	 17 atleten
19:00	Groep 1 aanvang 1,03m	Hoogspringen
21:30	Groep 3	Verspringen
""")
        rows = _parse_match_participants("""
99	Nederland<br><span class='subtext'>Europe</span> Fenna Coevoet	AV Atverni	 Kogel
 Hoog
 Ver
Kogelstoten groep 2
Hoogspringen groep 1 aanvang 1,03m
Verspringen groep 3
U14 Vrouwen
""", schedule)

        kogel_rows = [row for row in rows if row["event"].startswith("Kogelstoten")]
        self.assertEqual(len(kogel_rows), 1)
        self.assertEqual(kogel_rows[0]["time"], "20:15")
        self.assertEqual(kogel_rows[0]["event"], "Kogelstoten Groep 2")
        self.assertEqual(kogel_rows[0]["event_name"], "Kogelstoten")
        self.assertEqual(kogel_rows[0]["event_detail"], "Groep 2")

    def test_match_parser_supports_multievent_group_schedule_rows(self):
        schedule = _parse_match_schedule("""
10:05	U10 - V Groep 2	Verspringen
Ver 2	 18 atleten
10:40	U10-V - Groep 1	Verspringen
Ver 2	 18 atleten
11:40	U10-V - Groep 1
U10 - V Groep 2	40 meter	 5 series
12:25	U10-V - Groep 1	Kogelstoten	 18 atleten
13:00	U10 - V Groep 2	Kogelstoten	 18 atleten
14:40	U10-V - Groep 1
U10 - V Groep 2	1000 meter	 2 series
""")
        rows = _parse_match_participants("""
Elodie Costerus	AV Atverni	Meerkamp
U10-V - Groep 1
U10 - V Groep 2
U10 Vrouwen
""", schedule)

        self.assertEqual(
            [(row["time"], row["event_name"], row["event_detail"]) for row in rows],
            [
                ("10:05", "Verspringen", "U10 - V Groep 2"),
                ("11:40", "40 meter", "U10 - V Groep 2"),
                ("13:00", "Kogelstoten", "U10 - V Groep 2"),
                ("14:40", "1000 meter", "U10 - V Groep 2"),
            ],
        )

    def test_match_parser_matches_multievent_combined_race_rows_for_top_group(self):
        schedule = _parse_match_schedule("""
10:40	U8-M - Groep 1
U8-M Groep 2	40 meter	 5 series
11:15	U8-M - Groep 1	Vortexwerpen
Vortex 1	 17 atleten
13:40	U8-M - Groep 1
U8-M Groep 2	600 meter	 2 series
""")
        rows = _parse_match_participants("""
569	Nederland<br><span class='subtext'>Europe</span> Logan Bosch	AV Atverni	Meerkamp
U8-M - Groep 1
U8 Mannen
""", schedule)

        self.assertEqual(
            [(row["time"], row["event_name"], row["event_detail"]) for row in rows],
            [
                ("10:40", "40 meter", "U8-M - Groep 1"),
                ("11:15", "Vortexwerpen", "U8-M - Groep 1"),
                ("13:40", "600 meter", "U8-M - Groep 1"),
            ],
        )

    def test_match_athlete_records_parse_atletiek_pr_block(self):
        records = _parse_match_athlete_records("""
40 meter	7,05
+1,3 m/s	20/06/2026
Nederland<br><span class="subtext">Europe</span> Nieuwegein
600 meter	2:25,13	13/09/2025
Nederland<br><span class="subtext">Europe</span> Zeist
Vortex	16,36	30/05/2026
Nederland<br><span class="subtext">Europe</span> Utrecht
Verspringen
Ontbrekende windmeting	2,97
n/a	04/10/2025
Nederland<br><span class="subtext">Europe</span> Nieuwegein
""")

        self.assertEqual(records["verspringen"]["label"], "2,97 (04/10/2025)")
        self.assertEqual(records["40meter"]["label"], "7,05 (20/06/2026)")
        self.assertEqual(records["vortexwerpen"]["label"], "16,36 (30/05/2026)")

    def test_match_athlete_records_parse_profile_events_without_bleeding_dates(self):
        records = _parse_match_athlete_records("""
200 meter 22,64 03/02/2024
Metz
300 meter 40,14 07/05/2016
Lisse
400 meter 49,17 02/03/2024
Glasgow
400 meter horden
76.2cm 50,95 14/07/2024
La Chaux-De-Fonds
""")

        self.assertEqual(records["200meter"]["label"], "22,64 (03/02/2024)")
        self.assertEqual(records["300meter"]["label"], "40,14 (07/05/2016)")
        self.assertEqual(records["400meter"]["label"], "49,17 (02/03/2024)")
        self.assertEqual(records["400meterhorden"]["label"], "50,95 (14/07/2024)")

    def test_match_athlete_records_keep_shot_put_weights_separate(self):
        records = _parse_match_athlete_records("""
Kogelstoten
2kg	3,87	20/06/2026
Nieuwegein
Kogelstoten
3kg	3,21	01/09/2026
Zeist
Kogelslingeren
4kg	18,00	02/09/2026
Utrecht
""")

        self.assertEqual(records["kogelstoten2kg"]["event"], "Kogelstoten 2kg")
        self.assertEqual(records["kogelstoten2kg"]["label"], "3,87 (20/06/2026)")
        self.assertEqual(records["kogelstoten3kg"]["event"], "Kogelstoten 3kg")
        self.assertEqual(records["kogelstoten3kg"]["label"], "3,21 (01/09/2026)")
        self.assertEqual(records["kogelslingeren4kg"]["event"], "Kogelslingeren 4kg")

    def test_match_athlete_records_parse_markdown_weighted_field_rows(self):
        records = _parse_match_athlete_records("""
| Kogelstoten<br>3kg | **8,14** | **06/06/2026**<br>** Hilversum ** |
| :----------------- | :------- | :------------------------------------------ |
| Discuswerpen | **17,22** | **06/06/2026**<br>** Hilversum ** |
""")

        self.assertEqual(records["kogelstoten3kg"]["event"], "Kogelstoten 3kg")
        self.assertEqual(records["kogelstoten3kg"]["value"], "8.14")
        self.assertEqual(records["kogelstoten3kg"]["display_date"], "06/2026")
        self.assertEqual(records["discuswerpen"]["event"], "Discuswerpen")
        self.assertEqual(records["discuswerpen"]["value"], "17.22")

    def test_match_athlete_prs_can_be_imported_from_match_row(self):
        user = get_user_model().objects.create_user(
            username="match-pr-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="PR match",
            rows=[{
                "time": "10:05",
                "athlete": "Elodie Costerus",
                "category": "U10 Vrouwen",
                "event": "Verspringen U10 - V Groep 2",
                "event_name": "Verspringen",
                "event_detail": "U10 - V Groep 2",
                "pre_note": "",
                "note": "",
                "pb": False,
            }],
        )
        self.client.force_login(user)

        response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
            "action": "save_prs",
            "athlete_name": "Elodie Costerus",
            "records_text": """
Verspringen
Ontbrekende windmeting	2,97
n/a	04/10/2025
Nederland<br><span class="subtext">Europe</span> Nieuwegein
""",
        })

        self.assertEqual(response.status_code, 302)
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Elodie Costerus")
        self.assertEqual(record.records["verspringen"]["label"], "2,97 (04/10/2025)")
        self.assertEqual(record.records["verspringen"]["display_date"], "10/2025")
        match.refresh_from_db()

        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertContains(detail, "2,97")
        self.assertContains(detail, "10/2025")
        self.assertNotContains(detail, "PR 2,97")
        self.assertContains(detail, "matchAthletePrModal")
        self.assertContains(detail, "matchFetchPrButton")
        self.assertContains(detail, "Opening Atletiek.nu fetch. This can take a moment.")
        self.assertNotContains(detail, "button.disabled = true")

    def test_match_athlete_prs_can_be_fetched_from_atletiek_id(self):
        user = get_user_model().objects.create_user(
            username="match-pr-fetch-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="PR fetch match",
            rows=[{
                "time": "10:05",
                "athlete": "Elodie Costerus",
                "category": "U10 Vrouwen",
                "event": "Verspringen U10 - V Groep 2",
                "event_name": "Verspringen",
                "event_detail": "U10 - V Groep 2",
                "pre_note": "",
                "note": "",
                "pb": False,
            }],
        )
        self.client.force_login(user)

        with patch("core.views.coach._fetch_atletiek_nu_records", return_value=({
            "verspringen": {
                "event": "Verspringen",
                "value": "3.28",
                "label": "3,28 (12/09/2026)",
                "date": "12/09/2026",
                "display_date": "09/2026",
                "context": "",
            },
        }, "https://www.atletiek.nu/atleet/profiel/2912083/#records", "")):
            response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
                "action": "fetch_prs",
                "athlete_name": "Elodie Costerus",
                "atletiek_nu_id": "2912083",
            })

        self.assertEqual(response.status_code, 302)
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Elodie Costerus")
        self.assertEqual(record.atletiek_nu_id, "2912083")
        self.assertEqual(record.records["verspringen"]["value"], "3.28")

        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertContains(detail, "Fetched 1 PRs from Atletiek.nu for Elodie Costerus.")
        self.assertContains(detail, "3,28")
        self.assertContains(detail, "2912083")

    def test_match_athlete_pr_fetch_failure_shows_message(self):
        user = get_user_model().objects.create_user(
            username="match-pr-fetch-error-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="PR fetch error match",
            rows=[{
                "time": "10:05",
                "athlete": "Elodie Costerus",
                "category": "U10 Vrouwen",
                "event": "Verspringen U10 - V Groep 2",
                "event_name": "Verspringen",
                "event_detail": "U10 - V Groep 2",
                "pre_note": "",
                "note": "",
                "pb": False,
            }],
        )
        self.client.force_login(user)

        with patch("core.views.coach._fetch_atletiek_nu_records", return_value=({}, "https://www.atletiek.nu/atleet/profiel/2912083/#records", "Atletiek.nu fetch failed: Playwright is not installed.")):
            response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
                "action": "fetch_prs",
                "athlete_name": "Elodie Costerus",
                "atletiek_nu_id": "2912083",
            })

        self.assertEqual(response.status_code, 302)
        record = MatchAthleteRecord.objects.get(owner=user, athlete_name="Elodie Costerus")
        self.assertEqual(record.atletiek_nu_id, "2912083")
        self.assertEqual(record.records, {})
        match.refresh_from_db()
        self.assertEqual(len(match.rows), 1)
        self.assertEqual(match.rows[0]["athlete"], "Elodie Costerus")
        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertContains(detail, "Saved Atletiek.nu ID 2912083 for Elodie Costerus.")
        self.assertContains(detail, "Atletiek.nu fetch failed: Playwright is not installed.")
        self.assertContains(detail, "2912083")

    def test_match_athlete_pr_display_survives_notes_autosave(self):
        user = get_user_model().objects.create_user(
            username="match-pr-autosave-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="PR autosave match",
            rows=[
                {
                    "time": "10:05",
                    "athlete": "Logan Bosch",
                    "category": "U8 Mannen",
                    "event": "Verspringen U8-M - Groep 1",
                    "event_name": "Verspringen",
                    "event_detail": "U8-M - Groep 1",
                    "pre_note": "",
                    "note": "",
                    "pb": False,
                },
                {
                    "time": "11:15",
                    "athlete": "Logan Bosch",
                    "category": "U8 Mannen",
                    "event": "Vortexwerpen U8-M - Groep 1",
                    "event_name": "Vortexwerpen",
                    "event_detail": "U8-M - Groep 1",
                    "pre_note": "",
                    "note": "",
                    "pb": False,
                },
            ],
        )
        self.client.force_login(user)
        MatchAthleteRecord.objects.create(
            owner=user,
            athlete_name="Logan Bosch",
            records=_parse_match_athlete_records("""
Verspringen	2,97	04/10/2025
Vortex	16,36	30/05/2026
"""),
        )

        response = self.client.post(f"/coach-tools/match-overview/{match.id}/", {
            "action": "save_notes",
            "result_0": "2,91",
            "note_0": "",
            "done_0": "1",
            "result_1": "17,02",
            "note_1": "",
        })

        self.assertEqual(response.status_code, 302)
        match.refresh_from_db()
        self.assertEqual(match.rows[0]["result"], "2,91")
        self.assertEqual(match.rows[0]["done"], True)
        self.assertEqual(match.rows[1]["result"], "17,02")
        self.assertEqual(match.rows[1]["done"], False)
        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")
        self.assertContains(detail, "2,97")
        self.assertContains(detail, "10/2025")
        self.assertContains(detail, "16,36")
        self.assertContains(detail, "05/2026")
        self.assertContains(detail, "match-done-row")

    def test_match_athlete_names_show_pr_record_age_status(self):
        user = get_user_model().objects.create_user(
            username="match-pr-status-coach",
            password="secret",
            is_staff=True,
        )
        match = MatchOverview.objects.create(
            owner=user,
            name="PR status match",
            rows=[
                {
                    "time": "10:00",
                    "athlete": "Fresh Athlete",
                    "event": "40 meter",
                    "event_name": "40 meter",
                    "event_detail": "",
                    "note": "",
                    "pb": False,
                },
                {
                    "time": "10:05",
                    "athlete": "Recent Athlete",
                    "event": "40 meter",
                    "event_name": "40 meter",
                    "event_detail": "",
                    "note": "",
                    "pb": False,
                },
                {
                    "time": "10:10",
                    "athlete": "Aging Athlete",
                    "event": "40 meter",
                    "event_name": "40 meter",
                    "event_detail": "",
                    "note": "",
                    "pb": False,
                },
                {
                    "time": "10:15",
                    "athlete": "Stale Athlete",
                    "event": "40 meter",
                    "event_name": "40 meter",
                    "event_detail": "",
                    "note": "",
                    "pb": False,
                },
                {
                    "time": "10:20",
                    "athlete": "Never Athlete",
                    "event": "40 meter",
                    "event_name": "40 meter",
                    "event_detail": "",
                    "note": "",
                    "pb": False,
                },
            ],
        )
        for name in ("Fresh Athlete", "Recent Athlete", "Aging Athlete", "Stale Athlete"):
            MatchAthleteRecord.objects.create(
                owner=user,
                athlete_name=name,
                records=_parse_match_athlete_records("40 meter\t7,05\t20/06/2026"),
            )
        MatchAthleteRecord.objects.filter(owner=user, athlete_name="Recent Athlete").update(updated_at=timezone.now() - timedelta(days=20))
        MatchAthleteRecord.objects.filter(owner=user, athlete_name="Aging Athlete").update(updated_at=timezone.now() - timedelta(days=55))
        MatchAthleteRecord.objects.filter(owner=user, athlete_name="Stale Athlete").update(updated_at=timezone.now() - timedelta(days=100))
        self.client.force_login(user)

        detail = self.client.get(f"/coach-tools/match-overview/{match.id}/")

        self.assertContains(detail, 'match-athlete-btn match-pr-fresh')
        self.assertContains(detail, 'match-athlete-btn match-pr-recent')
        self.assertContains(detail, 'match-athlete-btn match-pr-aging')
        self.assertContains(detail, 'match-athlete-btn match-pr-stale" data-bs-toggle="modal" data-bs-target="#matchAthletePrModal" data-athlete="Stale Athlete"')
        self.assertContains(detail, 'match-athlete-btn match-pr-stale" data-bs-toggle="modal" data-bs-target="#matchAthletePrModal" data-athlete="Never Athlete"')


class PlanningOverviewTests(TestCase):
    def test_individual_plans_supports_extended_week_choices(self):
        coach = get_user_model().objects.create_user(
            username="extended-weeks-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Extended Weeks Athlete",
            birth_year=2000,
            gender="X",
        )
        self.client.force_login(coach)

        for weeks in (12, 26, 100):
            response = self.client.get(
                f"/flex-planner/?start=2026-12-28&weeks={weeks}&athletes={athlete.id}"
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["weeks"], weeks)
            self.assertEqual(len(response.context["week_rows"]), weeks)
            self.assertContains(response, f'<option value="{weeks}" selected>', html=False)
            self.assertIn(f"weeks={weeks}", response.context["prev_url"])
            self.assertIn(f"weeks={weeks}", response.context["next_url"])

        invalid = self.client.get(
            f"/flex-planner/?start=2026-12-28&weeks=99&athletes={athlete.id}"
        )
        self.assertEqual(invalid.context["weeks"], 2)

    def test_fit_issues_marker_is_visible_in_dco_and_flex(self):
        coach = get_user_model().objects.create_user(
            username="pain-marker-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Pain Marker Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Pain marker plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        day = date.today()
        slot = TrainingSlot.objects.create(
            plan=plan, date=day, slot_index=1
        )
        slot.segments.create(type="CORE", text="5km z1", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=day,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=5,
            pain=AthleteDayCheck.PAIN_SOME,
            updated_by=coach,
        )
        self.client.force_login(coach)

        dco = self.client.get(
            f"/coach/daily-overview/?date={day.isoformat()}&selection=all&slots=am&ok=1"
        )
        self.assertEqual(dco.status_code, 200)
        self.assertEqual(dco.context["rows"][0]["check1_pain"]["symbol"], "🟠")
        self.assertContains(dco, "Some issues, pls explain!")

        week_start = day - timedelta(days=day.weekday())
        flex = self.client.get(
            f"/flex-planner/?start={week_start.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        self.assertEqual(flex.status_code, 200)
        flex_cell = next(
            cell
            for cell in flex.context["week_rows"][0]["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["check"]["pain_icon"], "🟠")
        self.assertEqual(flex_cell["check"]["pain_label"], "Some issues, pls explain!")
        self.assertContains(flex, "🟠")

    def test_daily_overview_other_counts_evaluated_training_slots_with_quality_color(self):
        coach = get_user_model().objects.create_user(
            username="evaluation-quality-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Evaluation Quality Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Evaluation quality plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        today = date.today()
        for offset in (1, 2, 3):
            slot = TrainingSlot.objects.create(
                plan=plan,
                date=today - timedelta(days=offset),
                slot_index=1,
            )
            slot.segments.create(type="CORE", text="Easy run", order=0)
        # Neither an open nor a previously evaluated Off session changes the score.
        for offset in (1, 2):
            rest = plan.slots.create(date=today - timedelta(days=offset), slot_index=2)
            rest.segments.create(type="CORE", text=" Off ")
        AthleteDayCheck.objects.create(athlete=athlete, date=rest.date, slot_index=2,
                                       checked=True, rpe=1, updated_by=coach)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=today - timedelta(days=1),
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=6,
            comment="Good",
            updated_by=coach,
        )

        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})

        self.assertEqual(response.status_code, 200)
        row = response.context["athlete_rows"][0]
        self.assertEqual(row["evaluated_count"], 1)
        self.assertEqual(row["evaluated_color"], "orange")
        self.assertEqual(row["evaluation_total"], 3)
        self.assertEqual(row["evaluation_percentage"], 33)
        self.assertEqual(row["evaluation_tooltip"], f"Open: 2 · Evaluated: 1 · Last: {(today - timedelta(days=1)):%d-%m-%Y}")
        self.assertContains(response, "evaluation-percentage-red")
        self.assertContains(response, "Evaluated")
        self.assertContains(response, f'title="Open: 2 · Evaluated: 1 · Last: {(today - timedelta(days=1)):%d-%m-%Y}"', html=False)
        self.assertNotContains(response, "Open evaluations")

        Athlete.objects.create(owner=coach, name="Quality without sessions", birth_year=2000, gender="X")
        zero = Athlete.objects.create(owner=coach, name="Quality zero evaluations", birth_year=2000, gender="X")
        PlanMembership.objects.create(plan=plan, athlete=zero)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        percentages = [item["evaluation_percentage"] for item in response.context["athlete_rows"]]
        self.assertIn(None, percentages)
        self.assertIn(0, percentages)
        self.assertEqual(response.context["information_quality_all"]["evaluation_percentage"], 16)
        self.assertContains(response, '<th scope="row">ALL</th>', html=True)

    def test_information_quality_last_dates_include_history_but_skip_blank_and_future(self):
        coach = get_user_model().objects.create_user(username="last-quality-coach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Last Quality", birth_year=2000, gender="X")
        today = date.today()
        last = today - timedelta(days=20)
        AthleteDailyVital.objects.create(athlete=athlete, date=last, hrv=0)
        AthleteDailyVital.objects.create(athlete=athlete, date=today)
        AthleteDailyVital.objects.create(athlete=athlete, date=today + timedelta(days=1), hrv=80)
        AthleteDayCheck.objects.create(athlete=athlete, date=last, rpe=0, updated_by=coach)
        AthleteDayCheck.objects.create(athlete=athlete, date=today, comment="   ", updated_by=coach)
        AthleteDayCheck.objects.create(athlete=athlete, date=today + timedelta(days=1), checked=True, updated_by=coach)
        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        row = response.context["athlete_rows"][0]
        self.assertEqual(row["vitals_tooltip"], f"Filled: 0 / 40 · Last: {last:%d-%m-%Y}")
        self.assertEqual(row["evaluation_tooltip"], f"Open: 0 · Evaluated: 0 · Last: {last:%d-%m-%Y}")
        AthleteDailyVital.objects.filter(athlete=athlete).delete()
        AthleteDayCheck.objects.filter(athlete=athlete).delete()
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        row = response.context["athlete_rows"][0]
        self.assertTrue(row["vitals_tooltip"].endswith("Last: —"))
        self.assertTrue(row["evaluation_tooltip"].endswith("Last: —"))

    def test_daily_overview_other_shows_ten_day_vitals_completion_percentage(self):
        coach = get_user_model().objects.create_user(
            username="vitals-quality-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Vitals Quality Athlete",
            birth_year=2000,
            gender="X",
        )
        today = date.today()
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=9), sleep_hours=8
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=5), sleep_quality=7.5
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=1), morning_hr=48, hrv=72
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=10), sleep_hours=7
        )

        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})

        self.assertEqual(response.status_code, 200)
        row = response.context["athlete_rows"][0]
        self.assertIsNone(row["evaluation_percentage"])
        self.assertIsNone(row["vitals_percentage"])
        self.assertIsNone(response.context["information_quality_all"]["vitals_percentage"])
        hidden = self.client.get("/coach/daily-overview-other/", {"view":"information_quality"})
        self.assertEqual(hidden.context["athlete_rows"], [])
        self.assertContains(hidden, 'role="switch"')
        plan = TrainingPlan.objects.create(owner=coach,name="Quality test")
        PlanMembership.objects.create(plan=plan,athlete=athlete)
        slot = TrainingSlot.objects.create(plan=plan,date=today-timedelta(days=1),slot_index=1)
        slot.segments.create(type="CORE",text="Easy run",order=0)
        response = self.client.get("/coach/daily-overview-other/", {"view":"information_quality"})
        self.assertEqual(len(response.context["athlete_rows"]),1)
        row = response.context["athlete_rows"][0]
        self.assertEqual(row["evaluation_percentage"],0)  # Zero is visible, not NA.
        self.assertEqual(row["vitals_filled"], 4)
        self.assertEqual(row["vitals_total"], 40)
        self.assertEqual(row["vitals_percentage"], 10)
        self.assertEqual(row["vitals_tooltip"], f"Filled: 4 / 40 · Last: {(today - timedelta(days=1)):%d-%m-%Y}")
        self.assertContains(response, "Vitals")
        self.assertContains(response, f'title="Filled: 4 / 40 · Last: {(today - timedelta(days=1)):%d-%m-%Y}"', html=False)
        self.assertContains(response, "10%")

        Athlete.objects.create(owner=coach, name="Quality zero vitals", birth_year=2000, gender="X")
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        self.assertEqual(response.context["information_quality_all"]["vitals_percentage"], 10)
        self.assertEqual(response.context["information_quality_all"]["evaluation_percentage"], 0)

    def test_daily_overview_other_counts_ten_days_and_unlocks_today_sessions_at_noon_and_21(self):
        coach = get_user_model().objects.create_user(
            username="evaluation-window-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Evaluation Window Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Evaluation window plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        today = date(2026, 10, 28)
        sessions = [
            (today - timedelta(days=10), 1),  # Outside the ten-day window.
            (today - timedelta(days=9), 1),   # First date inside the window.
            (today, 1),
            (today, 2),
        ]
        for day, slot_index in sessions:
            slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=slot_index)
            slot.segments.create(type="CORE", text="Easy run", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=today,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=5,
            updated_by=coach,
        )

        self.client.force_login(coach)
        cases = [
            (datetime(2026, 10, 28, 11, 59), 1, 0),
            (datetime(2026, 10, 28, 12, 0), 2, 1),
            (datetime(2026, 10, 28, 20, 59), 2, 1),
            (datetime(2026, 10, 28, 21, 0), 3, 1),
        ]
        for local_now, expected_total, expected_evaluated in cases:
            with self.subTest(local_now=local_now), patch(
                "core.views.coach.timezone.localtime",
                return_value=timezone.make_aware(local_now),
            ):
                response = self.client.get(
                    "/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"}
                )
                row = response.context["athlete_rows"][0]
                self.assertEqual(response.context["window_start"], today - timedelta(days=9))
                self.assertEqual(response.context["window_end"], today)
                self.assertEqual(row["evaluation_total"], expected_total)
                self.assertEqual(row["evaluated_count"], expected_evaluated)
                self.assertEqual(
                    row["evaluation_percentage"],
                    round(expected_evaluated * 100 / expected_total),
                )

    def test_daily_overview_other_shows_na_when_no_training_is_scheduled(self):
        coach = get_user_model().objects.create_user(
            username="evaluation-empty-coach", password="secret", is_staff=True
        )
        Athlete.objects.create(
            owner=coach,
            name="No Training Athlete",
            birth_year=2000,
            gender="X",
        )
        self.client.force_login(coach)
        response = self.client.get(
            "/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"}
        )

        row = response.context["athlete_rows"][0]
        self.assertEqual(row["evaluation_total"], 0)
        self.assertIsNone(row["evaluation_percentage"])
        self.assertContains(response, "NA")

    def test_daily_overview_other_does_not_mark_hidden_evaluations_as_open(self):
        owner = get_user_model().objects.create_user(
            username="quality-hidden-owner", password="secret", is_staff=True
        )
        grantee = get_user_model().objects.create_user(
            username="quality-hidden-grantee", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Quality Hidden Athlete",
            birth_year=2000,
            gender="X",
        )
        CoachAccess.objects.create(owner=owner, grantee=grantee, can_edit=True)
        CoachSettings.objects.create(user=owner, evaluation_sharing_enabled=True)
        CoachEvaluationSharing.objects.create(owner=owner, grantee=grantee, training=False)
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Quality hidden plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        yesterday = date.today() - timedelta(days=1)
        slot = TrainingSlot.objects.create(plan=plan, date=yesterday, slot_index=1)
        slot.segments.create(type="CORE", text="Easy run", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=yesterday,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=6,
            comment="Completed",
            updated_by=owner,
        )

        self.client.force_login(grantee)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})

        self.assertEqual(response.status_code, 200)
        row = response.context["athlete_rows"][0]
        self.assertIsNone(row["pending_count"])
        self.assertIsNone(row["evaluated_count"])
        self.assertIsNone(row["vitals_filled"])
        self.assertIsNone(row["vitals_total"])

    def test_daily_overview_other_uses_active_coach_flex_overrides_in_view_as_mode(self):
        owner = get_user_model().objects.create_user(
            username="quality-flex-owner", password="secret", is_staff=True
        )
        grantee = get_user_model().objects.create_user(
            username="quality-flex-grantee", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Quality Flex Athlete",
            birth_year=2000,
            gender="X",
        )
        CoachAccess.objects.create(owner=owner, grantee=grantee, can_edit=True)
        source_plan = TrainingPlan.objects.create(
            owner=owner,
            name="Quality flex source plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        yesterday = date.today() - timedelta(days=1)
        source_slot = TrainingSlot.objects.create(plan=source_plan, date=yesterday, slot_index=1)
        source_slot.segments.create(type="CORE", text="Easy run", order=0)
        owner_flex = TrainingPlan.objects.create(owner=owner, name="Flex Planner owner context")
        TrainingSlot.objects.create(
            plan=owner_flex,
            athlete=athlete,
            date=yesterday,
            slot_index=1,
        )

        self.client.force_login(grantee)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})

        self.assertEqual(response.status_code, 200)
        row = response.context["athlete_rows"][0]
        self.assertEqual(row["pending_count"], 0)
        self.assertEqual(row["evaluated_count"], 0)

    def test_daily_overview_other_counts_saved_rpe_or_comment_as_evaluated(self):
        coach = get_user_model().objects.create_user(
            username="evaluation-content-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Evaluation Content Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Evaluation content plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        yesterday = date.today() - timedelta(days=1)
        for slot_index in (1, 2):
            slot = TrainingSlot.objects.create(plan=plan, date=yesterday, slot_index=slot_index)
            slot.segments.create(type="CORE", text="Easy run", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=yesterday,
            slot_index=1,
            rpe=6,
            updated_by=coach,
        )
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=yesterday,
            slot_index=2,
            comment="Completed",
            updated_by=coach,
        )

        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})

        self.assertEqual(response.status_code, 200)
        row = response.context["athlete_rows"][0]
        self.assertEqual(row["pending_count"], 0)
        self.assertEqual(row["evaluated_count"], 2)

    def test_vital_switch_keeps_vitals_open_instead_of_info_quality(self):
        coach = get_user_model().objects.create_user(
            username="vital-switch-coach", password="secret", is_staff=True
        )
        self.client.force_login(coach)
        for vital in ("sleep_hours", "sleep_quality", "morning_hr", "hrv"):
            with self.subTest(vital=vital):
                response = self.client.get("/coach/daily-overview-other/", {"vital": vital})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, '<section class="overview-block">')
                self.assertContains(response, "Six-month baseline from")
                self.assertNotContains(response, "Open evaluations from")

    def test_staff_team_overview_landing_uses_view_tiles_without_athlete_list(self):
        coach = get_user_model().objects.create_user(
            username="staff-overview-landing", password="secret", is_staff=True
        )
        Athlete.objects.create(owner=coach, name="Visible Athlete", birth_year=2000, gender="X")
        other_coach = get_user_model().objects.create_user(
            username="staff-overview-other", password="secret", is_staff=True
        )
        Athlete.objects.create(owner=other_coach, name="Private Athlete", birth_year=2000, gender="X")
        self.client.force_login(coach)

        response = self.client.get("/coach/daily-overview-other/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Staff Team Overview")
        self.assertNotContains(response, "Visible Athlete")
        self.assertNotContains(response, "Private Athlete")
        self.assertNotContains(response, ">Athletes<", html=False)
        self.assertContains(response, 'class="staff-overview-tiles"', html=False)
        self.assertContains(response, 'class="staff-overview-tile"', count=4, html=False)
        self.assertContains(response, 'class="staff-overview-section"', html=False)
        self.assertContains(response, 'class="staff-overview-tile-icon"', count=4, html=False)
        self.assertContains(response, "?view=vitals")
        self.assertContains(response, "?view=information_quality")
        self.assertContains(response, "?view=injury_issues")
        self.assertContains(response, "Quick Coach Report")
        self.assertContains(response, "?view=quick_coach_report")
        self.assertNotContains(response, f'href="{reverse("daily_overview")}"', html=False)
        self.assertContains(response, 'class="staff-overview-log-wrap"', html=False)
        self.assertContains(response, 'class="staff-overview-log-tile"', html=False)
        self.assertContains(response, "?view=log")

    def test_quick_coach_report_shows_recent_relative_vitals_warning_and_respects_hours(self):
        from core.models import AthleteActivityEvent

        coach = get_user_model().objects.create_user(
            username="quick-report-coach", password="secret", is_staff=True,
        )
        juan = Athlete.objects.create(owner=coach, name="Juan Zijderland", birth_year=2000, gender="X")
        old_warning = Athlete.objects.create(owner=coach, name="Old Warning", birth_year=2000, gender="X")
        mild = Athlete.objects.create(owner=coach, name="Mild Warning", birth_year=2000, gender="X")
        today = timezone.localdate()

        def create_warning(athlete):
            AthleteDailyVital.objects.create(
                athlete=athlete, date=today - timedelta(days=6),
                sleep_hours=8, sleep_quality=8, morning_hr=45, hrv=80,
            )
            AthleteDailyVital.objects.create(
                athlete=athlete, date=today - timedelta(days=5),
                sleep_hours=7.5, sleep_quality=7.5, morning_hr=46, hrv=75,
            )
            AthleteDailyVital.objects.create(
                athlete=athlete, date=today,
                sleep_hours=4, sleep_quality=4, morning_hr=60, hrv=30,
            )

        create_warning(juan)
        create_warning(old_warning)
        AthleteActivityEvent.objects.filter(athlete=old_warning).update(
            occurred_at=timezone.now() - timedelta(hours=25),
        )
        AthleteDailyVital.objects.create(
            athlete=mild, date=today - timedelta(days=6), sleep_hours=8,
        )
        AthleteDailyVital.objects.create(
            athlete=mild, date=today - timedelta(days=5), sleep_hours=7.5,
        )
        AthleteDailyVital.objects.create(
            athlete=mild, date=today, sleep_hours=4,
        )
        self.client.force_login(coach)

        response = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["report_hours"], 24)
        self.assertContains(response, "Juan Zijderland")
        self.assertEqual(response.context["report_rows"][0]["vitals"][0]["score"], -12)
        self.assertNotContains(response, "Old Warning")
        self.assertNotContains(response, "Mild Warning")
        self.assertContains(response, 'id="quick-report-hours"')

        expanded = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report",
        })
        self.assertEqual(expanded.context["report_hours"], 48)
        self.assertContains(expanded, "Juan Zijderland")
        self.assertContains(expanded, "Old Warning")

    def test_quick_coach_report_defaults_invalid_hours_and_hides_private_vitals(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-visible", password="secret", is_staff=True,
        )
        other = get_user_model().objects.create_user(
            username="quick-report-private", password="secret", is_staff=True,
        )
        Athlete.objects.create(owner=other, name="Private Warning", birth_year=2000, gender="X")
        self.client.force_login(coach)

        invalid = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "invalid",
        })
        oversized = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "999",
        })

        self.assertEqual(invalid.context["report_hours"], 48)
        self.assertEqual(oversized.context["report_hours"], 48)
        self.assertNotContains(invalid, "Private Warning")

    def test_quick_coach_report_uses_yesterdays_warning_in_48_hour_view(self):
        from core.models import AthleteActivityEvent

        coach = get_user_model().objects.create_user(
            username="quick-report-history", password="secret", is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Recovered Athlete", birth_year=2000, gender="X",
        )
        today = timezone.localdate()
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=7),
            sleep_hours=8, sleep_quality=8, morning_hr=45, hrv=80,
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=6),
            sleep_hours=7.5, sleep_quality=7.5, morning_hr=46, hrv=75,
        )
        yesterday_vital = AthleteDailyVital.objects.create(
            athlete=athlete, date=today - timedelta(days=1),
            sleep_hours=4, sleep_quality=4, morning_hr=60, hrv=30,
        )
        AthleteActivityEvent.objects.filter(
            athlete=athlete, metadata__date=yesterday_vital.date.isoformat(),
        ).update(occurred_at=timezone.now() - timedelta(hours=25))
        AthleteDailyVital.objects.create(
            athlete=athlete, date=today,
            sleep_hours=7.7, sleep_quality=7.7, morning_hr=46, hrv=76,
        )
        self.client.force_login(coach)

        current = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })
        historical = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "48",
        })

        self.assertNotContains(current, "Recovered Athlete")
        self.assertContains(historical, "Recovered Athlete")
        self.assertEqual(historical.context["report_rows"][0]["vitals"][0]["score"], -12)

    def test_quick_coach_report_lists_each_warning_day_instead_of_only_the_lowest(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-each-day", password="secret", is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Two Warning Days", birth_year=2000, gender="X",
        )
        today = timezone.localdate()
        for offset, values in (
            (7, (8, 8, 45, 80)),
            (6, (7.5, 7.5, 46, 75)),
            (1, (4, 4, 60, 30)),
            (0, (3.5, 3.5, 65, 25)),
        ):
            AthleteDailyVital.objects.create(
                athlete=athlete,
                date=today - timedelta(days=offset),
                sleep_hours=values[0],
                sleep_quality=values[1],
                morning_hr=values[2],
                hrv=values[3],
            )
        self.client.force_login(coach)

        response = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "48",
        })

        row, = response.context["report_rows"]
        self.assertEqual(row["athlete"], athlete)
        warnings = row["vitals"]
        self.assertEqual(len(warnings), 2)
        self.assertEqual([warning["date"] for warning in warnings], [today, today - timedelta(days=1)])
        for warning in warnings:
            self.assertContains(response, f'title="{warning["date"]:%d-%m-%Y}">{warning["score"]}</span>')
        self.assertContains(response, 'scope="row">Two Warning Days</th>', count=1)

    def test_quick_coach_report_excludes_recently_imported_vitals_outside_day_window(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-old-date", password="secret", is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Imported Old Warning", birth_year=2000, gender="X",
        )
        today = timezone.localdate()
        warning_date = today - timedelta(days=4)
        AthleteDailyVital.objects.create(
            athlete=athlete, date=warning_date - timedelta(days=2),
            sleep_hours=8, sleep_quality=8, morning_hr=45, hrv=80,
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=warning_date - timedelta(days=1),
            sleep_hours=7.5, sleep_quality=7.5, morning_hr=46, hrv=75,
        )
        AthleteDailyVital.objects.create(
            athlete=athlete, date=warning_date,
            sleep_hours=4, sleep_quality=4, morning_hr=60, hrv=30,
        )
        self.client.force_login(coach)

        one_day = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })
        five_days = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "120",
        })

        self.assertNotContains(one_day, "Imported Old Warning")
        self.assertContains(five_days, "Imported Old Warning")
        self.assertEqual(five_days.context["report_rows"][0]["vitals"][0]["score"], -8)

    def test_quick_coach_report_groups_long_evaluations(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-evaluations", password="secret", is_staff=True,
        )
        red = Athlete.objects.create(owner=coach, name="Red Athlete", birth_year=2000, gender="X")
        long_text = Athlete.objects.create(owner=coach, name="Long Text Athlete", birth_year=2000, gender="X")
        normal = Athlete.objects.create(owner=coach, name="Normal Athlete", birth_year=2000, gender="X")
        today = timezone.localdate()
        AthleteDayCheck.objects.create(
            athlete=long_text, date=today, slot_index=1, updated_by=coach,
            pain=AthleteDayCheck.PAIN_SOME, comment="This evaluation has enough text to appear.",
        )
        AthleteDayCheck.objects.create(
            athlete=red, date=today, slot_index=2, updated_by=coach,
            pain=AthleteDayCheck.PAIN_SERIOUS, comment="This serious issue also has a longer comment.",
        )
        AthleteDayCheck.objects.create(
            athlete=long_text, date=today, slot_index=2, updated_by=coach,
            pain=AthleteDayCheck.PAIN_NONE, comment="Deze evaluatietekst is zeker langer dan dertig tekens.",
        )
        AthleteDayCheck.objects.create(
            athlete=normal, date=today, slot_index=1, updated_by=coach,
            pain=AthleteDayCheck.PAIN_NONE, comment="123456789012345678901234567890",
        )
        self.client.force_login(coach)

        response = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })

        rows = {row["athlete"].name: row for row in response.context["report_rows"]}
        self.assertEqual([entry["color"] for entry in rows["Long Text Athlete"]["evaluations"]], ["yellow", "green"])
        self.assertEqual([entry["color"] for entry in rows["Red Athlete"]["evaluations"]], ["red"])
        self.assertContains(response, 'scope="row">Long Text Athlete</th>', count=1)
        self.assertContains(response, 'class="quick-report-preview yellow"')
        self.assertContains(response, 'aria-haspopup="dialog"')
        self.assertContains(response, "This evaluation has enough text to appear.")
        self.assertNotContains(response, "Normal Athlete")

    def test_quick_coach_report_important_evaluation_respects_time_date_and_access(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-eval-access", password="secret", is_staff=True,
        )
        other = get_user_model().objects.create_user(
            username="quick-report-eval-private", password="secret", is_staff=True,
        )
        visible = Athlete.objects.create(owner=coach, name="Old Evaluation", birth_year=2000, gender="X")
        private = Athlete.objects.create(owner=other, name="Private Evaluation", birth_year=2000, gender="X")
        today = timezone.localdate()
        old_check = AthleteDayCheck.objects.create(
            athlete=visible, date=today - timedelta(days=1), slot_index=1, updated_by=coach,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            pain=AthleteDayCheck.PAIN_SERIOUS, comment="Old but important evaluation with a long comment",
        )
        AthleteDayCheck.objects.filter(pk=old_check.pk).update(
            updated_at=timezone.now() - timedelta(hours=25),
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Flex Planner evaluation detail")
        for index, text in ((1, "5 km Z1"), (2, "8 km Z2")):
            slot = TrainingSlot.objects.create(
                plan=plan, athlete=visible, date=old_check.date, slot_index=index,
            )
            slot.segments.create(type="CORE", text=text, zone=str(index))
        private_check = AthleteDayCheck.objects.create(
            athlete=private, date=today, slot_index=1, updated_by=other,
            pain=AthleteDayCheck.PAIN_SERIOUS, comment="This long evaluation must stay private.",
        )
        self.client.force_login(coach)

        one_day = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })
        two_days = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "48",
        })

        self.assertNotContains(one_day, "Old Evaluation")
        self.assertContains(two_days, "Old Evaluation")
        self.assertNotContains(two_days, "Private Evaluation")
        self.assertContains(two_days, f"hours=48&amp;training_evaluation={old_check.pk}")
        params = {"view": "quick_coach_report", "hours": "48", "training_evaluation": old_check.pk}
        detail = self.client.get("/coach/daily-overview-other/", params)
        self.assertEqual(detail.json(), {"segments": [{"label": "Main", "text": "5 km Z1", "zone": "1"}]})
        self.assertEqual(self.client.get("/coach/daily-overview-other/", {**params, "hours": "24"}).status_code, 404)
        self.assertEqual(self.client.get(
            "/coach/daily-overview-other/", {**params, "training_evaluation": private_check.pk},
        ).status_code, 404)

    def test_quick_coach_report_warns_after_four_days_without_evaluations(self):
        coach = get_user_model().objects.create_user(username="missed-report", is_staff=True)
        plan = TrainingPlan.objects.create(owner=coach, name="Flex Planner missed report")
        today = timezone.localdate()
        athletes = [
            Athlete.objects.create(owner=coach, name=name, birth_year=2000, gender="X")
            for name in ("Behind", "Evaluated", "Reports disabled")
        ]
        athletes[2].training_reports_enabled = False
        athletes[2].save(update_fields=["training_reports_enabled"])
        for athlete in athletes:
            for days_ago in (0, 1, 4, 5):
                slot = TrainingSlot.objects.create(
                    plan=plan, athlete=athlete, date=today - timedelta(days=days_ago), slot_index=1,
                )
                slot.segments.create(type="CORE", text="5 km Z1")
        AthleteDayCheck.objects.create(
            athlete=athletes[0], date=today - timedelta(days=1), updated_by=coach,
        )
        AthleteDayCheck.objects.create(
            athlete=athletes[1], date=today - timedelta(days=4), updated_by=coach,
            status=AthleteDayCheck.STATUS_NOT_DONE,
        )
        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "quick_coach_report", "hours": "24"})
        row, = response.context["report_rows"]
        self.assertEqual(row["athlete"], athletes[0])
        self.assertEqual(row["missed"], 2)
        self.assertContains(response, '<div class="quick-report-warning">Missed evaluations: 2</div>')
        self.assertNotContains(response, '<th scope="col">Missed evaluations</th>')

    def test_quick_coach_report_omits_slots_that_show_a_watch_clock(self):
        coach = get_user_model().objects.create_user(
            username="quick-report-watch", password="secret", is_staff=True,
        )
        other = get_user_model().objects.create_user(
            username="quick-report-watch-private", password="secret", is_staff=True,
        )
        athlete = Athlete.objects.create(owner=coach, name="Watch Athlete", birth_year=2000, gender="X")
        private = Athlete.objects.create(owner=other, name="Private Watch Athlete", birth_year=2000, gender="X")
        plan = TrainingPlan.objects.create(owner=coach, name="Watch report plan")
        private_plan = TrainingPlan.objects.create(owner=other, name="Private watch report plan")
        today = timezone.localdate()
        TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=today, slot_index=1,
            source="watch_c", watch_loads=[{"meters": 1000, "seconds": 240}],
        )
        TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=today, slot_index=2,
            source="planned", watch_training_snapshot={
                "source": "watch_a",
                "watch_loads": [{"meters": 800, "seconds": 210}],
                "segments": [],
            },
        )
        private_slot = TrainingSlot.objects.create(
            plan=private_plan, athlete=private, date=today, slot_index=1,
            source="watch_e", watch_loads=[{"meters": 1000, "seconds": 240}],
        )
        old_slot = TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=today - timedelta(days=1), slot_index=2,
            source="watch_d", watch_loads=[{"meters": 1000, "seconds": 240}],
        )
        TrainingSlot.objects.filter(pk=old_slot.pk).update(
            updated_at=timezone.now() - timedelta(hours=25),
        )
        self.client.force_login(coach)

        one_day = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "24",
        })
        two_days = self.client.get("/coach/daily-overview-other/", {
            "view": "quick_coach_report", "hours": "48",
        })

        self.assertNotContains(one_day, "Watch Training")
        self.assertNotContains(one_day, "Polar A")
        self.assertNotContains(one_day, "Private Watch Athlete")
        self.assertNotContains(one_day, "Garmin D")
        self.assertNotContains(two_days, "Watch Training")

    def test_athlete_team_follows_coach_team(self):
        coach = get_user_model().objects.create_user(
            username="team-coach", password="secret", is_staff=True
        )
        atverni, _ = Team.objects.get_or_create(name="Atverni")
        llg, _ = Team.objects.get_or_create(name="LLG")
        CoachSettings.objects.create(user=coach, team=atverni)

        athlete = Athlete.objects.create(
            owner=coach,
            name="Team Athlete",
            birth_year=2000,
            gender="X",
        )
        self.assertEqual(athlete.team_id, atverni.id)

        settings = CoachSettings.objects.get(user=coach)
        settings.team = llg
        settings.save()
        athlete.refresh_from_db()
        self.assertEqual(athlete.team_id, llg.id)

    def test_coach_planning_overview_is_grouped(self):
        user = get_user_model().objects.create_user(
            username="planning-coach",
            password="secret",
            is_staff=True,
        )
        self.client.force_login(user)

        response = self.client.get("/planning/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Coach plannings")
        self.assertContains(response, "Views")
        self.assertContains(response, "Standards")
        self.assertContains(response, "Year Planner")
        self.assertContains(response, "Standard Strength")

    def test_all_vital_extremes_color_direction_and_recency(self):
        coach = get_user_model().objects.create_user(username="all-vital-colors", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Vital Colors", birth_year=2000, gender="X")
        self.client.force_login(coach)
        day = date(2026, 11, 7)
        for values, low_age, high_age in (
            ((7, 8, 9, 8), 0, 2), ((9, 7, 8, 8), 1, 0),
            ((8, 9, 7, 8), 2, 1), ((8, 8, 8, 9, 7), 4, 3),
            ((8, 8, 8), None, None), ((9, 8, 7, 9), 2, 0),
        ):
            AthleteDailyVital.objects.filter(athlete=athlete).delete()
            for offset, value in enumerate(values):
                AthleteDailyVital.objects.create(athlete=athlete, date=day-timedelta(days=offset),
                    sleep_hours=value, sleep_quality=value, morning_hr=value+40, hrv=value+50)
            for clock in (time(7, 59), time(8)):
                effective_day = day + timedelta(days=1) if clock.hour < 8 else day
                with self.subTest(values=values, clock=clock), patch("core.views.coach.timezone.localtime", return_value=timezone.make_aware(datetime.combine(effective_day, clock))):
                    response = self.client.get("/coach/daily-overview-other/?vital=summary&metric=range")
                    for cell in response.context["vital_rows"][0]["values"]:
                        for bound, age in (("low", low_age), ("high", high_age)):
                            color = "green" if (bound == "low") == (cell["key"] == "morning_hr") else "red"
                            expected = f"vital-extreme-{color}-{'dark' if age == 0 else 'light'}" if age is not None and age <= 2 else ""
                            self.assertEqual(cell[f"{bound}_class"], expected)
                    self.assertEqual(response.content.decode().count('class="vital-extreme-'),
                        4 * sum(age is not None and age <= 2 for age in (low_age, high_age)))

    def test_vitals_day_changes_at_eight_local_time(self):
        coach = get_user_model().objects.create_user(username="sleep-cutoff", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Sleep Cutoff", birth_year=2000, gender="X")
        self.client.force_login(coach)
        day = date(2026, 11, 7)
        for offset, hours in ((0, 10), (1, 9), (2, 7), (3, 8), (14, 6)):
            AthleteDailyVital.objects.create(athlete=athlete, date=day - timedelta(days=offset), sleep_hours=hours, sleep_quality=hours)
        for clock, expected_end, low, high in (
            (time(7, 59, 59), day - timedelta(days=1), "", "vital-extreme-green-dark"),
            (time(8), day, "vital-extreme-red-light", "vital-extreme-green-dark"),
        ):
            with self.subTest(clock=clock), patch("core.views.coach.timezone.localtime", return_value=timezone.make_aware(datetime.combine(day, clock))):
                response = self.client.get("/coach/daily-overview-other/?vital=summary&metric=range")
                cell = response.context["vital_rows"][0]["values"][0]
                self.assertEqual(response.context["vitals_window_end"], expected_end)
                self.assertEqual(response.context["vitals_window_start"], expected_end.replace(month=5))
                self.assertEqual(cell["sample_count"], 4)
                self.assertEqual(cell["low_class"], low)
                self.assertEqual(cell["high_class"], high)
                self.assertContains(response, f'class="{high}" title="Sleep length highest:')
                # Both sleep metrics use the same direction; only range endpoints receive color.
                self.assertEqual(response.context["vital_rows"][0]["values"][1]["high_class"], high)
                self.assertEqual(response.content.decode().count('class="vital-extreme-'), 2 if clock.hour < 8 else 4)

    def test_sleep_extremes_use_recent_dates_in_fourteen_day_window(self):
        local_noon = timezone.make_aware(datetime.combine(date.today(), time(12)))
        clock = patch("core.views.coach.timezone.localtime", return_value=local_noon)
        clock.start()
        self.addCleanup(clock.stop)
        coach = get_user_model().objects.create_user(username="sleep-colors", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Sleep Colors", birth_year=2000, gender="X")
        self.client.force_login(coach)
        today = timezone.localdate()
        cases = [
            ((7, 8, 9, 8), "vital-extreme-red-dark", "vital-extreme-green-light"),
            ((9, 7, 8, 8), "vital-extreme-red-light", "vital-extreme-green-dark"),
            ((8, 9, 7, 8), "vital-extreme-red-light", "vital-extreme-green-light"),
            ((8, 8, 8, 7), "", "vital-extreme-green-dark"),
            ((8, 8, 8, 9, 7), "", ""),
            ((8, 8, 8, 8), "", ""),
            ((9, 8, 7, 9), "vital-extreme-red-light", "vital-extreme-green-dark"),
        ]
        for values, low_class, high_class in cases:
            with self.subTest(values=values):
                AthleteDailyVital.objects.filter(athlete=athlete).delete()
                for offset, value in enumerate(values):
                    AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=offset), sleep_hours=value)
                AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=14), sleep_hours=20)
                response = self.client.get("/coach/daily-overview-other/?vital=summary&metric=range")
                cell = response.context["vital_rows"][0]["values"][0]
                self.assertEqual(cell["low_class"], low_class)
                self.assertEqual(cell["high_class"], high_class)
                self.assertEqual(cell["sample_count"], len(values))
                if low_class:
                    self.assertContains(response, f'class="{low_class}" title="Sleep length lowest:')
                if high_class:
                    self.assertContains(response, f'class="{high_class}" title="Sleep length highest:')

    def test_daily_overview_other_shows_selected_vital_average(self):
        local_noon = timezone.make_aware(datetime.combine(date.today(), time(12)))
        clock = patch("core.views.coach.timezone.localtime", return_value=local_noon)
        clock.start()
        self.addCleanup(clock.stop)
        coach = get_user_model().objects.create_user(
            username="vitals-overview-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Vital Athlete",
            birth_year=2000,
            gender="X",
        )
        second_athlete = Athlete.objects.create(
            owner=coach,
            name="Not Enough Vital Athlete",
            birth_year=2001,
            gender="X",
        )
        today = date.today()
        for offset, value in enumerate((7, 8, 9)):
            AthleteDailyVital.objects.create(
                athlete=athlete,
                date=today - timedelta(days=offset),
                sleep_hours=value, sleep_quality=value - 1, morning_hr=50 + offset * 5, hrv=60 + offset * 20,
            )
        for offset, value in enumerate((7, 8)):
            AthleteDailyVital.objects.create(
                athlete=second_athlete,
                date=today - timedelta(days=offset),
                sleep_hours=value,
            )

        self.client.force_login(coach)
        response = self.client.get("/coach/daily-overview-other/?vital=sleep_hours&show_na=1&metric=avg28&metric=range")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sleep length")
        self.assertContains(response, "Vital Athlete")
        self.assertContains(response, "Not Enough Vital Athlete")
        self.assertContains(response, ">8.0<")
        self.assertNotContains(response, "8.0 h")
        self.assertContains(response, "NA")
        for label in ("Sleep length", "Sleep quality", "Morning HR", "HRV"):
            self.assertContains(response, label)
        for expected in ("7.0–9.0", "6.0–8.0", "50.0–60.0", "60.0–100.0"):
            self.assertContains(response, expected)
        self.assertNotContains(response, "HR zones")
        self.assertNotContains(response, 'name="show_na"')
        self.assertEqual([option["label"] for option in response.context["metric_options"]],
                         ["Today", "3dAVG", "4wAVG", "6mAVG", "SD", "Hi-Lo", "1d%"])
        # Old links still open Vitals; the removed options do not affect its rows.
        for key in ("sleep_hours", "sleep_quality", "morning_hr", "hrv", "hr_zones"):
            combined = self.client.get(f"/coach/daily-overview-other/?vital={key}&metric=range&show_na=1")
            self.assertEqual(combined.context["overview_mode"], "vitals")
            self.assertEqual([row["athlete"].id for row in combined.context["vital_rows"]], [athlete.id])
        # One old outlier and missing values do not alter the fourteen-day range.
        AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=14), sleep_hours=20)
        AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=4), hrv=0)
        combined = self.client.get("/coach/daily-overview-other/?view=vitals&metric=range")
        cells = combined.context["vital_rows"][0]["values"]
        self.assertEqual(cells[0]["value"], "7.0–9.0")
        self.assertEqual(cells[0]["sample_count"], 3)
        self.assertEqual(cells[3]["value"], "0.0–100.0")

    def test_team_vital_today_colors_use_sd_and_reverse_morning_hr(self):
        coach = get_user_model().objects.create_user(username="team-vital-today-colors", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Today colors", birth_year=2000, gender="X")
        self.client.force_login(coach)
        day = date(2026, 12, 6)
        for offset in range(6):
            AthleteDailyVital.objects.create(
                athlete=athlete, date=day - timedelta(days=offset),
                sleep_hours=8 if offset else 10, morning_hr=48 if offset else 60,
                sleep_quality=(8 if offset else 6) if offset < 3 else None,
                hrv=(70 if offset else 80) if offset < 3 else None,
            )
        with patch("core.views.coach.timezone.localtime", return_value=timezone.make_aware(datetime.combine(day, time(12)))):
            response = self.client.get("/coach/daily-overview-other/?view=vitals&metric=today&metric=avg6m")
        cells = response.context["vital_rows"][0]["values"]
        self.assertEqual([cell.get("today_class") for cell in cells[::2]], [
            "vital-extreme-green-dark", "vital-extreme-red-light",
            "vital-extreme-red-dark", "vital-extreme-green-light",
        ])
        self.assertFalse(any(cell.get("today_class") for cell in cells[1::2]))
        self.assertContains(response, 'class="vital-extreme-red-dark">60.0</span>')

    def test_team_vital_metrics_remember_last_selection_per_coach(self):
        users = get_user_model().objects
        coach = users.create_user(username="remember-vital-metrics", is_staff=True)
        other = users.create_user(username="other-vital-metrics", is_staff=True)
        url = reverse("daily_overview_other")
        vitals = url + "?view=vitals"
        self.client.force_login(coach)
        data = {"action": "save_vital_metrics", "metric": ["sd", "percentile", "unknown", "sd"]}
        self.assertRedirects(self.client.post(url, data), vitals)
        self.client.get(vitals + "&metric=today")
        response = self.client.get(vitals)
        self.assertEqual([option["key"] for option in response.context["active_metrics"]], ["sd", "percentile"])

        self.client.force_login(other)
        response = self.client.get(vitals)
        self.assertEqual([option["key"] for option in response.context["active_metrics"]],
                         ["today", "avg3", "avg28", "range"])

        self.client.force_login(coach)
        self.assertRedirects(self.client.post(url, {"action": "save_vital_metrics"}), vitals)
        self.assertEqual(self.client.get(vitals).context["active_metrics"], [])

    def test_team_vital_metric_selection_and_partial_history(self):
        coach = get_user_model().objects.create_user(username="team-vital-metrics", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Partial history", birth_year=2000, gender="X")
        self.client.force_login(coach)
        day = date(2026, 12, 6)
        for offset, value in ((0, 10), (2, 8), (21, 6), (50, 4), (190, 100)):
            AthleteDailyVital.objects.create(athlete=athlete, date=day - timedelta(days=offset), sleep_hours=value)
        url = "/coach/daily-overview-other/?view=vitals"
        with patch("core.views.coach.timezone.localtime", return_value=timezone.make_aware(datetime.combine(day, time(12)))):
            response = self.client.get(url + "&metric=today&metric=avg3&metric=avg28&metric=avg6m&metric=sd")
            self.assertEqual(response.context["metric_count"], 4)
            self.assertEqual([cell["value"] for cell in response.context["vital_rows"][0]["values"][:4]],
                             ["10.0", "9.0", "8.0", "7.0"])
            response = self.client.get(url + "&metric=sd&metric=sd1&metric=sd3&metric=percentile")
            self.assertEqual([cell["value"] for cell in response.context["vital_rows"][0]["values"][:2]],
                             ["2.2", "88%"])
            response = self.client.get(url + "&metrics=1")
            self.assertContains(response, "Choose a metric to show the table.")

    def test_focus_points_page_lists_active_coach_athletes(self):
        coach = get_user_model().objects.create_user(
            username="focus-points-coach", password="secret", is_staff=True
        )
        CoachSettings.objects.create(user=coach, focus_points_enabled=True)
        Athlete.objects.create(owner=coach, name="Zoe Athlete", birth_year=2000, gender="X")
        Athlete.objects.create(owner=coach, name="Anna Athlete", birth_year=2000, gender="X")
        self.client.force_login(coach)

        planning = self.client.get("/planning/")
        self.assertContains(planning, "Focus Points and Desired Improvements")

        response = self.client.get("/planning/focus-points/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Anna Athlete")
        self.assertContains(response, "Zoe Athlete")
        self.assertContains(response, "Comment coaches")
        self.assertContains(response, "Overwrite")
        self.assertContains(response, "Overwrite other coaches")
        self.assertContains(response, 'aria-label="Add your comment for Endurance Z1–Z3"')
        self.assertContains(response, 'data-column-label="Plan"')
        self.assertContains(response, 'data-column-label="Progress"')
        self.assertContains(response, "focus-points-controls")
        self.assertContains(response, "focus-points-import")
        self.assertNotContains(response, "Leave this empty to remove your own comment.")

    def test_athlete_can_view_and_edit_only_own_desired_improvement_comments(self):
        coach = get_user_model().objects.create_user(
            username="desired-points-coach", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="Desired Points Athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Desired Points Athlete",
            birth_year=2000,
            gender="X",
            see_desired_improvement_points=True,
        )
        CoachSettings.objects.create(user=coach, focus_points_enabled=True)
        setting = AthleteFocusPoint.objects.create(
            athlete=athlete,
            point_key="speed",
            priority=1,
            athlete_comment="Keep relaxed shoulders.",
            plan_text="Weekly sprint progression.",
            progress_text="Consistency improving.",
        )
        FocusPointComment.objects.create(
            athlete=athlete,
            coach=coach,
            point_key="speed",
            comment="Coach-only note.",
        )

        self.client.force_login(athlete_user)
        planning = self.client.get("/planning/")
        self.assertContains(planning, "Focus Points and Desired Improvements")
        page = self.client.get("/planning/focus-points/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Comments athletes")
        self.assertNotContains(page, ">Plan<", html=False)
        self.assertNotContains(page, ">Prio<", html=False)
        self.assertNotContains(page, ">Progress<", html=False)
        self.assertContains(page, "Keep relaxed shoulders.")
        self.assertNotContains(page, "Coach-only note.")
        self.assertNotContains(page, "Comment coaches")

        saved = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "athlete_comment",
            "point_key": "speed",
            "comment": "New athlete note.",
        })
        self.assertEqual(saved.status_code, 302)
        setting.refresh_from_db()
        self.assertEqual(setting.athlete_comment, "New athlete note.")

        self.client.force_login(coach)
        toggle = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "toggle_plan_visibility",
            "show_to_athlete": "on",
        })
        self.assertEqual(toggle.status_code, 302)
        athlete.refresh_from_db()
        self.assertTrue(athlete.show_plan_to_athlete)
        coach_page = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(coach_page, "New athlete note.")
        self.assertContains(coach_page, "Coach-only note.")
        self.assertContains(coach_page, "Show to athlete")

        self.client.force_login(athlete_user)
        shown_page = self.client.get("/planning/focus-points/")
        self.assertContains(shown_page, "Plan")
        self.assertContains(shown_page, "Prio")
        self.assertContains(shown_page, "Progress")
        self.assertContains(shown_page, "Weekly sprint progression.")
        self.assertContains(shown_page, "Consistency improving.")
        self.assertNotContains(shown_page, "Coach-only note.")
        self.assertNotContains(shown_page, "desired-points-coach")

    def test_focus_point_comments_are_per_coach_but_plan_and_progress_are_shared(self):
        coach = get_user_model().objects.create_user(
            username="Iain_Somers", password="secret", is_staff=True,
            first_name="Iain", last_name="Somers",
        )
        other_coach = get_user_model().objects.create_user(
            username="Tomasz_Olsthoorn_Lewandowski", password="secret", is_staff=True,
            first_name="Tomasz", last_name="Olsthoorn",
        )
        athlete = Athlete.objects.create(owner=coach, name="Focus Athlete", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=coach, focus_points_enabled=True)
        key = "endurance_z1_z3"
        FocusPointComment.objects.create(
            athlete=athlete, coach=other_coach, point_key=key, comment="Needs more easy mileage."
        )
        self.client.force_login(coach)

        saved = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "point_key": key,
            "comment": "Build consistently.",
        })
        self.assertRedirects(saved, f"/planning/focus-points/?athlete={athlete.id}&saved=1")
        self.assertEqual(FocusPointComment.objects.filter(athlete=athlete, point_key=key).count(), 2)
        page = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(page, "TL:")
        self.assertContains(page, "IS:")
        self.assertNotContains(page, "TO:")
        self.assertContains(page, "Needs more easy mileage.")

        for column, text in (("plan", "Build the weekly progression."), ("progress", "Improving steadily.")):
            saved_column = self.client.post("/planning/focus-points/", {
                "athlete_id": str(athlete.id),
                "action": "shared_note",
                "point_key": key,
                "column": column,
                "comment": text,
            })
            self.assertEqual(saved_column.status_code, 302)
            setting = AthleteFocusPoint.objects.get(athlete=athlete, point_key=key)
            self.assertEqual(getattr(setting, f"{column}_text"), text)

        page = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(page, "Build the weekly progression.")
        self.assertContains(page, "Improving steadily.")
        self.assertContains(page, 'class="focus-priority-column"')

        # A second editable coach overwrites the one shared value, without a coach prefix.
        second_editor = get_user_model().objects.create_user(
            username="shared-note-editor", password="secret", is_staff=True,
        )
        CoachAccess.objects.create(owner=coach, grantee=second_editor, can_edit=True)
        self.client.force_login(second_editor)
        session = self.client.session
        session["active_coach_owner_id"] = coach.id
        session.save()
        replaced_plan = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "shared_note",
            "point_key": key,
            "column": "plan",
            "comment": "Updated plan for everyone.",
        })
        self.assertEqual(replaced_plan.status_code, 302)
        setting.refresh_from_db()
        self.assertEqual(setting.plan_text, "Updated plan for everyone.")
        shared_page = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(shared_page, "Updated plan for everyone.")
        self.assertNotContains(shared_page, "TL: Updated plan")

        self.client.force_login(coach)
        replaced = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "point_key": key,
            "comment": "Only this comment remains.",
            "overwrite_all": "on",
        })
        self.assertRedirects(replaced, f"/planning/focus-points/?athlete={athlete.id}&saved=1")
        remaining = FocusPointComment.objects.filter(athlete=athlete, point_key=key)
        self.assertEqual(remaining.count(), 1)
        self.assertEqual(remaining.get().coach_id, coach.id)
        self.assertEqual(remaining.get().comment, "Only this comment remains.")

    def test_focus_point_edit_rights_are_required_for_shared_coach_comments(self):
        owner = get_user_model().objects.create_user(
            username="focus-shared-owner", password="secret", is_staff=True
        )
        editor = get_user_model().objects.create_user(
            username="focus-shared-editor", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=owner, name="Shared Focus Athlete", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=owner, focus_points_enabled=True)
        access = CoachAccess.objects.create(owner=owner, grantee=editor, can_edit=True)
        self.client.force_login(editor)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()

        editable = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertEqual(editable.status_code, 200)
        self.assertContains(editable, "Add comment")
        saved = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "point_key": "speed",
            "comment": "Shared edit note.",
        })
        self.assertEqual(saved.status_code, 302)
        self.assertTrue(FocusPointComment.objects.filter(athlete=athlete, coach=editor, comment="Shared edit note.").exists())

        access.can_edit = False
        access.save(update_fields=["can_edit"])
        view_only = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertEqual(view_only.status_code, 200)
        self.assertContains(view_only, "View only")
        denied = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "point_key": "speed",
            "comment": "Should not save.",
        })
        self.assertEqual(denied.status_code, 403)
        import_denied = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "import_comments",
            "confirm_replace": "on",
        })
        self.assertEqual(import_denied.status_code, 403)

    def test_focus_point_priority_and_other_labels_are_shared_per_athlete(self):
        owner = get_user_model().objects.create_user(
            username="focus-shared-owner", password="secret", is_staff=True
        )
        editor = get_user_model().objects.create_user(
            username="focus-shared-editor", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=owner, name="Shared Focus Athlete", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=owner, focus_points_enabled=True)
        self.client.force_login(owner)

        initial = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(initial, "Other 1")
        self.assertContains(initial, "focus-priority-trigger")
        self.assertNotContains(initial, '<select name="priority"', html=False)
        for payload in (
            {"action": "priority", "point_key": "speed", "priority": "1"},
            {"action": "priority", "point_key": "endurance_z1_z3", "priority": "2"},
            {"action": "priority", "point_key": "races_tactics", "priority": "3"},
            {"action": "label", "point_key": "other_1", "custom_label": "Running form"},
        ):
            payload["athlete_id"] = str(athlete.id)
            self.assertEqual(self.client.post("/planning/focus-points/", payload).status_code, 302)

        access = CoachAccess.objects.create(owner=owner, grantee=editor, can_edit=True)
        self.client.force_login(editor)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()
        shared_update = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "label",
            "point_key": "other_1",
            "custom_label": "Stride mechanics",
        })
        self.assertEqual(shared_update.status_code, 302)
        shared_priority = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "priority",
            "point_key": "injuries",
            "priority": "1",
        })
        self.assertEqual(shared_priority.status_code, 302)

        page = self.client.get(f"/planning/focus-points/?athlete={athlete.id}")
        self.assertContains(page, "Stride mechanics")
        self.assertContains(page, "🥇")
        self.assertContains(page, "🥈")
        self.assertContains(page, "🥉")
        setting = AthleteFocusPoint.objects.get(athlete=athlete, point_key="speed")
        self.assertEqual(setting.priority, 2)
        self.assertEqual(
            AthleteFocusPoint.objects.get(athlete=athlete, point_key="endurance_z1_z3").priority,
            3,
        )
        self.assertIsNone(
            AthleteFocusPoint.objects.get(athlete=athlete, point_key="races_tactics").priority
        )
        self.assertEqual(
            AthleteFocusPoint.objects.get(athlete=athlete, point_key="injuries").priority,
            1,
        )
        label = AthleteFocusPoint.objects.get(athlete=athlete, point_key="other_1")
        self.assertEqual(label.custom_label, "Stride mechanics")

    def test_focus_point_xlsx_import_replaces_only_importing_coach_focus_comments(self):
        coach = get_user_model().objects.create_user(username="xlsx-coach", password="secret", is_staff=True)
        other_coach = get_user_model().objects.create_user(
            username="xlsx-other-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Cari Hughes", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=coach, focus_points_enabled=True)
        FocusPointComment.objects.create(
            athlete=athlete, coach=coach, point_key="speed", comment="Old speed comment"
        )
        FocusPointComment.objects.create(
            athlete=athlete, coach=coach, point_key="endurance_z1_z3", comment="Old endurance comment"
        )
        FocusPointComment.objects.create(
            athlete=athlete, coach=coach, point_key="speed__plan", comment="Keep the plan comment"
        )
        FocusPointComment.objects.create(
            athlete=athlete, coach=other_coach, point_key="speed", comment="Keep another coach's comment"
        )
        row = ["Cari Hughes", None, None, "Updated speed comment", None, None, None, None, None, None]
        workbook = SimpleUploadedFile(
            "Standard Comments PACE.xlsx", _focus_comments_xlsx([row]),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(coach)

        response = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "import_comments",
            "confirm_replace": "on",
            "comments_workbook": workbook,
        })

        self.assertRedirects(
            response,
            f"/planning/focus-points/?athlete={athlete.id}&imported=1&comments=1",
        )
        self.assertTrue(FocusPointComment.objects.filter(
            athlete=athlete, coach=coach, point_key="endurance_z1_z3", comment="Old endurance comment"
        ).exists())
        self.assertTrue(FocusPointComment.objects.filter(
            athlete=athlete, coach=coach, point_key="speed", comment="Updated speed comment"
        ).exists())
        self.assertTrue(FocusPointComment.objects.filter(
            athlete=athlete, coach=coach, point_key="speed__plan", comment="Keep the plan comment"
        ).exists())
        self.assertTrue(FocusPointComment.objects.filter(
            athlete=athlete, coach=other_coach, point_key="speed", comment="Keep another coach's comment"
        ).exists())

    def test_focus_point_xlsx_import_rejects_unmatched_names_without_changing_comments(self):
        coach = get_user_model().objects.create_user(username="xlsx-scope-coach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="In Scope", birth_year=2000, gender="X")
        CoachSettings.objects.create(user=coach, focus_points_enabled=True)
        existing = FocusPointComment.objects.create(
            athlete=athlete, coach=coach, point_key="speed", comment="Must remain"
        )
        row = ["Not In Scope", None, None, "New comment", None, None, None, None, None, None]
        workbook = SimpleUploadedFile(
            "comments.xlsx", _focus_comments_xlsx([row]),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.force_login(coach)

        response = self.client.post("/planning/focus-points/", {
            "athlete_id": str(athlete.id),
            "action": "import_comments",
            "confirm_replace": "on",
            "comments_workbook": workbook,
        })

        self.assertRedirects(
            response,
            f"/planning/focus-points/?athlete={athlete.id}&import_error=Not+found+among+athletes+you+can+access%3A+Not+In+Scope",
        )
        error_page = self.client.get(response.url)
        self.assertContains(error_page, "Not found among athletes you can access")
        existing.refresh_from_db()
        self.assertEqual(existing.comment, "Must remain")

    def test_detailed_camps_are_coach_configurable(self):
        user = get_user_model().objects.create_user(
            username="camp-settings-coach",
            password="secret",
            is_staff=True,
        )
        self.client.force_login(user)

        dashboard = self.client.get("/")
        self.assertContains(dashboard, "Settings")

        settings_page = self.client.get("/settings/")
        self.assertEqual(settings_page.status_code, 200)
        self.assertContains(settings_page, "Planning Camps")
        self.assertNotContains(settings_page, "Shared coach whereabouts in Year Planner")

        planning_before = self.client.get("/planning/")
        self.assertNotContains(planning_before, "Details Camps")

        response = self.client.post(
            "/settings/",
            {
                "detailed_camps_enabled": "on",
            },
        )
        self.assertRedirects(response, "/settings/")
        saved_settings = CoachSettings.objects.get(user=user)
        self.assertTrue(saved_settings.detailed_camps_enabled)

        planning_after = self.client.get("/planning/")
        self.assertContains(planning_after, "Details Camps")
        self.assertEqual(self.client.get("/planning/detailed-camps/").status_code, 200)

    def test_evaluations_module_can_be_disabled_for_coach_and_athletes(self):
        coach = get_user_model().objects.create_user(
            username="evaluation-toggle-coach", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="evaltoggleathlete", password="secret"
        )
        Athlete.objects.create(
            owner=coach,
            name="Eval Toggle Athlete",
            birth_year=2000,
            gender="X",
        )

        self.client.force_login(coach)
        settings_page = self.client.get("/settings/")
        self.assertContains(settings_page, "Evaluations")
        self.assertContains(settings_page, "evaluations-enabled")

        response = self.client.post("/settings/", {})
        self.assertRedirects(response, "/settings/")
        self.assertFalse(CoachSettings.objects.get(user=coach).evaluations_enabled)
        self.assertNotContains(self.client.get("/"), "Open evaluations")
        self.assertNotContains(self.client.get("/planning/"), 'href="/evaluations/"')
        self.assertRedirects(self.client.get("/evaluations/"), "/")

        self.client.force_login(athlete_user)
        self.assertNotContains(self.client.get("/"), "Open evaluations")
        self.assertNotContains(self.client.get("/planning/"), 'href="/evaluations/"')
        self.assertRedirects(self.client.get("/evaluations/"), "/")

        self.client.force_login(coach)
        response = self.client.post("/settings/", {"evaluations_enabled": "on"})
        self.assertRedirects(response, "/settings/")
        self.assertTrue(CoachSettings.objects.get(user=coach).evaluations_enabled)
        self.assertNotContains(self.client.get("/"), 'href="/evaluations/"')
        self.assertContains(self.client.get("/planning/"), 'href="/evaluations/"')
        self.client.force_login(athlete_user)
        self.assertNotContains(self.client.get("/"), 'href="/evaluations/"')
        self.assertContains(self.client.get("/planning/"), 'href="/evaluations/"')

    def test_coach_can_toggle_session_km_in_settings(self):
        coach = get_user_model().objects.create_user(
            username="session-km-settings-coach",
            password="secret",
            is_staff=True,
        )
        self.client.force_login(coach)

        settings_page = self.client.get("/settings/")
        self.assertContains(settings_page, "See session km")
        self.assertContains(settings_page, 'name="see_session_km"')
        self.assertContains(settings_page, 'id="see-session-km" name="see_session_km" checked')

        disabled = self.client.post("/settings/", {})
        self.assertRedirects(disabled, "/settings/")
        self.assertFalse(CoachSettings.objects.get(user=coach).see_session_km)

        enabled = self.client.post("/settings/", {"see_session_km": "on"})
        self.assertRedirects(enabled, "/settings/")
        self.assertTrue(CoachSettings.objects.get(user=coach).see_session_km)

    def test_coach_can_select_pause_mode_and_invalid_option_is_rejected(self):
        coach = get_user_model().objects.create_user(
            username="pause-mode-settings-coach",
            password="secret",
            is_staff=True,
        )
        self.client.force_login(coach)

        settings_page = self.client.get("/settings/")
        self.assertContains(settings_page, "P(ause)mode")
        self.assertContains(settings_page, 'name="pause_mode"')
        self.assertContains(settings_page, '<option value="always_static" selected>Static unless &quot;ap&quot;</option>', html=True)
        self.assertContains(settings_page, 'Active unless &quot;pp&quot;')

        response = self.client.post("/settings/", {"pause_mode": "active_unless_pp"})
        self.assertRedirects(response, "/settings/")
        settings = CoachSettings.objects.get(user=coach)
        self.assertEqual(settings.pause_mode, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP)

        invalid = self.client.post("/settings/", {"pause_mode": "unsupported"})
        self.assertRedirects(invalid, "/settings/")
        settings.refresh_from_db()
        self.assertEqual(settings.pause_mode, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP)

    def test_athlete_pause_mode_is_coach_only_and_overrides_coach_default(self):
        coach = get_user_model().objects.create_user(
            username="athlete-pause-mode-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Athlete pause mode",
            birth_year=2000,
            gender="X",
        )
        coach_settings = CoachSettings.objects.create(
            user=coach,
            pause_mode=CoachSettings.PAUSE_MODE_ALWAYS_STATIC,
        )
        self.client.force_login(coach)

        coach_view = self.client.get(f"/coach/athletes/{athlete.id}/edit/")
        self.assertEqual(coach_view.status_code, 200)
        self.assertContains(coach_view, 'name="pause_mode"')
        self.assertContains(coach_view, '<option value="always_static" selected>Static unless &quot;ap&quot;</option>', html=True)

        response = self.client.post(
            f"/coach/athletes/{athlete.id}/edit/",
            {
                "name": athlete.name,
                "birth_year": athlete.birth_year,
                "gender": athlete.gender,
                "pause_mode": CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP,
                "z1_pace": "5:00", "z2_pace": "4:30", "z3_pace": "4:00",
                "z4_pace": "3:40", "z5_pace": "3:20",
            },
        )
        self.assertEqual(response.status_code, 302)
        athlete.refresh_from_db()
        self.assertEqual(athlete.pause_mode, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP)

        # The athlete self-view has no linked account in this legacy fixture;
        # visibility is enforced by the template's ``not self_view`` guard.

    def test_other_coach_cannot_change_owner_settings(self):
        owner = get_user_model().objects.create_user(
            username="settings-owner", password="secret", is_staff=True
        )
        grantee = get_user_model().objects.create_user(
            username="settings-grantee", password="secret", is_staff=True
        )
        CoachAccess.objects.create(owner=owner, grantee=grantee, can_edit=True)
        CoachSettings.objects.create(user=owner, evaluations_enabled=True)

        self.client.force_login(grantee)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()

        settings_page = self.client.get("/settings/")
        self.assertEqual(settings_page.status_code, 200)
        self.assertContains(settings_page, "evaluation-sharing-matrix")
        self.assertContains(settings_page, "settings-grantee")
        self.assertNotContains(settings_page, "Save settings")
        self.assertContains(settings_page, "evaluation-share-")
        self.assertContains(settings_page, "disabled")

        response = self.client.post("/settings/", {"evaluations_enabled": "off"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(CoachSettings.objects.get(user=owner).evaluations_enabled)

    def test_evaluation_sharing_matrix_limits_shared_coach_views(self):
        owner = get_user_model().objects.create_user(
            username="evaluation-sharing-owner", password="secret", is_staff=True
        )
        grantee = get_user_model().objects.create_user(
            username="evaluation-sharing-grantee", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Evaluation Sharing Athlete",
            birth_year=2000,
            gender="X",
        )
        CoachAccess.objects.create(owner=owner, grantee=grantee, can_edit=False)
        CoachSettings.objects.create(user=owner, evaluation_sharing_enabled=True)
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Evaluation sharing plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        today = date.today()
        slot = TrainingSlot.objects.create(plan=plan, date=today, slot_index=1)
        slot.segments.create(type="CORE", text="Easy run", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=today,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=6,
            comment="Good",
            updated_by=athlete.owner,
        )
        AthleteWeekReport.objects.create(athlete=athlete, week_start=today - timedelta(days=today.weekday()))
        AthleteDailyVital.objects.create(athlete=athlete, date=today, sleep_hours=8)

        self.client.force_login(owner)
        settings_page = self.client.get("/settings/")
        self.assertContains(settings_page, "Evaluation sharing")
        self.assertContains(settings_page, "evaluation-sharing-grantee")
        saved = self.client.post(
            "/settings/",
            {
                "evaluations_enabled": "on",
                "evaluation_sharing_enabled": "on",
                f"evaluation-share-{grantee.id}-training": "on",
            },
        )
        self.assertRedirects(saved, "/settings/")
        share = CoachEvaluationSharing.objects.get(owner=owner, grantee=grantee)
        self.assertTrue(share.training)
        self.assertFalse(share.week)
        self.assertFalse(share.vitals)

        self.client.force_login(grantee)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        ayc = self.client.get(f"/athlete/year/?athlete={athlete.id}&year={today.year}&hide=none")
        self.assertTrue(ayc.context["show_training_reports"])
        self.assertFalse(ayc.context["show_week_reports"])
        self.assertFalse(ayc.context["show_daily_vitals"])

        dco = self.client.get(f"/coach/daily-overview/?date={today.isoformat()}&ok=1")
        self.assertIsNotNone(dco.context["rows"][0]["check1"])
        dco_other = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        self.assertEqual(dco_other.context["athlete_rows"][0]["pending_count"], 0)

        flex = self.client.get(
            f"/flex-planner/?start={today.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_checks = [
            cell.get("check")
            for week in flex.context["week_rows"]
            for row in week["athlete_rows"]
            for cell in row["am_cells"] + row["pm_cells"]
        ]
        self.assertTrue(any(flex_checks))

    def test_shared_coach_keeps_legacy_evaluation_visibility_until_sharing_is_enabled(self):
        owner = get_user_model().objects.create_user(
            username="legacy-evaluation-owner", password="secret", is_staff=True
        )
        grantee = get_user_model().objects.create_user(
            username="legacy-evaluation-grantee", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Legacy Evaluation Athlete",
            birth_year=2000,
            gender="X",
        )
        CoachAccess.objects.create(owner=owner, grantee=grantee, can_edit=False)

        self.client.force_login(grantee)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        response = self.client.get(
            f"/athlete/year/?athlete={athlete.id}&year={date.today().year}&hide=none"
        )
        self.assertTrue(response.context["show_training_reports"])

    def test_live_training_schedule_sharing_requires_both_coaches(self):
        receiving_coach = get_user_model().objects.create_user(
            username="live-sharing-receiver", password="secret", is_staff=True
        )
        sending_coach = get_user_model().objects.create_user(
            username="live-sharing-sender", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=receiving_coach,
            name="Live Sharing Athlete",
            birth_year=2000,
            gender="X",
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        slot = AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_REST,
        )
        shared_plan = TrainingPlan.objects.create(
            owner=sending_coach,
            name="Sender live schedule",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        CoachAccess.objects.create(owner=sending_coach, grantee=receiving_coach, can_edit=False)
        CoachSettings.objects.create(user=receiving_coach, live_sharing_training_schedules=True)
        self.client.force_login(receiving_coach)

        before_sender_opt_in = self.client.get(
            f"/planning/base/?athlete={athlete.id}"
        )
        self.assertNotContains(before_sender_opt_in, "Sender live schedule")

        CoachSettings.objects.create(user=sending_coach, live_sharing_training_schedules=True)
        after_both_opt_in = self.client.get(f"/planning/base/?athlete={athlete.id}")
        self.assertContains(after_both_opt_in, "Sender live schedule")

        saved = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "action": "autosave_slot",
                "slot_id": str(slot.id),
                "mode": AthleteBasePlanningSlot.MODE_TRAINER,
                "trainer_plan": str(shared_plan.id),
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(saved.status_code, 200)
        future_block = AthleteBasePlanningBlock.objects.get(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        )
        future_slot = future_block.slots.get(weekday=0, slot_index=1)
        self.assertEqual(future_slot.trainer_plan_id, shared_plan.id)
        slot.refresh_from_db()
        self.assertIsNone(slot.trainer_plan_id)

        CoachSettings.objects.get(user=sending_coach).delete()
        hidden_after_opt_out = self.client.get(f"/planning/base/?athlete={athlete.id}")
        self.assertNotContains(hidden_after_opt_out, "Sender live schedule")

    def test_athlete_ayc_still_shows_assigned_shared_trainer_schedule(self):
        receiving_coach = get_user_model().objects.create_user(
            username="ayc-sharing-receiver", password="secret", is_staff=True
        )
        sending_coach = get_user_model().objects.create_user(
            username="ayc-sharing-sender", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="Assigned Shared Athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=receiving_coach,
            name="Assigned Shared Athlete",
            birth_year=2000,
            gender="X",
        )
        shared_plan = TrainingPlan.objects.create(
            owner=sending_coach,
            name="Assigned shared schedule",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=shared_plan, athlete=athlete)
        day = date.today()
        source_slot = TrainingSlot.objects.create(
            plan=shared_plan,
            date=day,
            slot_index=1,
        )
        source_slot.segments.create(type="CORE", text="Assigned group session", order=0)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=shared_plan,
        )
        CoachAccess.objects.create(owner=sending_coach, grantee=receiving_coach, can_edit=False)
        CoachSettings.objects.create(user=receiving_coach, live_sharing_training_schedules=True)
        CoachSettings.objects.create(user=sending_coach, live_sharing_training_schedules=True)

        self.client.force_login(athlete_user)
        response = self.client.get(f"/athlete/year/?year={day.year}&hide=none")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Assigned group session")

        base_planning = self.client.get(f"/planning/base/?athlete={athlete.id}")
        self.assertEqual(base_planning.status_code, 200)
        self.assertContains(base_planning, "Assigned shared schedule")
        self.assertNotContains(base_planning, "Shared schedule unavailable")

    def test_detailed_camps_group_athletes_and_coaches_by_name(self):
        coach = get_user_model().objects.create_user(
            username="camp-overview-coach",
            password="secret",
            is_staff=True,
        )
        accessible_coach = get_user_model().objects.create_user(
            username="camp-accessible-coach",
            password="secret",
            is_staff=True,
        )
        CoachAccess.objects.create(owner=accessible_coach, grantee=coach, can_edit=True)
        CoachSettings.objects.create(user=coach, detailed_camps_enabled=True)
        first_athlete = Athlete.objects.create(
            owner=coach,
            name="Camp Athlete One",
            birth_year=2000,
            gender="X",
        )
        second_athlete = Athlete.objects.create(
            owner=coach,
            name="Camp Athlete Two",
            birth_year=2000,
            gender="X",
        )
        first_range = YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=first_athlete,
            start_date=date(2026, 10, 7),
            end_date=date(2026, 11, 4),
            whereabouts_type="camp",
            note="Font R",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=second_athlete,
            start_date=date(2026, 10, 7),
            end_date=date(2026, 11, 5),
            whereabouts_type="camp",
            note=" font   r ",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach,
            start_date=date(2026, 10, 6),
            end_date=date(2026, 11, 5),
            whereabouts_type="camp",
            note="FONT R",
        )
        YearPlannerWhereabout.objects.create(
            owner=accessible_coach,
            start_date=date(2026, 10, 8),
            end_date=date(2026, 11, 3),
            whereabouts_type="camp",
            note="Font R",
        )
        self.client.force_login(coach)

        overview = self.client.get("/planning/detailed-camps/")
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.context["camps"][0]["participant_count"], 4)
        self.assertContains(overview, "Font R")

        detail = self.client.get("/planning/detailed-camps/camp/?camp=font+r")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Camp Athlete One")
        self.assertContains(detail, "Camp Athlete Two")
        self.assertContains(detail, "camp-overview-coach")
        self.assertContains(detail, "camp-accessible-coach")
        self.assertContains(detail, "05 Nov 2026")
        self.assertContains(detail, "data-camp-copy")
        self.assertContains(detail, "data-camp-sort")

        saved = self.client.post("/planning/detailed-camps/camp/?camp=font+r", {
            "participant_type": "Athlete",
            "participant_id": first_athlete.id,
            "arrival_date": "2026-10-08",
            "departure_date": "2026-11-06",
            "arrival_flight_number": "KL1234",
            "arrival_flight_time": "10:25",
            "departure_flight_number": "KL4321",
            "departure_flight_time": "18:45",
            "transport_airport_to_camp": "Hertz 123",
            "transport_camp_to_airport": "Shuttle 456",
            "accommodation": "Hotel Font",
            "camp_comments": "Late arrival\nPlease keep dinner",
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json(), {"ok": True})
        first_range.refresh_from_db()
        self.assertEqual(first_range.start_date, date(2026, 10, 8))
        self.assertEqual(first_range.end_date, date(2026, 11, 6))
        self.assertEqual(first_range.arrival_flight_number, "KL1234")
        self.assertEqual(first_range.arrival_flight_time.isoformat(), "10:25:00")
        self.assertEqual(first_range.departure_flight_number, "KL4321")
        self.assertEqual(first_range.departure_flight_time.isoformat(), "18:45:00")
        self.assertEqual(first_range.transport_airport_to_camp, "Hertz 123")
        self.assertEqual(first_range.transport_camp_to_airport, "Shuttle 456")
        self.assertEqual(first_range.accommodation, "Hotel Font")
        self.assertEqual(first_range.camp_comments, "Late arrival\nPlease keep dinner")
        detail = self.client.get("/planning/detailed-camps/camp/?camp=font+r")
        self.assertContains(detail, 'name="camp_comments"')
        self.assertContains(detail, 'name="transport_airport_to_camp"')
        self.assertContains(detail, 'name="transport_camp_to_airport"')
        self.assertContains(detail, 'title="Transport from Airport to Camp"')
        self.assertContains(detail, 'title="Transport from Camp to Airport"')
        self.assertContains(detail, '&#9992; &rarr; &#128663; &rarr; &#9978;', html=False)
        self.assertContains(detail, '&#9978; &rarr; &#128663; &rarr; &#9992;', html=False)
        self.assertContains(detail, 'aria-label="Row number"')
        for number in range(1, len(detail.context["camp"]["participants"]) + 1):
            self.assertContains(detail, f'<td data-camp-row-number>{number}</td>', count=1)
        self.assertContains(detail, "Comments")
        self.assertContains(detail, "Please keep dinner")

        deleted = self.client.post("/planning/detailed-camps/camp/?camp=font+r", {
            "action": "delete_participant",
            "participant_type": "Athlete",
            "participant_id": first_athlete.id,
        })
        self.assertRedirects(deleted, "/planning/detailed-camps/camp/?camp=font+r")
        self.assertFalse(YearPlannerWhereabout.objects.filter(id=first_range.id).exists())
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=second_athlete, note=" font   r ").exists())

    def test_coach_can_rename_camp_across_all_participants(self):
        coach = get_user_model().objects.create_user(username="camp-rename-coach", password="secret", is_staff=True)
        shared_coach = get_user_model().objects.create_user(username="camp-rename-shared", password="secret", is_staff=True)
        CoachAccess.objects.create(owner=shared_coach, grantee=coach, can_edit=True)
        CoachSettings.objects.create(user=coach, detailed_camps_enabled=True)
        athlete = Athlete.objects.create(owner=coach, name="Rename Camp Athlete", birth_year=2000, gender="X")
        own_range = YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete, start_date=date(2026, 10, 7), end_date=date(2026, 10, 10),
            whereabouts_type="camp", note="Autumn Camp",
        )
        coach_range = YearPlannerWhereabout.objects.create(
            owner=shared_coach, start_date=date(2026, 10, 8), end_date=date(2026, 10, 11),
            whereabouts_type="camp", note="autumn camp",
        )
        self.client.force_login(coach)

        detail = self.client.get("/planning/detailed-camps/camp/?camp=autumn+camp")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "data-camp-title-trigger")

        renamed = self.client.post("/planning/detailed-camps/camp/?camp=autumn+camp", {
            "action": "rename_camp", "name": "  Spring   Training Camp  ",
        })
        self.assertRedirects(renamed, "/planning/detailed-camps/camp/?camp=spring+training+camp&saved=1")
        own_range.refresh_from_db()
        coach_range.refresh_from_db()
        self.assertEqual(own_range.note, "Spring Training Camp")
        self.assertEqual(coach_range.note, "Spring Training Camp")

    def test_camp_rename_requires_edit_access_to_every_participant(self):
        coach = get_user_model().objects.create_user(username="camp-rename-limited", password="secret", is_staff=True)
        view_only_coach = get_user_model().objects.create_user(username="camp-rename-view", password="secret", is_staff=True)
        CoachAccess.objects.create(owner=view_only_coach, grantee=coach, can_edit=False)
        CoachSettings.objects.create(user=coach, detailed_camps_enabled=True)
        athlete = Athlete.objects.create(owner=coach, name="Limited Camp Athlete", birth_year=2000, gender="X")
        YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete, start_date=date(2026, 10, 7), end_date=date(2026, 10, 10),
            whereabouts_type="camp", note="Shared Camp",
        )
        view_only_range = YearPlannerWhereabout.objects.create(
            owner=view_only_coach, start_date=date(2026, 10, 8), end_date=date(2026, 10, 11),
            whereabouts_type="camp", note="Shared Camp",
        )
        self.client.force_login(coach)

        detail = self.client.get("/planning/detailed-camps/camp/?camp=shared+camp")
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, '<button type="button" class="camp-title-edit-trigger"')
        renamed = self.client.post("/planning/detailed-camps/camp/?camp=shared+camp", {
            "action": "rename_camp", "name": "Renamed Camp",
        })
        self.assertEqual(renamed.status_code, 403)
        view_only_range.refresh_from_db()
        self.assertEqual(view_only_range.note, "Shared Camp")

    def test_athlete_can_edit_own_details_camp_when_whereabouts_enabled(self):
        coach = get_user_model().objects.create_user(username="camp-athlete-coach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(
            owner=coach, name="Camp Editable Athlete", birth_year=2000, gender="X",
            year_planner_whereabouts_enabled=True,
        )
        other = Athlete.objects.create(owner=coach, name="Camp Other Athlete", birth_year=2000, gender="X")
        own_range = YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete, start_date=date(2026, 10, 7), end_date=date(2026, 10, 10),
            whereabouts_type="camp", note="Athlete Camp",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach, athlete=other, start_date=date(2026, 10, 7), end_date=date(2026, 10, 10),
            whereabouts_type="camp", note="Athlete Camp",
        )
        athlete_user = get_user_model().objects.create_user(username="Camp Editable Athlete", password="secret")
        self.client.force_login(athlete_user)

        detail = self.client.get("/planning/detailed-camps/camp/?camp=athlete+camp")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'name="arrival_date"')
        self.assertNotContains(detail, 'name="action" value="delete_participant"')

        saved = self.client.post("/planning/detailed-camps/camp/?camp=athlete+camp", {
            "participant_type": "Athlete", "participant_id": athlete.id,
            "arrival_date": "2026-10-08", "departure_date": "2026-10-11",
            "arrival_flight_number": "KL123", "arrival_flight_time": "10:25",
            "departure_flight_number": "KL321", "departure_flight_time": "18:45",
            "transport_airport_to_camp": "Rental in", "transport_camp_to_airport": "Rental out",
            "accommodation": "Hotel", "camp_comments": "Own camp note",
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json(), {"ok": True})
        own_range.refresh_from_db()
        self.assertEqual(own_range.start_date, date(2026, 10, 8))
        self.assertEqual(own_range.end_date, date(2026, 10, 11))
        self.assertEqual(own_range.arrival_flight_number, "KL123")
        self.assertEqual(own_range.transport_airport_to_camp, "Rental in")
        self.assertEqual(own_range.transport_camp_to_airport, "Rental out")
        self.assertEqual(own_range.camp_comments, "Own camp note")

        deleted = self.client.post("/planning/detailed-camps/camp/?camp=athlete+camp", {
            "action": "delete_participant", "participant_type": "Athlete", "participant_id": athlete.id,
        })
        self.assertEqual(deleted.status_code, 403)

    def test_create_camp_and_add_athletes_writes_year_planner_whereabouts(self):
        coach = get_user_model().objects.create_user(username="camp-create-coach", password="secret", is_staff=True)
        CoachSettings.objects.create(user=coach, detailed_camps_enabled=True)
        first = Athlete.objects.create(owner=coach, name="First Camp Athlete", birth_year=2000, gender="X")
        second = Athlete.objects.create(owner=coach, name="Second Camp Athlete", birth_year=2000, gender="X")
        self.client.force_login(coach)

        created = self.client.post("/planning/detailed-camps/", {
            "action": "create_camp",
            "name": "Training Camp",
            "start_date": "2026-10-07",
            "end_date": "2026-11-04",
            "athlete_ids": [str(first.id)],
        })
        self.assertRedirects(created, "/planning/detailed-camps/camp/?camp=training+camp")
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=first, note="Training Camp").exists())

        added = self.client.post("/planning/detailed-camps/camp/?camp=training+camp", {
            "action": "add_participants",
            "athlete_ids": [str(second.id)],
            "coach_ids": [str(coach.id)],
        })
        self.assertRedirects(added, "/planning/detailed-camps/camp/?camp=training+camp")
        second_range = YearPlannerWhereabout.objects.get(owner=coach, athlete=second, note="Training Camp")
        self.assertEqual(second_range.start_date, date(2026, 10, 7))
        self.assertEqual(second_range.end_date, date(2026, 11, 4))
        self.assertTrue(YearPlannerWhereabout.objects.filter(
            owner=coach,
            athlete__isnull=True,
            whereabouts_type="camp",
            note="Training Camp",
        ).exists())


class PolarPlanMismatchTests(TestCase):
    def test_v4_samples_are_normalized_for_matching(self):
        exercise = _polar_v4_normalize_exercise_samples({
            "distanceMeters": 1200,
            "durationMillis": 120000,
            "samples": {
                "samples": [
                    {"type": "SPEED", "intervalMillis": 1000, "values": [10, 12]},
                    {"type": "HEART_RATE", "intervalMillis": 1000, "values": [145, 150]},
                ],
            },
        })

        self.assertEqual([sample["sample_type"] for sample in exercise["samples"]], ["1", "0"])
        self.assertEqual(exercise["samples"][0]["recording_rate"], 1.0)
        activities = _polar_v4_sample_activities([{
            "identifier": {"id": "session-1"},
            "sport": "RUNNING",
            "exercises": [exercise],
        }])
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities[0]["distance_m"], 1200)
        self.assertEqual(activities[0]["duration_seconds"], 120)
        self.assertIn("samples", activities[0]["raw"])

    def test_v4_auto_laps_are_used_when_manual_laps_are_absent(self):
        session = {
            "id": "auto-session",
            "distanceMeters": 3200,
            "durationMillis": 1200000,
            "exercises": [{
                "laps": {
                    "autoLaps": [
                        {"distanceMeters": 1000, "durationMillis": 360000},
                        {"distanceMeters": 1000, "durationMillis": 370000},
                        {"distanceMeters": 1000, "durationMillis": 380000},
                    ]
                }
            }],
        }

        suggestion = _build_polar_v4_lap_suggestion("3km z2", [session])

        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion["mode"], "polar_v4_auto_laps")
        self.assertEqual(suggestion["lap_source"], "automatic")
        self.assertEqual(len(suggestion["splits"]), 3)
        self.assertEqual(suggestion["confidence"], 0.65)

    def test_type_a_recognises_timed_blocks_with_short_recoveries(self):
        description = type_a_description([
            {"distanceMeters": 1674.6, "durationMillis": 600282},
            {"distanceMeters": 147.2, "durationMillis": 90125},
            {"distanceMeters": 1803.2, "durationMillis": 600375},
            {"distanceMeters": 154.9, "durationMillis": 90000},
            {"distanceMeters": 2938.2, "durationMillis": 900501},
            {"distanceMeters": 168.3, "durationMillis": 90000},
        ])
        self.assertIn("Main: 10'", description)
        self.assertIn("10'", description)
        self.assertIn("15'", description)
        self.assertIn("recovery avg 90 s", description)

    def test_type_a_training_fields_strip_summary_only_text(self):
        fields = type_a_training_fields(
            "WU: 1650 m Z1 · Main: 10' Z1 (5:58/km) + 10' Z1 (5:33/km), recovery avg 90 s · CD: none"
        )
        self.assertEqual(fields["wu"], "1650 m Z1")
        self.assertEqual(fields["main"], "10' Z1 (5:58/km) + 10' Z1 (5:33/km)")
        self.assertEqual(fields["cd"], "")
        self.assertEqual(type_a_training_fields("Continuous run: 12.4 km Z1 (5:20/km)")["main"], "12.4 km Z1 (5:20/km)")

    def test_v4_manual_laps_remain_preferred_over_auto_laps(self):
        session = {
            "id": "mixed-session",
            "exercises": [{
                "laps": {
                    "laps": [{"distanceMeters": 400, "durationMillis": 90000}],
                    "autoLaps": [{"distanceMeters": 1000, "durationMillis": 360000}],
                }
            }],
        }

        suggestion = _build_polar_v4_lap_suggestion("400m z3", [session])

        self.assertEqual(suggestion["mode"], "polar_v4_laps")
        self.assertEqual(suggestion["lap_source"], "manual")
        self.assertEqual(len(suggestion["splits"]), 1)

    def test_planned_interval_structure_keeps_multiple_simple_repeat_blocks(self):
        structure = _planned_interval_structure("7*1000m z3 // 3*500m z3")

        self.assertEqual(structure["pattern_type"], "distance")
        self.assertEqual(structure["reps_total"], 10)
        self.assertEqual(structure["pattern_m"], ([1000] * 7) + ([500] * 3))
        self.assertEqual(structure["core_distance_m"], 8500)

    def test_planned_pause_duration_uses_ten_minute_cutoff_and_meter_pause_is_not_time(self):
        self.assertEqual(_planned_interval_structure("3*1000m z2 p1")["pause_s"], 60)
        self.assertEqual(_planned_interval_structure("3*1000m z2 p=11")["pause_s"], 11)
        self.assertEqual(_planned_interval_structure("3*1000m z2 p=50m")["pause_s"], 0)

    def test_planned_interval_structure_accepts_extra_repeat_asterisk(self):
        structure = _planned_interval_structure("7*1000m z3 // 3**500m z3")

        self.assertEqual(structure["reps_total"], 10)
        self.assertEqual(structure["pattern_m"], ([1000] * 7) + ([500] * 3))

    def test_planned_interval_structure_keeps_bookends_around_multiple_repeat_blocks(self):
        structure = _planned_interval_structure("2000m z1 // 7*1000m z3 // 3*500m z3 // 1000m z1")

        self.assertEqual(structure["pattern_m"], ([1000] * 7) + ([500] * 3))
        self.assertEqual(structure["lead_in_m"], 2000)
        self.assertEqual(structure["lead_out_m"], 1000)

    def test_polar_registration_created_status_is_success(self):
        user = get_user_model().objects.create_user(username="polar-user", password="secret")
        self.client.force_login(user)

        responses = [
            (200, {
                "access_token": "token",
                "x_user_id": "12345",
                "token_type": "bearer",
                "expires_in": 3600,
                "scope": "accesslink.read_all",
            }),
            (201, {"user-id": 12345, "member-id": f"mila-user-{user.id}"}),
        ]

        session = self.client.session
        session["polar_oauth_state"] = "state-1"
        session.save()

        with patch.dict(os.environ, {
            "POLAR_CLIENT_ID": "client",
            "POLAR_CLIENT_SECRET": "secret",
            "POLAR_REDIRECT_URI": "http://testserver/integrations/polar/callback/",
        }):
            with patch("core.views.coach._polar_json_request", side_effect=responses):
                response = self.client.get("/integrations/polar/callback/?code=test-code&state=state-1")

        self.assertEqual(response.status_code, 302)
        self.assertIn("connected=1", response["Location"])
        connection = PolarConnection.objects.get(user=user)
        self.assertEqual(connection.status, PolarConnection.STATUS_CONNECTED)
        self.assertEqual(connection.last_error, "")
        self.assertNotIn("access_token", connection.raw_token_response)

    def test_running_plan_ignores_cycling_activity_on_same_day(self):
        activities = [
            {"id": "run", "sport": "RUNNING"},
            {"id": "ride", "sport": "CYCLING"},
        ]
        self.assertEqual(
            [item["id"] for item in _watch_activities_for_plan("6*200m z4", activities)],
            ["run"],
        )

    def test_explicit_cycling_plan_selects_cycling_activity(self):
        activities = [
            {"id": "run", "sport": "RUNNING"},
            {"id": "ride", "sport": "CYCLING"},
        ]
        self.assertEqual(
            [item["id"] for item in _watch_activities_for_plan("45 min cycling z2", activities)],
            ["ride"],
        )

    def test_v4_laps_are_also_filtered_by_planned_sport(self):
        sessions = [
            {"id": "run", "sport": "RUNNING"},
            {"id": "ride", "sport": "CYCLING"},
        ]
        self.assertEqual(
            [item["id"] for item in _watch_v4_sessions_for_plan("8*400m", sessions)],
            ["run"],
        )

    def test_clear_structured_mismatch_is_flagged(self):
        self.assertTrue(_watch_plan_is_clear_mismatch(
            "12*400m t3",
            [{"distance_m": 5000}],
            {"mode": "structured_unmatched", "confidence": 0.2, "splits": []},
        ))

    def test_small_distance_difference_is_not_flagged(self):
        self.assertFalse(_watch_plan_is_clear_mismatch(
            "5km z2",
            [{"distance_m": 5100}],
            {"mode": "distance", "confidence": 0.8, "splits": []},
        ))

    def test_alternative_can_use_activity_total_as_safe_fallback(self):
        suggestion = _build_alternative_watch_suggestion([{
            "id": "polar-1", "distance_m": 5000, "duration_seconds": 1500, "raw": {},
        }])

        self.assertEqual(suggestion["mode"], "alternative_reconstruction")
        self.assertEqual(suggestion["activity_id"], "polar-1")
        self.assertEqual(suggestion["splits"][0]["label"], "Continuous block")
        self.assertEqual(suggestion["confidence"], 0.35)

    def test_automatic_kilometre_splits_are_not_treated_as_workout_blocks(self):
        suggestion = _build_alternative_watch_suggestion([{
            "id": "polar-2",
            "distance_m": 14800,
            "duration_seconds": 5757,
            "raw": {
                "distance": 14800,
                "duration": "PT1H35M57S",
                "samples": [{"sample_type": "10", "recording_rate": 1, "data": "0,1000,2000"}],
            },
        }])

        self.assertEqual(len(suggestion["splits"]), 1)
        self.assertEqual(suggestion["splits"][0]["label"], "Continuous block")
        self.assertIn("no reliable lap structure", suggestion["summary"])

    def test_repeating_short_accelerations_are_detected_from_speed_curve(self):
        speeds = []
        for _repeat in range(5):
            speeds.extend([10.0] * 45)
            speeds.extend([16.0] * 25)
        speeds.extend([10.0] * 60)
        suggestion = _build_alternative_watch_suggestion([{
            "id": "fartlek-1",
            "distance_m": 1450,
            "duration_seconds": len(speeds),
            "raw": {
                "distance": 1450,
                "duration": f"PT{len(speeds)}S",
                "samples": [{"sample_type": "1", "recording_rate": 1, "data": speeds}],
            },
        }])

        self.assertEqual(suggestion["mode"], "alternative_pace_pattern")
        self.assertEqual(len(suggestion["splits"]), 5)
        self.assertIn("5 sustained faster sections", suggestion["summary"])

    def test_irregular_pace_changes_do_not_become_a_fake_interval_plan(self):
        speeds = [10.0] * 60
        for fast_seconds, easy_seconds in [(13, 40), (25, 70), (82, 25), (18, 95), (140, 35)]:
            speeds.extend([16.0] * fast_seconds)
            speeds.extend([10.0] * easy_seconds)
        suggestion = _build_alternative_watch_suggestion([{
            "id": "variable-run",
            "distance_m": 4200,
            "duration_seconds": len(speeds),
            "raw": {
                "distance": 4200,
                "duration": f"PT{len(speeds)}S",
                "samples": [{"sample_type": "1", "recording_rate": 1, "data": speeds}],
            },
        }])

        self.assertEqual(suggestion["mode"], "alternative_reconstruction")
        self.assertEqual(len(suggestion["splits"]), 1)
        self.assertIn("no reliable lap structure", suggestion["summary"])

    def test_ayc_suggest_input_shows_placeholder_without_watch_fetch(self):
        source = get_template("core/athlete_year_calendar.html").template.source
        self.assertIn('id="suggestInputBtn"', source)
        self.assertIn('>Polar A<', source)
        self.assertIn('>Polar B<', source)
        self.assertIn('>Garmin E<', source)
        self.assertIn('id="suggestInputPlaceholder"', source)
        self.assertIn('id="suggestInputPlaceholderClose"', source)
        self.assertIn('id="suggestInputPlaceholderBody"', source)
        self.assertIn('headers.push(useEndHr ? "HR last 10%" : "Last 15s HR")', source)
        self.assertIn('row.average_hr_last_15', source)
        self.assertIn('tableScroller.className = "table-responsive"', source)
        self.assertIn('model === "B" || model === "C"', source)
        self.assertIn('suggestInputBtnE").addEventListener("click", function() { showWatchModel("E")', source)
        self.assertIn("/integrations/polar/type-a-ayc/", source)
        self.assertNotIn("Suggest alternative plan", source)
        self.assertIn('id="aypWatchResultSection"', source)
        self.assertIn('id="deleteWatchInputBtn"', source)

    def test_planner_whereabout_dots_include_overlapping_types(self):
        coach = get_user_model().objects.create_user(
            username="whereabout-dot-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Whereabout Dot Athlete", birth_year=2000, gender="X"
        )
        YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete, start_date=date(2026, 10, 7), end_date=date(2026, 10, 9),
            whereabouts_type="camp", note="Camp",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete, start_date=date(2026, 10, 8), end_date=date(2026, 10, 8),
            whereabouts_type="travel", note="Travel",
        )
        dots = _whereabout_dots(coach, [athlete.id], date(2026, 10, 7), date(2026, 10, 10))
        self.assertEqual([item["type"] for item in dots[(athlete.id, date(2026, 10, 8))]], ["camp", "travel"])
        self.assertEqual([item["type"] for item in dots[(athlete.id, date(2026, 10, 7))]], ["camp"])

    def test_planner_whereabout_dots_do_not_leak_between_athletes_or_scopes(self):
        coach = get_user_model().objects.create_user(
            username="whereabout-isolation-coach", password="secret", is_staff=True
        )
        robin = Athlete.objects.create(owner=coach, name="Robin", birth_year=2000, gender="X")
        sara = Athlete.objects.create(owner=coach, name="Sara", birth_year=2000, gender="X")
        day = date(2026, 10, 27)
        YearPlannerWhereabout.objects.create(
            owner=coach, athlete=sara, start_date=day, end_date=day,
            whereabouts_type="camp", note="Sara camp",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach, start_date=day, end_date=day,
            whereabouts_type="travel", note="Coach travel",
        )

        robin_dots = _whereabout_dots(coach, [robin.id], day, day + timedelta(days=1))
        both_dots = _whereabout_dots(coach, [robin.id, sara.id], day, day + timedelta(days=1))

        self.assertNotIn((robin.id, day), robin_dots)
        self.assertNotIn((robin.id, day), both_dots)
        self.assertEqual([item["type"] for item in both_dots[(sara.id, day)]], ["camp"])

        self.client.force_login(coach)
        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={robin.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["whereabouts"], [])

        ayc_page = self.client.get(f"/athlete/year/?year={day.year}&athlete={robin.id}&hide=none")
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(ayc_cell["whereabouts"], [])

    def test_ayc_type_a_endpoint_returns_polar_integration_output(self):
        coach = get_user_model().objects.create_user(
            username="Wilbert van Vliet", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Wilbert van Vliet", birth_year=1980, gender="M")
        PolarConnection.objects.create(user=coach, member_id="type-a-ayc-member", v4_access_token="token")
        self.client.force_login(coach)
        session = {
            "startTime": "2026-10-22T10:00:00",
            "distanceMeters": 3800,
            "durationMillis": 1200000,
            "exercises": [{
                "distanceMeters": 3800,
                "durationMillis": 1200000,
                "sport": {"id": "1"},
                "laps": {"laps": [{"distanceMeters": 3800, "durationMillis": 1200000}]},
            }],
        }
        with patch("core.views.coach._polar_v4_sessions_for_day", return_value=([session], "")):
            response = self.client.get(
                f"/integrations/polar/type-a-ayc/?athlete={athlete.id}&date=2026-10-22"
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["results"][0]["parts"][0]["description_label"], "Generated description")

    def test_ayc_watch_c_uses_only_selected_athletes_saved_garmin_laps(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Garmin Athlete", birth_year=1980, gender="M")
        other = Athlete.objects.create(owner=coach, name="Other Garmin Athlete", birth_year=1981, gender="M")
        activity_date = date(2026, 10, 22)
        activity_start = timezone.make_aware(datetime.combine(activity_date, time(9)))
        parsed_data = {
            "session": {"total_distance": 3000, "total_elapsed_time": 1200},
            "total_distance_m": 3000,
            "total_elapsed_s": 1200,
            "laps": [
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 150,
                 "start_time": "2026-10-22T08:00:00+00:00"},
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 151},
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 152},
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 153},
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 154},
                {"distance": 500, "elapsed_time": 200, "avg_heart_rate": 155},
            ],
        }
        GarminActivity.objects.create(
            athlete=athlete, activity_start=activity_start, original_filename="athlete.fit",
            file_hash="a" * 64, raw_file=b"fit", parsed_data=parsed_data,
        )
        GarminActivity.objects.create(
            athlete=other, activity_start=activity_start, original_filename="other.fit",
            file_hash="b" * 64, raw_file=b"fit", parsed_data=parsed_data,
        )
        self.client.force_login(coach)
        mock_results = [{"parts": [{"watch_loads": []}]}]
        with (
            patch("core.views.coach.fit_bytes_from_upload", return_value=("athlete.fit", b"fit")),
            patch("core.views.coach.parse_fit", return_value={"heart_rate_samples": [
                {"timestamp": "2026-10-22T08:00:01+00:00", "heart_rate": 140},
                {"timestamp": "2026-10-22T08:00:05+00:00", "heart_rate": 155},
                {"timestamp": "2026-10-22T08:00:10+00:00", "heart_rate": 160},
            ]}) as parse_fit,
            patch("core.views.polar_raw.translate_model_b", return_value=mock_results) as translate,
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["model"], "C")
        parse_fit.assert_called_once()
        self.assertEqual(len(translate.call_args.args[0]), 1)
        self.assertEqual(translate.call_args.args[0][0]["name"], "athlete.fit")
        laps = translate.call_args.args[0][0]["laps"]["laps"]
        self.assertEqual(len(laps), 6)
        self.assertEqual(laps[0]["distanceMeters"], 500)
        self.assertEqual(laps[0]["durationMillis"], 200000)
        self.assertEqual(laps[0]["heartRate"], 150)
        self.assertEqual(laps[0]["heartRateSamples"], [
            {"timeMillis": 1000, "heartRate": 140},
            {"timeMillis": 5000, "heartRate": 155},
            {"timeMillis": 10000, "heartRate": 160},
        ])
        self.assertEqual(len(response.json()["results"][0]["parts"][0]["watch_loads"]), 6)

    def test_ayc_watch_c_maps_record_hr_when_fit_laps_omit_start_time(self):
        from core.models import GarminActivity
        from core.views.polar_raw import lap_rows

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-hr-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Garmin HR Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 22)
        activity_start = timezone.make_aware(datetime.combine(activity_date, time(9)))
        GarminActivity.objects.create(
            athlete=athlete, activity_start=activity_start, original_filename="no-lap-start.fit",
            file_hash="c" * 64, raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 400, "total_elapsed_time": 20},
                "laps": [{"distance": 400, "elapsed_time": 20, "avg_heart_rate": 125}],
            },
        )
        samples = [
            {"timestamp": (activity_start + timedelta(seconds=second)).isoformat(), "heart_rate": bpm}
            for second, bpm in ((0, 100), (5, 110), (10, 120), (15, 130), (20, 140))
        ]
        self.client.force_login(coach)
        with (
            patch("core.views.coach.fit_bytes_from_upload", return_value=("no-lap-start.fit", b"fit")),
            patch("core.views.coach.parse_fit", return_value={"heart_rate_samples": samples}),
            patch("core.views.polar_raw.translate_model_b", return_value=[{"parts": [{"watch_loads": []}]}]) as translate,
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        laps = translate.call_args.args[0][0]["laps"]["laps"]
        row = lap_rows(laps)[0]
        self.assertEqual(row["average_hr"], "115")
        self.assertEqual(row["average_hr_last_15"], "120")

    def test_ayc_watch_c_rejects_garmin_files_for_unavailable_athletes(self):
        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-access", password="secret", is_staff=True
        )
        other_coach = get_user_model().objects.create_user(
            username="garmin-watch-c-other", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=other_coach, name="Private Athlete", birth_year=1980, gender="M")
        self.client.force_login(coach)
        response = self.client.get(
            f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date=2026-10-22"
        )
        self.assertEqual(response.status_code, 404)

    def test_ayc_watch_c_does_not_save_warmup_loads_when_model_b_says_none(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-no-wu", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="No Warmup Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 22)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(9))),
            original_filename="no-warmup.fit",
            file_hash="c" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 2000, "total_elapsed_time": 900},
                "laps": [{"distance": 1000, "elapsed_time": 500}, {"distance": 1000, "elapsed_time": 400}],
            },
        )
        self.client.force_login(coach)
        translated = [{"parts": [{"training_fields": {"wu": "", "main": "2x1000m Z2", "cd": ""}}]}]
        inferred_loads = [
            {"segment": "WU", "zone": "1", "meters": 1000, "seconds": 500},
            {"segment": "CORE", "zone": "2", "meters": 1000, "seconds": 400},
        ]
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=inferred_loads),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        saved_loads = response.json()["results"][0]["parts"][0]["watch_loads"]
        self.assertEqual([load["segment"] for load in saved_loads], ["CORE", "CORE"])

    def test_ayc_watch_c_merges_same_distance_zone_change_into_one_series(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-one-series", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="One Series Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 13)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(19))),
            original_filename="one-series.fit",
            file_hash="d" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 7100, "total_elapsed_time": 2500},
                "laps": [{"distance": 1000, "elapsed_time": 250} for _ in range(12)],
            },
        )
        self.client.force_login(coach)
        old_main = "3×1000 m Z2 (4:20) p20 + 1000 m Z3 (4:09) p30 + 1000 m Z3 (3:49) p10"
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: 1700 m Z1",
            "training_fields": {"wu": "", "main": old_main, "cd": "1700 m Z1"},
        }]}]
        laps = [
            {"segment": "CORE", "zone": "2", "distance_m": 1010, "seconds": 268.155},
            {"segment": "CORE", "zone": "1", "distance_m": 20, "seconds": 119.124},
            {"segment": "CORE", "zone": "2", "distance_m": 1000, "seconds": 260.334},
            {"segment": "CORE", "zone": "1", "distance_m": 40, "seconds": 119.8},
            {"segment": "CORE", "zone": "2", "distance_m": 1000, "seconds": 256.66},
            {"segment": "CORE", "zone": "1", "distance_m": 20, "seconds": 130.693},
            {"segment": "CORE", "zone": "3", "distance_m": 990, "seconds": 246.038},
            {"segment": "CORE", "zone": "1", "distance_m": 30, "seconds": 141.142},
            {"segment": "CORE", "zone": "3", "distance_m": 1000, "seconds": 229.244},
            {"segment": "CORE", "zone": "1", "distance_m": 290, "seconds": 141.277},
            {"segment": "CD", "zone": "1", "distance_m": 1600, "seconds": 497.159},
            {"segment": "CD", "zone": "1", "distance_m": 100, "seconds": 134.201},
        ]
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=laps),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        self.assertEqual(part["training_fields"]["main"], "5×1000 m Z2>Z3 (4:12)")
        self.assertEqual(part["description"], "WU: none · Main: 5×1000 m Z2>Z3 (4:12) · CD: 1700 m Z1")

    def test_ayc_watch_c_combines_uninterrupted_half_laps_into_reps(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-half-laps", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Half Lap Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 27)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(19))),
            original_filename="half-laps.fit",
            file_hash="g" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 14000, "total_elapsed_time": 3000},
                "laps": [{"distance": 500, "elapsed_time": 100} for _ in range(24)],
            },
        )
        self.client.force_login(coach)
        old_main = "24×500 m Z2>Z3 (3:14)"
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: none",
            "training_fields": {"wu": "", "main": old_main, "cd": ""},
        }]}]
        laps = []
        for _ in range(12):
            # Match type_a_watch_loads() output: ordered rows with `meters`,
            # but no explicit lap index. Pace-zone labels around a boundary
            # may disagree with Model B, including on a work lap or recovery.
            work_zone = "1" if not laps else "2"
            laps.append({
                "segment": "CORE", "zone": work_zone, "meters": 504, "seconds": 99,
            })
            laps.append({"segment": "CORE", "zone": "3", "meters": 510, "seconds": 99})
            laps.append({"segment": "CORE", "zone": "2", "meters": 200, "seconds": 80})
        recorded_meters = sum(load["meters"] for load in laps)
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=laps),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )

        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        self.assertEqual(part["training_fields"]["main"], "12×1000 m Z2>Z3 (3:15) p80")
        self.assertEqual(part["description"], "WU: none · Main: 12×1000 m Z2>Z3 (3:15) p80 · CD: none")
        self.assertEqual(sum(load.get("meters", load.get("distance_m")) for load in part["watch_loads"]), recorded_meters)

    def test_ayc_watch_c_combines_realistic_coros_half_laps_without_zone_labels(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-coros-half-laps", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Coros Half Lap Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 27)
        distances = [
            79.33, 157.24, 66.29,
            503.76, 511.88, 210.61,
            508.70, 511.55, 197.56,
            508.20, 510.33, 196.24,
            508.49, 511.08, 216.19,
            507.34, 510.33, 198.32,
            505.12, 515.80, 198.06,
            513.72, 509.24, 203.01,
            510.51, 509.99, 250.81,
            503.36, 508.46, 194.50,
            511.67, 504.06, 200.15,
            509.53, 505.20, 198.02,
            504.80, 504.96, 60.66,
        ]
        elapsed = [
            66.4, 88.44, 98.1,
            99.65, 99.67, 80.33,
            101.23, 97.47, 85.72,
            102.07, 97.73, 88.19,
            98.94, 97.87, 225.73,
            99.29, 95.97, 82.72,
            98.52, 99.10, 95.74,
            100.10, 97.80, 96.01,
            98.80, 97.90, 221.73,
            99.20, 97.60, 85.80,
            98.10, 97.20, 96.63,
            99.00, 96.80, 87.98,
            98.70, 97.30, 60.0,
        ]
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(10))),
            original_filename="coros-half-laps.fit",
            file_hash="h" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": sum(distances), "total_elapsed_time": sum(elapsed)},
                "laps": [
                    {"distance": distance_m, "elapsed_time": seconds}
                    for distance_m, seconds in zip(distances, elapsed)
                ],
            },
        )
        self.client.force_login(coach)
        old_main = "8×500 m Z2>Z3 (3:19) p85 + 4×500 m Z2>Z3 (3:16) p83 + 4×500 m Z2>Z3 (3:16) p96 + 4×500 m Z2 (3:18) p86 + 4×500 m Z2 (3:17) p88"
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: none",
            "training_fields": {"wu": "", "main": old_main, "cd": ""},
        }]}]
        all_zone_one_loads = [
            {"segment": "CORE", "zone": "1", "meters": distance_m, "seconds": seconds}
            for distance_m, seconds in zip(distances, elapsed)
        ]
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=all_zone_one_loads),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )

        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        self.assertTrue(part["training_fields"]["main"].startswith("12×1000 m Z2>Z3"))
        self.assertIn("Main: 12×1000 m Z2>Z3", part["description"])

    def test_ayc_watch_c_does_not_combine_half_laps_without_recovery_pattern(self):
        from core.views.coach import _watch_c_merge_same_distance_sequence

        continuous_laps = [
            {"index": index, "segment": "CORE", "zone": str(2 + index % 2), "distance_m": 500, "seconds": 100}
            for index in range(1, 13)
        ]
        self.assertEqual(
            _watch_c_merge_same_distance_sequence("12×500 m Z2>Z3", continuous_laps),
            "",
        )

    def test_ayc_watch_c_merges_half_laps_from_display_rows(self):
        from core.views.coach import _watch_c_merge_half_laps_from_raw

        display_rows = []
        for repetition in range(12):
            display_rows.extend([
                {"distance": "503.76", "duration": "00:01:39.650"},
                {"distance": "511.88", "duration": "00:01:39.670"},
            ])
            if repetition < 11:
                display_rows.append({"distance": "210.61", "duration": "00:01:20.330"})

        result = _watch_c_merge_half_laps_from_raw(
            "24×500 m Z2>Z3 (3:14)", display_rows
        )

        self.assertTrue(result.startswith("12×1000 m Z2>Z3"))

    def test_ayc_watch_c_route_falls_back_to_display_rows(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-display-fallback", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Display Fallback Athlete", birth_year=1980, gender="M"
        )
        activity_date = date(2026, 10, 27)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(10))),
            original_filename="coros-display-fallback.fit",
            file_hash="j" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 12000, "total_elapsed_time": 3600},
                "laps": [{"distance": 12000, "elapsed_time": 3600}],
            },
        )
        display_rows = []
        for repetition in range(12):
            display_rows.extend([
                {"distance": "503.76", "duration": "00:01:39.650"},
                {"distance": "511.88", "duration": "00:01:39.670"},
            ])
            if repetition < 11:
                display_rows.append({"distance": "210.61", "duration": "00:01:20.330"})
        old_main = "24×500 m Z2>Z3 (3:14)"
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: none",
            "training_fields": {"wu": "", "main": old_main, "cd": ""},
            "manual": display_rows,
        }]}]
        self.client.force_login(coach)

        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=[]),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )

        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        self.assertTrue(part["training_fields"]["main"].startswith("12×1000 m Z2>Z3"))

    def test_ayc_watch_c_orders_main_segments_chronologically_from_laps(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-chronology", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="Chronology Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 29)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(19))),
            original_filename="chronology.fit",
            file_hash="e" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 7100, "total_elapsed_time": 2500},
                "laps": [{"distance": 1000, "elapsed_time": 250} for _ in range(8)],
            },
        )
        self.client.force_login(coach)
        old_main = "950 m Z4 (3:47) p280 + 800 m Z5 (3:12) + 1200 m Z2 (4:30) p50"
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: 1700 m Z1",
            "training_fields": {"wu": "", "main": old_main, "cd": "1700 m Z1"},
        }]}]
        laps = [
            {"segment": "CORE", "zone": "2", "meters": 1210, "seconds": 268.155},
            {"segment": "CORE", "zone": "1", "meters": 20, "seconds": 119.124},
            {"segment": "CORE", "zone": "2", "meters": 1200, "seconds": 323.779},
            {"segment": "CORE", "zone": "1", "meters": 50, "seconds": 280.972},
            {"segment": "CORE", "zone": "4", "meters": 970, "seconds": 219.945},
            {"segment": "CORE", "zone": "1", "meters": 1130, "seconds": 430.593},
            {"segment": "CORE", "zone": "1", "meters": 40, "seconds": 326.383},
            {"segment": "CORE", "zone": "5", "meters": 800, "seconds": 153.32},
            {"segment": "CORE", "zone": "1", "meters": 50, "seconds": 277.232},
            {"segment": "CD", "zone": "1", "meters": 1600, "seconds": 492.393},
        ]
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=laps),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        expected_main = "2×1200 m Z2 (4:30) p50 + 950 m Z4 (3:47) p280 + 800 m Z5 (3:12)"
        self.assertEqual(part["training_fields"]["main"], expected_main)
        self.assertEqual(part["description"], f"WU: none · Main: {expected_main} · CD: 1700 m Z1")

    def test_ayc_watch_c_restores_first_rep_zone_range_and_removes_cd_overlap(self):
        from core.models import GarminActivity

        coach = get_user_model().objects.create_user(
            username="garmin-watch-c-first-rep", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=coach, name="First Rep Athlete", birth_year=1980, gender="M")
        activity_date = date(2026, 10, 20)
        GarminActivity.objects.create(
            athlete=athlete,
            activity_start=timezone.make_aware(datetime.combine(activity_date, time(19))),
            original_filename="first-rep.fit",
            file_hash="f" * 64,
            raw_file=b"fit",
            parsed_data={
                "session": {"total_distance": 7050, "total_elapsed_time": 2700},
                "laps": [{"distance": 1200, "elapsed_time": 270} for _ in range(8)],
            },
        )
        self.client.force_login(coach)
        old_main = (
            "3×1200 m Z2 (4:10) p30 + 150 m Z5 (2:45) + "
            "150 m Z5 (2:52) + 1600 m Z1 (5:33)"
        )
        translated = [{"parts": [{
            "description": f"WU: none · Main: {old_main} · CD: 1700 m Z1",
            "training_fields": {"wu": "", "main": old_main, "cd": "1700 m Z1"},
        }]}]
        laps = [
            {"segment": "CORE", "zone": "2", "meters": 1190, "seconds": 278.387},
            {"segment": "CORE", "zone": "1", "meters": 30, "seconds": 119.931},
            {"segment": "CORE", "zone": "2", "meters": 1200, "seconds": 299.869},
            {"segment": "CORE", "zone": "1", "meters": 30, "seconds": 133.768},
            {"segment": "CORE", "zone": "2", "meters": 1200, "seconds": 306.788},
            {"segment": "CORE", "zone": "1", "meters": 30, "seconds": 119.922},
            {"segment": "CORE", "zone": "3", "meters": 1200, "seconds": 273.342},
            {"segment": "CORE", "zone": "1", "meters": 30, "seconds": 197.906},
            {"segment": "CORE", "zone": "5", "meters": 160, "seconds": 26.455},
            {"segment": "CORE", "zone": "1", "meters": 100, "seconds": 124.873},
            {"segment": "CORE", "zone": "5", "meters": 150, "seconds": 25.760},
            {"segment": "CORE", "zone": "1", "meters": 30, "seconds": 112.735},
            {"segment": "CD", "zone": "1", "meters": 1600, "seconds": 532.270},
            {"segment": "CD", "zone": "1", "meters": 100, "seconds": 100.654},
        ]
        with (
            patch("core.views.polar_raw.translate_model_b", return_value=translated),
            patch("core.views.polar_raw.type_a_watch_loads", return_value=laps),
        ):
            response = self.client.get(
                f"/integrations/garmin/type-c-ayc/?athlete={athlete.id}&date={activity_date.isoformat()}"
            )
        self.assertEqual(response.status_code, 200)
        part = response.json()["results"][0]["parts"][0]
        main = part["training_fields"]["main"]
        self.assertTrue(main.startswith("4×1200 m Z2>Z3"), main)
        self.assertIn("2×150 m Z5 (2:48)", main)
        self.assertNotIn("150 m Z5 (2:45)", main)
        self.assertNotIn("150 m Z5 (2:52)", main)
        self.assertNotIn("1600 m Z1", main)
        self.assertEqual(part["description"], f"WU: none · Main: {main} · CD: 1700 m Z1")


class TrainerPlanningListTests(TestCase):
    def test_plan_name_shows_owner_name_in_small_muted_text(self):
        coach = get_user_model().objects.create_user(
            username="planowner",
            password="secret",
            first_name="Mila",
            last_name="Coach",
            is_staff=True,
        )
        TrainingPlan.objects.create(
            owner=coach,
            name="Middle distance",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        self.client.force_login(coach)

        response = self.client.get("/planning/trainer/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Middle distance")
        self.assertContains(
            response,
            '<th>Coach</th>',
            html=False,
        )
        self.assertContains(
            response,
            '<td class="text-start">',
            html=False,
        )
        self.assertContains(
            response,
            '<small class="text-muted trainer-plan-owner">Mila Coach</small>',
            html=False,
        )

    def test_trainer_planner_shows_x_and_can_delete_training(self):
        coach = get_user_model().objects.create_user(
            username="trainer-delete-coach",
            password="secret",
            is_staff=True,
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Delete training plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        training_day = date(2026, 9, 28)
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=None,
            date=training_day,
            slot_index=1,
        )
        TrainingSegment.objects.create(slot=slot, type="CORE", text="40' z1", order=1)
        self.client.force_login(coach)

        detail = self.client.get(
            f"/planning/trainer/{plan.id}/?date={training_day:%Y-%m-%d}&weeks=1"
        )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "data-trainer-delete-btn", html=False)
        self.assertContains(detail, "Delete training")
        self.assertContains(detail, "cleanupTrainerModalBackdrop", html=False)
        self.assertContains(detail, 'document.body.classList.remove("modal-open")', html=False)

        delete_response = self.client.post(
            f"/slot-modal/{training_day:%Y/%m/%d}/1/?plan={plan.id}",
            {"action": "delete"},
        )
        self.assertEqual(delete_response.status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(id=slot.id).exists())



class YearPlannerTests(TestCase):
    def test_basis_periodisation_resize_has_no_nullable_athlete_lock_join(self):
        import json
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        coach, athlete = self._coach_and_athlete()
        plan = TrainingPlan.objects.create(owner=coach, name="Basis resize", plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        scope = f"basis-plan-{plan.id}"
        cell = {"scope":scope, "date":"2026-10-01", "training":"aerobe"}
        self.assertEqual(self.client.post("/planning/year/entry/", json.dumps(cell), content_type="application/json").status_code, 200)
        payload = {"scope":scope, "training":"aerobe", "source_start":"2026-10-01", "source_end":"2026-10-01", "start":"2026-10-01", "end":"2026-10-08"}
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        reads = [q["sql"] for q in queries if q["sql"].lstrip().upper().startswith("SELECT") and '"core_yearplannerentry"' in q["sql"]]
        self.assertTrue(reads)
        self.assertTrue(all('JOIN "core_athlete"' not in sql for sql in reads))
        entries = YearPlannerEntry.objects.filter(basis_plan=plan)
        self.assertEqual(entries.count(), 8)
        self.assertFalse(entries.exclude(athlete=None, training_type="aerobe").exists())
        self.assertFalse(YearPlannerEntry.objects.filter(athlete=athlete).exists())
        payload.update(source_end="2026-10-08", end="2026-10-03")
        self.assertEqual(self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json").status_code, 200)
        self.assertEqual(entries.count(), 3)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post("/planning/year/training/batch/", json.dumps({"cells":[dict(cell, date="2026-10-02", training="specific")]}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        reads = [q["sql"] for q in queries if q["sql"].lstrip().upper().startswith("SELECT") and '"core_yearplannerentry"' in q["sql"]]
        self.assertTrue(reads)
        self.assertTrue(all('JOIN "core_athlete"' not in sql for sql in reads))

    def test_racing_periodisation_saves_copies_and_resizes(self):
        import json
        coach, athlete = self._coach_and_athlete()
        cell = {"scope": f"athlete-{athlete.id}", "date": "2026-10-01", "training": "racing"}
        self.assertEqual(self.client.post("/planning/year/entry/", json.dumps(cell), content_type="application/json").status_code, 200)
        cell["date"] = "2026-10-02"
        self.assertEqual(self.client.post("/planning/year/training/batch/", json.dumps({"cells": [cell]}), content_type="application/json").status_code, 200)
        resize = {"scope": cell["scope"], "training": "racing", "source_start": "2026-10-01", "source_end": "2026-10-02", "start": "2026-10-01", "end": "2026-10-03"}
        self.assertEqual(self.client.post("/planning/year/training/resize/", json.dumps(resize), content_type="application/json").status_code, 200)
        self.assertEqual(YearPlannerEntry.objects.filter(athlete=athlete, training_type="racing").count(), 3)
        page = self.client.get(f"/planning/year/?year=2026&period=season&athletes={athlete.id}")
        self.assertContains(page, 'value="racing"')
        self.assertContains(page, 'year-training-racing text-dark">Racing')
        self.assertContains(page, '#4a90d9')

    def test_full_year_periodisation_paste_is_saved_in_one_batch_and_preserves_races(self):
        import json
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        coach, athlete = self._coach_and_athlete()
        start = date(2026, 10, 1)
        race = RaceEvent.objects.create(owner=coach, name="Batch protected race", date="2026-12-31", end_date="2027-01-02")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)
        cells = [{"scope": f"athlete-{athlete.id}", "date": (start + timedelta(days=i)).isoformat(), "training": "aerobe"} for i in range(365)]
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post("/planning/year/training/batch/", json.dumps({"cells": cells}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(queries), 40)
        self.assertEqual(YearPlannerEntry.objects.filter(athlete=athlete, training_type="aerobe").count(), 362)
        self.assertTrue(YearPlannerEntry.objects.filter(athlete=athlete, date=date(2027, 9, 30)).exists())
        for cell in cells:
            cell["training"] = "specific" if cell["date"] < "2027-04-01" else ""
        response = self.client.post("/planning/year/training/batch/", json.dumps({"cells": cells}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(YearPlannerEntry.objects.filter(athlete=athlete, date__gte=date(2027, 4, 1)).exists())
        self.assertFalse(YearPlannerEntry.objects.filter(athlete=athlete).exclude(training_type="specific").exists())

    def test_periodisation_batch_is_atomic_and_rejects_inaccessible_targets(self):
        import json
        from unittest.mock import patch
        coach, athlete = self._coach_and_athlete()
        existing = YearPlannerEntry.objects.create(owner=coach, athlete=athlete, date=date(2026, 10, 1), training_type="aerobe")
        cells = [{"scope": f"athlete-{athlete.id}", "date": "2026-10-01", "training": ""}, {"scope": f"athlete-{athlete.id}", "date": "2026-10-02", "training": "specific"}]
        with patch.object(YearPlannerEntry.objects, "bulk_create", side_effect=RuntimeError("Simulated write failure")):
            with self.assertRaises(RuntimeError):
                self.client.post("/planning/year/training/batch/", json.dumps({"cells": cells}), content_type="application/json")
        existing.refresh_from_db()
        self.assertEqual(existing.training_type, "aerobe")
        self.assertEqual(YearPlannerEntry.objects.filter(athlete=athlete).count(), 1)
        other = get_user_model().objects.create_user(username="batchother", is_staff=True)
        foreign = Athlete.objects.create(owner=other, name="Private batch athlete", birth_year=2000, gender="X")
        cells[1]["scope"] = f"athlete-{foreign.id}"
        response = self.client.post("/planning/year/training/batch/", json.dumps({"cells": cells}), content_type="application/json")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(YearPlannerEntry.objects.filter(id=existing.id).exists())

    def test_season_runs_from_october_through_september(self):
        self._coach_and_athlete()
        for year in (2026, 2027):
            page = self.client.get(f"/planning/year/?year={year}&period=season")
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.context["days"][0], date(year, 10, 1))
            self.assertEqual(page.context["days"][-1], date(year + 1, 9, 30))
            self.assertEqual(page.context["period_label"], f"{year}/{str(year + 1)[-2:]}")
            self.assertNotIn("full_season", [option["key"] for option in page.context["period_options"]])

    def test_multiday_race_marks_and_protects_full_range_across_year_boundary(self):
        import json
        coach, athlete = self._coach_and_athlete()
        race = RaceEvent.objects.create(owner=coach, name="Multi day championship", date="2026-12-31", end_date="2027-01-02", race_type="championship")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)
        page = self.client.get(f"/planning/year/?year=2027&period=full&athletes={athlete.id}")
        cells = page.context["rows"][0]["cells"]
        self.assertEqual([cell["date"] for cell in cells if cell["races"]], [date(2027, 1, 1), date(2027, 1, 2)])
        for day, expected_status in (("2027-01-01", 409), ("2027-01-02", 409), ("2027-01-03", 200)):
            response = self.client.post("/planning/year/entry/", json.dumps({"scope": f"athlete-{athlete.id}", "date": day, "training": "aerobe"}), content_type="application/json")
            self.assertEqual(response.status_code, expected_status)

    def test_championships_fill_and_protect_all_selected_basis_rows(self):
        import json
        coach, athlete = self._coach_and_athlete()
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Middle distance",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        championship = RaceEvent.objects.create(
            owner=coach,
            name="European championships",
            date="2026-10-29",
            end_date="2026-10-30",
            race_type="championship",
        )
        RaceEvent.objects.create(
            owner=coach,
            name="Ordinary race",
            date="2026-10-29",
            race_type="race_gold",
        )
        page = self.client.get(
            f"/planning/year/?year=2026&period=full&basis=1&basis_plans={plan.id}"
        )
        self.assertEqual(page.status_code, 200)
        self.assertEqual([row["label"] for row in page.context["rows"]], [
            "Basis - All",
            "Basis - Middle distance",
        ])
        for row in page.context["rows"]:
            race_cells = [cell for cell in row["cells"] if cell["races"]]
            self.assertEqual(
                [cell["date"] for cell in race_cells],
                [date(2026, 10, 29), date(2026, 10, 30)],
            )
            self.assertTrue(all(
                [race.id for race in cell["races"]] == [championship.id]
                for cell in race_cells
            ))
        self.assertContains(page, "European championships")
        self.assertNotContains(page, "Ordinary race")
        self.assertContains(page, 'data-year-race-locked="1"', count=4)

        all_scope = page.context["rows"][0]["scope"]
        blocked = self.client.post(
            "/planning/year/entry/",
            json.dumps({
                "scope": all_scope,
                "date": "2026-10-29",
                "training": "aerobe",
            }),
            content_type="application/json",
        )
        self.assertEqual(blocked.status_code, 409)
        batch = self.client.post(
            "/planning/year/training/batch/",
            json.dumps({"cells": [
                {"scope": all_scope, "date": "2026-10-29", "training": "aerobe"},
                {"scope": all_scope, "date": "2026-10-31", "training": "aerobe"},
            ]}),
            content_type="application/json",
        )
        self.assertEqual(batch.status_code, 200)
        self.assertFalse(YearPlannerEntry.objects.filter(
            basis_plan_id=all_scope.removeprefix("basis-plan-"),
            date=date(2026, 10, 29),
        ).exists())
        self.assertTrue(YearPlannerEntry.objects.filter(
            basis_plan_id=all_scope.removeprefix("basis-plan-"),
            date=date(2026, 10, 31),
        ).exists())

    def test_resize_periodisation_extends_and_shortens_one_edge(self):
        import json
        coach, athlete = self._coach_and_athlete()
        first = date(2026, 10, 28)
        for offset in range(3):
            YearPlannerEntry.objects.create(owner=coach, athlete=athlete, date=first + timedelta(days=offset), training_type="aerobe")
        payload = {"scope": f"athlete-{athlete.id}", "training": "aerobe", "source_start": "2026-10-28", "source_end": "2026-10-30", "start": "2026-10-28", "end": "2026-11-02"}
        response = self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(YearPlannerEntry.objects.filter(athlete=athlete).count(), 6)
        payload.update(source_end="2026-11-02", start="2026-10-30")
        response = self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(YearPlannerEntry.objects.filter(athlete=athlete).order_by("date").values_list("date", flat=True)), [date(2026, 10, 30) + timedelta(days=i) for i in range(4)])

    def test_resize_periodisation_rejects_races_stale_data_and_other_athletes(self):
        import json
        coach, athlete = self._coach_and_athlete()
        YearPlannerEntry.objects.create(owner=coach, athlete=athlete, date=date(2026, 10, 28), training_type="specific")
        race = RaceEvent.objects.create(owner=coach, name="Resize barrier", date="2026-10-30")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)
        payload = {"scope": f"athlete-{athlete.id}", "training": "specific", "source_start": "2026-10-28", "source_end": "2026-10-28", "start": "2026-10-28", "end": "2026-11-02"}
        self.assertEqual(self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json").status_code, 409)
        self.assertEqual(YearPlannerEntry.objects.filter(athlete=athlete).count(), 1)
        payload.update(end="2026-10-29", training="intense")
        self.assertEqual(self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json").status_code, 409)
        outsider = get_user_model().objects.create_user(username="resizeother", is_staff=True)
        self.client.force_login(outsider)
        self.assertEqual(self.client.post("/planning/year/training/resize/", json.dumps(payload), content_type="application/json").status_code, 404)

    def test_selected_races_fill_training_layer_and_lock_phase_changes(self):
        import json
        coach, athlete = self._coach_and_athlete()
        day = date(2026, 10, 29)
        YearPlannerEntry.objects.create(owner=coach, athlete=athlete, date=day, training_type="aerobe")
        race = RaceEvent.objects.create(owner=coach, name="National championship", date=day, race_type="championship")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        selection = RaceEntry.objects.create(race_distance=distance, athlete=athlete, athlete_selected=True)
        # Multiple selected distances must not duplicate the same race.
        second = RaceEventDistance.objects.create(race=race, distance="5000")
        RaceEntry.objects.create(race_distance=second, athlete=athlete, coach_selected=True)
        RaceEventDistance.objects.create(race=race, distance="custom", custom_distance_m=8500)
        url = f"/planning/year/?year=2026&period=full&athletes={athlete.id}"
        page = self.client.get(url)
        cell = next(cell for cell in page.context["rows"][0]["cells"] if cell["date"] == day)
        self.assertEqual([item.id for item in cell["races"]], [race.id])
        self.assertEqual(cell["races"][0].selected_distances, ["1500m", "5000m"])
        self.assertEqual(cell["where_ranges"], [])
        self.assertContains(page, 'data-year-race-locked="1"')
        self.assertContains(page, 'year-fill year-where-championship')
        self.assertContains(page, 'year-where-championship">National championship</span>')
        self.assertContains(page, 'title="1500m, 5000m"')
        self.assertNotContains(page, 'title="National championship (Championship)"')
        for value in ("specific", "intense", ""):
            response = self.client.post("/planning/year/entry/", json.dumps({
                "scope": f"athlete-{athlete.id}", "date": day.isoformat(), "training": value,
            }), content_type="application/json")
            self.assertEqual(response.status_code, 409)
        self.assertEqual(YearPlannerEntry.objects.get(athlete=athlete, date=day).training_type, "aerobe")
        RaceEntry.objects.filter(race_distance__race=race).update(athlete_selected=False, coach_selected=False, target_selected=False)
        page = self.client.get(url)
        self.assertNotContains(page, 'data-year-race-locked="1"')

    def test_race_colors_follow_type_and_do_not_leak_to_other_athletes_or_whereabouts(self):
        coach, athlete = self._coach_and_athlete()
        other = Athlete.objects.create(owner=coach, name="Other year athlete", birth_year=2000, gender="X")
        day = date(2026, 10, 29)
        race = RaceEvent.objects.create(owner=coach, name="Gold race", date=day, race_type="race_gold")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(race_distance=distance, athlete=athlete, target_selected=True)
        url = f"/planning/year/?year=2026&period=full&athletes={athlete.id}&athletes={other.id}"
        page = self.client.get(url)
        cells = {row["athlete"].id: next(cell for cell in row["cells"] if cell["date"] == day) for row in page.context["rows"]}
        self.assertEqual(len(cells[athlete.id]["races"]), 1)
        self.assertEqual(cells[other.id]["races"], [])
        race.race_type = "diamond_l"
        race.save()
        page = self.client.get(url)
        self.assertContains(page, 'year-fill year-where-diamond_l')
        where_only = self.client.get(url + "&show_training=0&show_whereabouts=1")
        self.assertNotContains(where_only, "Gold race")
        self.assertNotContains(where_only, 'data-year-race-locked="1"')

    def _coach_and_athlete(self):
        coach = get_user_model().objects.create_user(
            username="year-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Year Athlete",
            birth_year=2001,
            gender="X",
        )
        self.client.force_login(coach)
        return coach, athlete

    def test_year_planner_shows_selected_athlete_without_basis(self):
        _, athlete = self._coach_and_athlete()

        response = self.client.get(f"/planning/year/?period=current_next&athletes={athlete.id}")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(any(row["scope"] == "basis" for row in response.context["rows"]))
        self.assertContains(response, "Year Athlete")
        self.assertContains(response, "Whereabouts")

    def test_year_planner_shows_and_saves_coach_whereabouts_by_access(self):
        coach, _ = self._coach_and_athlete()
        editable_coach = get_user_model().objects.create_user(
            username="editable-coach",
            password="secret",
            is_staff=True,
        )
        view_only_coach = get_user_model().objects.create_user(
            username="view-only-coach",
            password="secret",
            is_staff=True,
        )
        CoachAccess.objects.create(owner=editable_coach, grantee=coach, can_edit=True)
        CoachAccess.objects.create(owner=view_only_coach, grantee=coach, can_edit=False)
        YearPlannerWhereabout.objects.create(
            owner=view_only_coach,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 10),
            whereabouts_type="camp",
            note="View camp",
        )

        page = self.client.get(
            f"/planning/year/?year=2026&period=full&coaches={editable_coach.id}&coaches={view_only_coach.id}"
        )
        self.assertContains(page, "editable-coach")
        self.assertContains(page, "view-only-coach")
        self.assertContains(page, "View camp")
        self.assertContains(page, f"coach-{editable_coach.id}")
        self.assertContains(page, "(whereabouts only)")
        rendered_coach_rows = [
            row
            for chunk in page.context["chunks"]
            for row in chunk["rows"]
            if row["scope"] == f"coach-{view_only_coach.id}"
        ]
        self.assertTrue(rendered_coach_rows[0]["is_coach"])
        self.assertFalse(rendered_coach_rows[0]["read_only"])

        saved = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"coach-{editable_coach.id}",
                "start_date": "2026-09-12",
                "end_date": "2026-09-15",
                "whereabouts": "travel",
                "note": "Travel",
            }),
            content_type="application/json",
        )
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(YearPlannerWhereabout.objects.filter(
            owner=editable_coach,
            athlete__isnull=True,
            basis_plan__isnull=True,
            note="Travel",
        ).exists())

        saved_view_only = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"coach-{view_only_coach.id}",
                "start_date": "2026-09-12",
                "end_date": "2026-09-15",
                "whereabouts": "travel",
                "note": "Not allowed",
            }),
            content_type="application/json",
        )
        self.assertEqual(saved_view_only.status_code, 200)
        self.assertTrue(YearPlannerWhereabout.objects.filter(
            owner=view_only_coach,
            athlete__isnull=True,
            basis_plan__isnull=True,
            note="Not allowed",
        ).exists())

    def test_year_planner_does_not_preselect_athletes(self):
        _, athlete = self._coach_and_athlete()

        response = self.client.get("/planning/year/?period=current_next")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(any(row["scope"] == "basis" for row in response.context["rows"]))
        self.assertFalse(any(row["scope"] == f"athlete-{athlete.id}" for row in response.context["rows"]))
        self.assertNotContains(response, f'value="{athlete.id}"\n                checked')
        self.assertContains(response, "year-layout-stack")

    def test_year_planner_can_show_basis_below_all_choice(self):
        coach, athlete = self._coach_and_athlete()
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Basis group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )

        response = self.client.get(
            f"/planning/year/?period=current_next&athlete_group=plan-{plan.id}&basis=1"
        )

        self.assertEqual(response.status_code, 200)


        self.assertTrue(response.context["show_basis"])
        self.assertEqual(response.context["selection_initial_tab"], "basis")
        self.assertTrue(any(row["scope"] == f"basis-plan-{plan.id}" for row in response.context["rows"]))
        self.assertContains(response, "Basis - Basis group")
        html = response.content.decode()
        basis_selector = html.split('data-year-basis-panel',1)[1].split('data-year-athlete-panel',1)[0]
        self.assertIn('Basis - Basis group',basis_selector)
        self.assertNotIn('name="athletes"',basis_selector)
        self.assertContains(response,'id="yearSelection"')

        all_groups = self.client.get("/planning/year/?period=current_next&basis=1")
        self.assertTrue(all_groups.context["show_basis"])
        self.assertContains(all_groups,"Basis - All")
        self.assertNotIn("Basis - Basis group", [row["label"] for row in all_groups.context["rows"]])

    def test_year_planner_basis_all_saves_without_selected_athletes(self):
        coach, athlete = self._coach_and_athlete()
        response=self.client.get('/planning/year/',{'basis':'1','period':'current_next'})
        self.assertEqual(response.context['selected_ids'],[])
        self.assertEqual(response.context['selection_initial_tab'],'basis')
        row=response.context['rows'][0]
        self.assertEqual(row['label'],'Basis - All')
        self.assertEqual(len(response.context['rows']),1)
        self.assertTrue(all(len(chunk['rows'])==1 for chunk in response.context['chunks']))
        self.assertContains(response,"input[type='checkbox'][name='basis']")
        day=response.context['days'][0].isoformat()
        saved=self.client.post('/planning/year/entry/',data=json.dumps(dict(scope=row['scope'],date=day,training='aerobe')),content_type='application/json')
        self.assertEqual(saved.status_code,200)
        self.assertTrue(YearPlannerEntry.objects.filter(owner=coach,basis_plan__plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS,training_type='aerobe').exists())
        self.assertFalse(YearPlannerEntry.objects.filter(athlete=athlete).exists())
        response=self.client.get('/planning/year/',{'basis':'1','period':'current_next'})
        self.assertEqual(response.context['rows'][0]['cells'][0]['payload']['training'],'aerobe')
        self.assertNotContains(self.client.get('/planning/trainer/'),'Year Planner Basis All')
        where=self.client.post('/planning/year/whereabout/',data=json.dumps(dict(scope=row['scope'],start_date=day,end_date=day,whereabouts='camp',note='All camp')),content_type='application/json')
        self.assertEqual(where.status_code,200)
        self.assertEqual(where.json()['range']['scope'],row['scope'])
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach,basis_plan__plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS,note='All camp').exists())
        self.assertFalse(YearPlannerWhereabout.objects.filter(owner=coach,basis_plan__isnull=True,athlete__isnull=True).exists())


    def test_year_planner_all_group_can_select_multiple_program_bases(self):
        coach, athlete=self._coach_and_athlete()
        mid=TrainingPlan.objects.create(owner=coach,name='MID',plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        long=TrainingPlan.objects.create(owner=coach,name='LONG',plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        stranger=get_user_model().objects.create_user(username='foreign-basis-coach',is_staff=True)
        private=TrainingPlan.objects.create(owner=stranger,name='Private program',plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        response=self.client.get('/planning/year/',{'basis':'1','basis_plans':[mid.pk,long.pk,private.pk],'period':'current_next'})
        self.assertEqual(response.context['selected_ids'],[])
        self.assertEqual([row['label'] for row in response.context['rows']],['Basis - All','Basis - LONG','Basis - MID'])
        self.assertNotContains(response,'Private program')
        self.assertContains(response,'basis_plans=')
        self.assertTrue(all(len(chunk['rows'])==3 for chunk in response.context['chunks']))
        only=self.client.get('/planning/year/',{'basis_plans':[mid.pk],'period':'current_next'})
        self.assertEqual([row['label'] for row in only.context['rows']],['Basis - MID'])

    def test_view_only_basis_all_does_not_create_internal_plan(self):
        from core.models import CoachAccess
        coach, athlete = self._coach_and_athlete()
        viewer=get_user_model().objects.create_user(username='basis-all-viewer',is_staff=True)
        CoachAccess.objects.create(owner=coach,grantee=viewer,can_edit=False)
        self.client.force_login(viewer)
        session=self.client.session
        session['active_coach_owner_id']=coach.pk
        session.save()
        response=self.client.get('/planning/year/',{'basis':'1'})
        self.assertContains(response,'Basis - All')
        self.assertFalse(TrainingPlan.objects.filter(plan_kind=TrainingPlan.PLAN_KIND_YEAR_BASIS).exists())

    def test_year_planner_month_bands_and_compact_selection(self):
        coach,athlete=self._coach_and_athlete()
        response=self.client.get('/planning/year/',{'year':'2026','period':'season','zoom':'3','athletes':[athlete.pk]})
        self.assertContains(response,'year-month-row')
        self.assertContains(response,'class="year-date-label"')
        self.assertContains(response,'data-year-basis-panel')
        html=response.content.decode()
        self.assertLess(html.index('id="yearAthleteGroup"'),html.index('data-year-basis-panel'))
        for title in ('Basis','Athletes','Coaches'):
            self.assertContains(response,'<h2 class="year-selector-title visually-hidden">'+title+'</h2>',html=True)
        self.assertContains(response,'Selection <span>Year Athlete</span>')
        self.assertNotContains(response,'id="yearSelection" open')
        self.assertContains(response,'data-year-selection-tab="athletes"')
        self.assertContains(response,'>Athletes 1</button>')
        self.assertContains(response,'data-year-selection-tab="basis"')
        self.assertContains(response,'>Basis 0</button>')
        self.assertContains(response,'data-year-selection-tab="coaches"')
        self.assertContains(response,'>Coaches 0</button>')
        self.assertContains(response,'data-active-where-context>Editing whereabouts</div>')
        self.assertContains(response,'Apply to all selected')
        self.assertContains(response,'data-active-where-close>Save</button>')
        self.assertContains(response,'dragMode.textContent = rangeDrag.copy ? "+ Copy" : "Move";')
        self.assertContains(response,'payload.move_id = drag.id;')
        self.assertNotContains(response,'type="submit" class="btn btn-sm btn-primary">OK</button>')
        self.assertContains(response,'<details class="year-legend-disclosure">')
        for chunk in response.context['chunks']:
            self.assertEqual(sum(month['count'] for month in chunk['months']),len(chunk['days']))
            self.assertEqual(chunk['months'][0]['key'],(chunk['days'][0].year,chunk['days'][0].month))
            self.assertEqual(chunk['months'][-1]['key'],(chunk['days'][-1].year,chunk['days'][-1].month))
        self.assertContains(response,'--year-day-count: 92')

    def test_year_selection_is_closed_by_default_and_can_be_kept_open_in_url(self):
        coach,athlete=self._coach_and_athlete()
        response=self.client.get('/planning/year/',{'athletes':[athlete.pk],'selection_open':'1'})
        self.assertContains(response,'id="yearSelection" open')
        self.assertContains(response,'id="yearSelectionOpen" value="1"')
        self.assertNotContains(response,'selectionDisclosure.open =')
        default_page=self.client.get('/planning/year/',{'athletes':[athlete.pk]})
        self.assertNotContains(default_page,'id="yearSelection" open')
        self.assertContains(default_page,'id="yearSelectionOpen" value="0"')
        closed=self.client.get('/planning/year/',{'athletes':[athlete.pk],'selection_open':'0'})
        self.assertNotContains(closed,'id="yearSelection" open')
        self.assertContains(closed,'id="yearSelectionOpen" value="0"')

    def test_year_planner_stacked_layout_renders_chunks(self):
        _, athlete = self._coach_and_athlete()

        response = self.client.get(f"/planning/year/?year=2026&period=season&layout=stack&zoom=3&athletes={athlete.id}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Oct 2026 - Dec 2026")
        self.assertContains(response, "year-layout-stack")

    def test_athlete_year_planner_is_hidden_by_default(self):
        _, athlete = self._coach_and_athlete()
        athlete_user = get_user_model().objects.create_user(username="Year_Athlete", password="secret")
        self.client.force_login(athlete_user)

        planning = self.client.get("/planning/")
        response = self.client.get("/planning/year/")

        self.assertEqual(planning.status_code, 200)
        self.assertNotContains(planning, "Season planning")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/planning/")

    def test_athlete_year_planner_shows_only_self_when_enabled(self):
        coach, athlete = self._coach_and_athlete()
        athlete.year_planner_training_enabled = True
        athlete.save(update_fields=["year_planner_training_enabled"])
        other = Athlete.objects.create(owner=coach, name="Other Year Athlete", birth_year=2002, gender="X")
        YearPlannerEntry.objects.create(owner=coach, athlete=athlete, date=date(2026, 9, 7), training_type="aerobe")
        YearPlannerEntry.objects.create(owner=coach, athlete=other, date=date(2026, 9, 7), training_type="taper")
        athlete_user = get_user_model().objects.create_user(username="Year_Athlete", password="secret")
        self.client.force_login(athlete_user)

        planning = self.client.get("/planning/")
        response = self.client.get("/planning/year/?year=2026&period=season&athletes={}".format(other.id))

        self.assertEqual(planning.status_code, 200)
        self.assertContains(planning, ">Year Planner</h5>")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_ids"], [athlete.id])
        self.assertFalse(response.context["show_basis"])
        self.assertContains(response, "Year Athlete")
        self.assertNotContains(response, "Other Year Athlete")
        self.assertNotContains(response, '<label class="form-label mb-0">Athletes</label>', html=True)
        self.assertNotContains(response, 'title="Copy training row"')
        self.assertContains(response, "year-training-read-only")
        self.assertContains(response, "year-training-aerobe")

    def test_athlete_with_whereabouts_access_can_edit_own_non_camp_ranges_only(self):
        coach, athlete = self._coach_and_athlete()
        athlete.year_planner_whereabouts_enabled = True
        athlete.save(update_fields=["year_planner_whereabouts_enabled"])
        camp = YearPlannerWhereabout.objects.create(
            owner=coach, athlete=athlete,
            start_date=date(2026, 9, 7), end_date=date(2026, 9, 9),
            whereabouts_type="camp", note="Altitude camp",
        )
        other = Athlete.objects.create(owner=coach, name="Other Year Athlete", birth_year=2002, gender="X")
        other_trip = YearPlannerWhereabout.objects.create(
            owner=coach, athlete=other,
            start_date=date(2026, 9, 10), end_date=date(2026, 9, 11),
            whereabouts_type="travel", note="Other trip",
        )
        athlete_user = get_user_model().objects.create_user(username="Year_Athlete", password="secret")
        self.client.force_login(athlete_user)

        page = self.client.get("/planning/year/?year=2026&period=full")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-year-active-editor')
        self.assertContains(page, 'data-year-range-read-only="1"')
        self.assertContains(page, 'title="Change camps via Camps"')
        self.assertNotContains(page, '<option value="camp">Camp</option>')

        created = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "start_date": "2026-09-14", "end_date": "2026-09-16",
                "whereabouts": "travel", "note": "Own trip",
            }),
            content_type="application/json",
        )
        self.assertEqual(created.status_code, 200)
        own_trip = YearPlannerWhereabout.objects.get(owner=coach, athlete=athlete, note="Own trip")

        updated = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "id": own_trip.id, "scope": f"athlete-{athlete.id}",
                "start_date": "2026-09-15", "end_date": "2026-09-17",
                "whereabouts": "medical", "note": "Own appointment",
            }),
            content_type="application/json",
        )
        self.assertEqual(updated.status_code, 200)
        own_trip.refresh_from_db()
        self.assertEqual(own_trip.whereabouts_type, "medical")
        self.assertEqual(own_trip.start_date, date(2026, 9, 15))

        for payload in (
            {"scope": f"athlete-{athlete.id}", "start_date": "2026-09-20", "end_date": "2026-09-21", "whereabouts": "camp", "note": "New camp"},
            {"id": camp.id, "scope": f"athlete-{athlete.id}", "start_date": "2026-09-08", "end_date": "2026-09-10", "whereabouts": "travel", "note": "Changed camp"},
            {"id": camp.id, "scope": f"athlete-{athlete.id}", "start_date": "2026-09-07", "end_date": "2026-09-09", "whereabouts": "", "note": ""},
            {"id": other_trip.id, "scope": f"athlete-{athlete.id}", "start_date": "2026-09-10", "end_date": "2026-09-11", "whereabouts": "medical", "note": "Wrong athlete"},
        ):
            denied = self.client.post(
                "/planning/year/whereabout/", data=json.dumps(payload), content_type="application/json",
            )
            self.assertIn(denied.status_code, {400, 403, 404})
        camp.refresh_from_db()
        self.assertEqual(camp.whereabouts_type, "camp")
        self.assertEqual(camp.note, "Altitude camp")

    def test_athlete_without_whereabouts_access_cannot_save_ranges(self):
        _, athlete = self._coach_and_athlete()
        athlete_user = get_user_model().objects.create_user(username="Year_Athlete", password="secret")
        self.client.force_login(athlete_user)

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "start_date": "2026-09-14", "end_date": "2026-09-16",
                "whereabouts": "travel", "note": "Blocked trip",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(YearPlannerWhereabout.objects.filter(athlete=athlete).exists())

    def test_athlete_year_planner_never_shows_other_athletes_or_coaches(self):
        coach, athlete = self._coach_and_athlete()
        athlete.year_planner_whereabouts_enabled = True
        athlete.save(update_fields=["year_planner_whereabouts_enabled"])
        CoachSettings.objects.create(user=coach, year_planner_shared_whereabouts_enabled=True)
        other = Athlete.objects.create(owner=coach, name="Shared Year Athlete", birth_year=2002, gender="X")
        YearPlannerEntry.objects.create(
            owner=coach, athlete=other, date=date(2026, 9, 7), training_type="aerobe"
        )
        related_coach = get_user_model().objects.create_user(
            username="related-year-coach",
            password="secret",
            is_staff=True,
        )
        CoachAccess.objects.create(owner=related_coach, grantee=coach, can_edit=False)
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=other,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 9),
            whereabouts_type="camp",
            note="Shared athlete camp",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 9),
            whereabouts_type="camp",
            note="My own camp",
        )
        YearPlannerWhereabout.objects.create(
            owner=related_coach,
            start_date=date(2026, 9, 10),
            end_date=date(2026, 9, 12),
            whereabouts_type="travel",
            note="Related coach travel",
        )
        athlete_user = get_user_model().objects.create_user(username="Year_Athlete", password="secret")
        self.client.force_login(athlete_user)

        response = self.client.get(
            f"/planning/year/?year=2026&period=full&coaches={related_coach.id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_ids"], [athlete.id])
        self.assertNotContains(response, "Shared Year Athlete")
        self.assertNotContains(response, "Shared athlete camp")
        self.assertContains(response, "My own camp")
        self.assertNotContains(response, "Related coach travel")
        self.assertFalse(any(row["scope"] == f"athlete-{other.id}" for row in response.context["rows"]))
        self.assertFalse(any(row.get("is_coach") for row in response.context["rows"]))
        self.assertEqual(response.context["coaches"], [])

    def test_year_planner_saves_base_and_athlete_entries(self):
        coach, athlete = self._coach_and_athlete()
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Basis save group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )

        base_response = self.client.post(
            "/planning/year/entry/",
            data=json.dumps({
                "scope": f"basis-plan-{plan.id}",
                "date": "2026-09-07",
                "training": "aerobe",
            }),
            content_type="application/json",
        )
        athlete_response = self.client.post(
            "/planning/year/entry/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "date": "2026-09-07",
                "training": "taper",
            }),
            content_type="application/json",
        )

        self.assertEqual(base_response.status_code, 200)
        self.assertEqual(athlete_response.status_code, 200)
        self.assertTrue(YearPlannerEntry.objects.filter(owner=coach, athlete__isnull=True, basis_plan=plan, training_type="aerobe").exists())
        self.assertTrue(YearPlannerEntry.objects.filter(owner=coach, athlete=athlete, training_type="taper").exists())

    def test_year_planner_keeps_basis_data_separate_per_trainer_group(self):
        coach, _ = self._coach_and_athlete()
        first_plan = TrainingPlan.objects.create(
            owner=coach,
            name="First group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        second_plan = TrainingPlan.objects.create(
            owner=coach,
            name="Second group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )

        for plan, training in ((first_plan, "aerobe"), (second_plan, "taper")):
            response = self.client.post(
                "/planning/year/entry/",
                data=json.dumps({
                    "scope": f"basis-plan-{plan.id}",
                    "date": "2026-09-07",
                    "training": training,
                }),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 200)

        self.assertEqual(
            YearPlannerEntry.objects.get(owner=coach, basis_plan=first_plan, date=date(2026, 9, 7)).training_type,
            "aerobe",
        )
        self.assertEqual(
            YearPlannerEntry.objects.get(owner=coach, basis_plan=second_plan, date=date(2026, 9, 7)).training_type,
            "taper",
        )

        first_view = self.client.get(
            f"/planning/year/?year=2026&period=season&athlete_group=plan-{first_plan.id}&basis=1"
        )
        self.assertContains(first_view, "Basis - First group")
        self.assertContains(first_view, "year-training-aerobe")
        self.assertNotContains(first_view, "Basis - Second group")

    def test_year_planner_saves_whereabout_range(self):
        coach, athlete = self._coach_and_athlete()

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "start_date": "2026-09-07",
                "end_date": "2026-09-17",
                "whereabouts": "camp",
                "note": "Altitude camp",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(YearPlannerWhereabout.objects.filter(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 17),
            whereabouts_type="camp",
            note="Altitude camp",
        ).exists())
        page = self.client.get(f"/planning/year/?year=2026&period=full&athletes={athlete.id}")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Altitude camp")

    def test_year_planner_moves_whereabout_between_athletes_without_copying(self):
        coach, source_athlete = self._coach_and_athlete()
        target_athlete = Athlete.objects.create(
            owner=coach,
            name="Target Year Athlete",
            birth_year=2002,
            gender="X",
        )
        whereabouts = YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=source_athlete,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 9),
            whereabouts_type="test",
            note="Performance test",
        )

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{target_athlete.id}",
                "source_scope": f"athlete-{source_athlete.id}",
                "move_id": whereabouts.id,
                "start_date": "2026-09-14",
                "end_date": "2026-09-16",
                "whereabouts": "test",
                "note": "Performance test",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(YearPlannerWhereabout.objects.count(), 1)
        whereabouts.refresh_from_db()
        self.assertEqual(whereabouts.athlete, target_athlete)
        self.assertEqual(whereabouts.start_date, date(2026, 9, 14))
        self.assertEqual(whereabouts.end_date, date(2026, 9, 16))
        self.assertEqual(response.json()["range"]["id"], whereabouts.id)
        self.assertEqual(response.json()["range"]["scope"], f"athlete-{target_athlete.id}")

    def test_year_planner_move_rejects_mismatched_source_scope(self):
        coach, source_athlete = self._coach_and_athlete()
        target_athlete = Athlete.objects.create(
            owner=coach,
            name="Target Year Athlete",
            birth_year=2002,
            gender="X",
        )
        whereabouts = YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=source_athlete,
            start_date=date(2026, 9, 7),
            end_date=date(2026, 9, 9),
            whereabouts_type="test",
            note="Performance test",
        )

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{target_athlete.id}",
                "source_scope": f"athlete-{target_athlete.id}",
                "move_id": whereabouts.id,
                "start_date": "2026-09-14",
                "end_date": "2026-09-16",
                "whereabouts": "test",
                "note": "Performance test",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)
        whereabouts.refresh_from_db()
        self.assertEqual(whereabouts.athlete, source_athlete)
        self.assertEqual(whereabouts.start_date, date(2026, 9, 7))

    def test_year_planner_allows_overlapping_whereabout_ranges(self):
        coach, athlete = self._coach_and_athlete()
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 9, 1),
            end_date=date(2026, 9, 17),
            whereabouts_type="camp",
            note="Altitude camp",
        )

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "start_date": "2026-09-08",
                "end_date": "2026-09-08",
                "whereabouts": "test",
                "note": "Blood test",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete).count(), 2)
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="camp").exists())
        page = self.client.get(f"/planning/year/?year=2026&period=full&athletes={athlete.id}")
        self.assertContains(page, "Blood test")

    def test_year_planner_saves_whereabout_ranges_in_batch(self):
        coach, athlete = self._coach_and_athlete()
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 9, 3),
            end_date=date(2026, 9, 4),
            whereabouts_type="medical",
            note="Old",
        )

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "replace": True,
                "ranges": [
                    {
                        "start_date": "2026-09-01",
                        "end_date": "2026-09-10",
                        "whereabouts": "camp",
                        "note": "Camp",
                    },
                    {
                        "start_date": "2026-09-15",
                        "end_date": "2026-09-15",
                        "whereabouts": "test",
                        "note": "Test",
                    },
                ],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["ranges"]), 2)
        self.assertEqual(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete).count(), 2)
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="camp").exists())
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="test").exists())
        self.assertFalse(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="medical").exists())

    def test_year_planner_empty_whereabout_batch_replace_clears_period(self):
        coach, athlete = self._coach_and_athlete()
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 9, 3),
            end_date=date(2026, 9, 4),
            whereabouts_type="medical",
            note="Old",
        )
        YearPlannerWhereabout.objects.create(
            owner=coach,
            athlete=athlete,
            start_date=date(2026, 10, 3),
            end_date=date(2026, 10, 4),
            whereabouts_type="camp",
            note="Keep",
        )

        response = self.client.post(
            "/planning/year/whereabout/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "replace": True,
                "replace_start": "2026-09-01",
                "replace_end": "2026-09-30",
                "ranges": [],
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ranges"], [])
        self.assertFalse(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="medical").exists())
        self.assertTrue(YearPlannerWhereabout.objects.filter(owner=coach, athlete=athlete, whereabouts_type="camp").exists())

    def test_empty_year_planner_save_deletes_entry(self):
        coach, athlete = self._coach_and_athlete()
        YearPlannerEntry.objects.create(
            owner=coach,
            athlete=athlete,
            date=date(2026, 9, 7),
            training_type="aerobe",
        )

        response = self.client.post(
            "/planning/year/entry/",
            data=json.dumps({
                "scope": f"athlete-{athlete.id}",
                "date": "2026-09-07",
                "training": "",
                "whereabouts": "",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(YearPlannerEntry.objects.filter(owner=coach, athlete=athlete, date=date(2026, 9, 7)).exists())

    def test_year_planner_group_filter_uses_trainer_plan_references(self):
        coach, athlete = self._coach_and_athlete()
        other = Athlete.objects.create(owner=coach, name="Other Athlete", birth_year=2002, gender="X")
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Tuesday group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=1,
            slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
        )

        response = self.client.get(f"/planning/year/?period=current_next&athlete_group=plan-{plan.id}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Year Athlete")
        self.assertNotContains(response, "Other Athlete")


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="login-user",
            password="correct-password-123",
        )

    def tearDown(self):
        cache.clear()

    def test_valid_login_still_works(self):
        response = self.client.post(
            "/login/",
            {"username": "login-user", "password": "correct-password-123"},
        )
        self.assertRedirects(response, "/planning/", fetch_redirect_response=False)

    def test_opted_in_athlete_starts_on_ayc(self):
        Athlete.objects.create(
            name="login-athlete",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        get_user_model().objects.create_user(
            username="login-athlete",
            password="correct-password-123",
        )

        response = self.client.post(
            "/login/",
            {"username": "login-athlete", "password": "correct-password-123"},
        )

        self.assertRedirects(response, "/athlete/year/", fetch_redirect_response=False)

    def test_authenticated_athlete_opening_login_is_redirected_to_ayc(self):
        Athlete.objects.create(
            name="login-athlete-mobile",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        user = get_user_model().objects.create_user(
            username="login-athlete-mobile",
            password="correct-password-123",
        )
        self.client.force_login(user)

        response = self.client.get("/login/")

        self.assertRedirects(response, "/athlete/year/", fetch_redirect_response=False)

    def test_opted_in_athlete_opening_root_directly_is_redirected_to_ayc(self):
        Athlete.objects.create(
            name="login-athlete-root",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        user = get_user_model().objects.create_user(
            username="login-athlete-root",
            password="correct-password-123",
        )
        self.client.force_login(user)

        response = self.client.get("/")

        self.assertRedirects(response, "/athlete/year/", fetch_redirect_response=False)

    def test_opted_in_athlete_can_still_open_dashboard_from_inside_app(self):
        Athlete.objects.create(
            name="login-athlete-dashboard",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        user = get_user_model().objects.create_user(
            username="login-athlete-dashboard",
            password="correct-password-123",
        )
        self.client.force_login(user)

        response = self.client.get("/", HTTP_REFERER="http://testserver/athlete/year/")

        self.assertRedirects(response, '/planning/', fetch_redirect_response=False)

    def test_authenticated_trainer_opening_login_is_redirected_to_dashboard(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        self.client.force_login(self.user)

        response = self.client.get("/login/")

        self.assertRedirects(response, "/planning/", fetch_redirect_response=False)

    def test_explicit_login_destination_takes_precedence_over_ayc_setting(self):
        Athlete.objects.create(
            name="login-athlete-next",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        get_user_model().objects.create_user(
            username="login-athlete-next",
            password="correct-password-123",
        )

        response = self.client.post(
            "/login/?next=/planning/",
            {
                "username": "login-athlete-next",
                "password": "correct-password-123",
                "next": "/planning/",
            },
        )

        self.assertRedirects(response, "/planning/", fetch_redirect_response=False)

    def test_trainer_stays_on_dashboard_even_if_an_athlete_prefers_ayc(self):
        Athlete.objects.create(
            name="login-user",
            birth_year=2000,
            gender="X",
            start_on_ayc=True,
        )
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])

        response = self.client.post(
            "/login/",
            {"username": "login-user", "password": "correct-password-123"},
        )

        self.assertRedirects(response, "/planning/", fetch_redirect_response=False)

    def test_repeated_failures_are_temporarily_throttled(self):
        request_kwargs = {"HTTP_X_FORWARDED_FOR": "198.51.100.20"}
        for _ in range(5):
            response = self.client.post(
                "/login/",
                {"username": "login-user", "password": "wrong-password"},
                **request_kwargs,
            )
            self.assertEqual(response.status_code, 200)
        response = self.client.post(
            "/login/",
            {"username": "login-user", "password": "correct-password-123"},
            **request_kwargs,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any(
            "Too many unsuccessful login attempts" in error
            for error in response.context["form"].non_field_errors()
        ))

    def test_admin_login_uses_the_same_throttle(self):
        request_kwargs = {"HTTP_X_FORWARDED_FOR": "198.51.100.21"}
        for _ in range(5):
            self.client.post(
                "/admin/login/",
                {"username": "login-user", "password": "wrong-password", "next": "/admin/"},
                **request_kwargs,
            )
        response = self.client.post(
            "/admin/login/",
            {"username": "login-user", "password": "correct-password-123", "next": "/admin/"},
            **request_kwargs,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any(
            "Too many unsuccessful login attempts" in error
            for error in response.context["form"].non_field_errors()
        ))


class SlotModalSaveTests(TestCase):
    def _user_plan_and_athlete(self):
        user = get_user_model().objects.create_user(
            username="coach",
            password="secret",
            is_staff=True,
        )
        plan = TrainingPlan.objects.create(owner=user, name="Plan")
        athlete = Athlete.objects.create(
            owner=user,
            name="Athlete",
            birth_year=2000,
            gender="X",
            auto_wucd_enabled=True,
            auto_wu_m=1500,
            auto_cd_m=1000,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        self.client.force_login(user)
        return user, plan, athlete

    def test_training_evaluation_pain_defaults_on_and_can_be_disabled(self):
        coach, _, _ = self._user_plan_and_athlete()

        page = self.client.get("/settings/")
        self.assertContains(page, 'id="training-evaluation-pain-enabled" name="training_evaluation_pain_enabled" checked')
        self.assertTrue(CoachSettings.objects.get(user=coach).training_evaluation_pain_enabled)

        response = self.client.post("/settings/", {})
        self.assertRedirects(response, "/settings/")
        self.assertFalse(CoachSettings.objects.get(user=coach).training_evaluation_pain_enabled)

    def test_training_evaluation_requires_pain_and_stores_selection(self):
        _, _, athlete = self._user_plan_and_athlete()
        day = date.today() + timedelta(days=1)
        url = f"/athlete/year/?year={day.year}&athlete={athlete.id}"
        post_data = {
            "date": day.isoformat(),
            "slot_index": "1",
            "report_submit": "1",
            "check_status": "done_as_planned",
            "rpe": "5",
            "report_comment": "Completed the session",
        }

        rejected = self.client.post(url, post_data)
        self.assertEqual(rejected.status_code, 400)
        self.assertFalse(AthleteDayCheck.objects.filter(athlete=athlete, date=day).exists())

        post_data["pain"] = AthleteDayCheck.PAIN_SOME
        accepted = self.client.post(url, post_data)
        self.assertEqual(accepted.status_code, 200)
        saved = AthleteDayCheck.objects.get(athlete=athlete, date=day, slot_index=1)
        self.assertEqual(saved.pain, AthleteDayCheck.PAIN_SOME)

    def test_disabling_pain_does_not_change_existing_evaluations(self):
        coach, _, athlete = self._user_plan_and_athlete()
        day = date.today() - timedelta(days=1)
        old_evaluation = AthleteDayCheck.objects.create(
            athlete=athlete,
            date=day,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=4,
            comment="Legacy evaluation",
            pain="",
            updated_by=coach,
        )
        CoachSettings.objects.create(user=coach, training_evaluation_pain_enabled=False)

        page = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")
        self.assertFalse(page.context["evaluation_pain_enabled"])
        self.assertContains(page, 'id="reportT1Pain"')
        old_evaluation.refresh_from_db()
        self.assertEqual(old_evaluation.pain, "")

        response = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "report_submit": "1",
                "check_status": AthleteDayCheck.STATUS_DONE_AS_PLANNED,
                "rpe": "4",
                "report_comment": "Updated evaluation",
            },
        )
        self.assertEqual(response.status_code, 200)
        old_evaluation.refresh_from_db()
        self.assertEqual(old_evaluation.pain, "")
        self.assertEqual(old_evaluation.comment, "Updated evaluation")

    def test_base_planning_copy_options_are_limited_to_active_coach(self):
        admin = get_user_model().objects.create_user(
            username="base-copy-admin", password="secret", is_staff=True, is_superuser=True
        )
        active_coach = get_user_model().objects.create_user(
            username="base-copy-active", password="secret", is_staff=True
        )
        unrelated_coach = get_user_model().objects.create_user(
            username="base-copy-unrelated", password="secret", is_staff=True
        )
        CoachAccess.objects.create(owner=active_coach, grantee=admin, can_edit=True)
        target = Athlete.objects.create(owner=active_coach, name="Active target", birth_year=2000, gender="X")
        source = Athlete.objects.create(owner=active_coach, name="Active source", birth_year=2000, gender="X")
        unrelated = Athlete.objects.create(owner=unrelated_coach, name="Unrelated athlete", birth_year=2000, gender="X")
        self.client.force_login(admin)
        session = self.client.session
        session["active_coach_owner_id"] = active_coach.id
        session.save()

        page = self.client.get(f"/planning/base/?athlete={target.id}")

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'<option value="{source.id}">Active source</option>', html=False)
        self.assertNotContains(page, f'<option value="{unrelated.id}">Unrelated athlete</option>', html=False)

        rejected_copy = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(target.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "copy_from",
                "copy_from_athlete_id": str(unrelated.id),
            },
        )

        self.assertEqual(rejected_copy.status_code, 200)
        self.assertContains(rejected_copy, "Choose a valid athlete to copy from.")
        self.assertFalse(AthleteBasePlanningBlock.objects.filter(athlete=target).exists())

    def test_active_pause_distance_supports_time_meters_sets_and_ignored_markers(self):
        _, _, athlete = self._user_plan_and_athlete()
        active = CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP
        speed = athlete.get_zone_speed_mps()["1"]

        self.assertEqual(_ayc_pause_distance_m("3x1000m p1", 3, athlete, active), 2 * 60 * speed)
        # Historical segments may still carry the model default or another
        # stale reps value; explicit repeat notation must determine the pauses.
        self.assertAlmostEqual(_ayc_pause_distance_m("4*1200m z2>z3 p2 (5:30-->5:00)", 1, athlete, active), 3 * 2 * 60 * speed)
        self.assertAlmostEqual(_ayc_pause_distance_m("4*1200m z2>z3 p2", 9, athlete, active), 3 * 2 * 60 * speed)
        self.assertEqual(_ayc_pause_distance_m("3x(4x1000m) p=1", 12, athlete, active), 9 * 60 * speed)
        self.assertEqual(_ayc_pause_distance_m("4x200m p=50m", 4, athlete, active), 150)
        self.assertEqual(_ayc_pause_distance_m("4x200m p10", 4, athlete, active), 3 * 10 * 60 * speed)
        self.assertEqual(_ayc_pause_distance_m("4x200m p11", 4, athlete, active), 3 * 11 * speed)
        self.assertEqual(_ayc_pause_distance_m("4x200m sp1 pp1", 4, athlete, active), 0)
        self.assertEqual(_ayc_pause_distance_m("4x200m p", 4, athlete, active), 0)
        self.assertEqual(_ayc_pause_distance_m("4x200m p1", 4, athlete, CoachSettings.PAUSE_MODE_ALWAYS_STATIC), 0)
        static = CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        self.assertAlmostEqual(_ayc_pause_distance_m("4x200m ap1", 4, athlete, static), 3 * 60 * speed)
        self.assertEqual(_ayc_pause_distance_m("4x200m ap=50m", 4, athlete, static), 150)
        self.assertAlmostEqual(_ayc_pause_distance_m("4x200m ap11", 4, athlete, static), 3 * 11 * speed)
        self.assertAlmostEqual(_ayc_pause_distance_m("4x200m ap1", 4, athlete, active), 3 * 60 * speed)
        self.assertEqual(_ayc_pause_distance_m("4x200m sp1 pp1", 4, athlete, static), 0)

    def test_active_pauses_are_added_to_z0_session_loads_only_when_enabled(self):
        _, plan, athlete = self._user_plan_and_athlete()
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=date.today(), slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            order=1,
            type="CORE",
            text="3x1000m p1",
            distance_m=1000,
            norm_distance_m=3000,
            # Simulate an older saved row whose repetition metadata was not
            # refreshed when its training text was edited.
            reps=1,
            zone="2",
        )
        active_loads = _ayc_slot_loads_for_totals(
            slot, athlete, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP
        )
        pause_load = next(load for load in active_loads if load.get("zone") == "0")
        self.assertEqual(pause_load["meters"], 2 * 60 * athlete.get_zone_speed_mps()["0"])
        self.assertFalse(any(load.get("zone") == "0" for load in _ayc_slot_loads_for_totals(
            slot, athlete, CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        )))
        from core.stats import athlete_week_stats
        week_start = date.today() - timedelta(days=date.today().weekday())
        weekly = athlete_week_stats(plan, athlete, week_start, CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP)
        self.assertEqual(weekly["zones"]["0"]["distance_m"], round(120 * athlete.get_zone_speed_mps()["0"]))

        segment = slot.segments.get(type="CORE")
        segment.text = "3x1000m ap1"
        segment.save(update_fields=["text"])
        static_loads = _ayc_slot_loads_for_totals(
            slot, athlete, CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        )
        self.assertAlmostEqual(
            next(load for load in static_loads if load.get("zone") == "0")["meters"],
            2 * 60 * athlete.get_zone_speed_mps()["0"],
        )
        static_weekly = athlete_week_stats(plan, athlete, week_start, CoachSettings.PAUSE_MODE_ALWAYS_STATIC)
        self.assertEqual(static_weekly["zones"]["0"]["distance_m"], round(120 * athlete.get_zone_speed_mps()["0"]))

    def test_ayc_edit_clears_watch_actual_loads(self):
        _, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=day,
            slot_index=1,
            source="watch_b",
            watch_loads=[{"zone": "2", "meters": 12600}],
        )
        TrainingSegment.objects.create(
            slot=slot,
            order=1,
            type="CORE",
            text="12.6km z2",
            distance_m=12600,
            norm_distance_m=12600,
            reps=1,
            zone="2",
        )

        response = self.client.post(
            "/athlete/year/",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "slot_text": "5km z1",
                "wu_text": "",
                "mob_text": "",
                "sprint_text": "",
                "core_text": "5km z1",
                "core2_text": "",
                "alt_text": "",
                "cd_text": "",
            },
        )

        self.assertIn(response.status_code, (200, 204))
        slot.refresh_from_db()
        self.assertEqual(slot.source, "planned")
        self.assertEqual(slot.watch_loads, [])
        self.assertEqual(_ayc_slot_session_km(slot, athlete), "5.0")

    def test_ayc_non_main_edit_keeps_actual_main_and_recalculates_edited_wu(self):
        _, plan, athlete = self._user_plan_and_athlete()
        athlete.auto_wucd_enabled = False
        athlete.save(update_fields=["auto_wucd_enabled"])
        day = date.today()
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=day,
            slot_index=1,
            source="watch_b",
            watch_loads=[
                {"segment": "WU", "zone": "1", "meters": 3800, "seconds": 1200},
                {"segment": "CORE", "zone": "2", "meters": 6000, "seconds": 1500},
            ],
        )
        slot.segments.create(type="WU", text="3800m z1", distance_m=3800, norm_distance_m=3800, zone="1")
        slot.segments.create(type="CORE", text="6x1000m z2 p1", distance_m=1000, norm_distance_m=6000, reps=6, zone="2")

        response = self.client.post(
            "/athlete/year/",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "slot_text": "",
                "wu_text": "4800m z1",
                "mob_text": "",
                "sprint_text": "",
                "core_text": "6x1000m z2 p1",
                "core2_text": "",
                "alt_text": "",
                "cd_text": "",
            },
        )

        self.assertIn(response.status_code, (200, 204))
        slot.refresh_from_db()
        self.assertEqual(slot.source, "watch_b")
        self.assertEqual(
            slot.watch_loads,
            [{"segment": "CORE", "zone": "2", "meters": 6000, "seconds": 1500}],
        )
        self.assertEqual(
            _ayc_slot_session_km(slot, athlete, CoachSettings.PAUSE_MODE_ALWAYS_STATIC),
            "10.8",
        )
        core_segment = slot.segments.get(type="CORE")
        wu_segment = slot.segments.get(type="WU")
        self.assertTrue(_watch_segment_loads(core_segment))
        self.assertFalse(_watch_segment_loads(wu_segment))

    def test_ayc_edit_targets_watch_override_when_cell_plan_is_source_plan(self):
        _, source_plan, athlete = self._user_plan_and_athlete()
        flex_plan = TrainingPlan.objects.create(
            owner=source_plan.owner,
            name=f"Flex Planner {source_plan.owner_id}",
        )
        day = date.today()
        watch_slot = TrainingSlot.objects.create(
            plan=flex_plan,
            athlete=athlete,
            date=day,
            slot_index=2,
            source="watch_b",
            watch_loads=[{"zone": "2", "meters": 6500}],
        )
        TrainingSegment.objects.create(
            slot=watch_slot,
            order=1,
            type="CORE",
            text="6x1000m p1",
            distance_m=1000,
            norm_distance_m=6000,
            reps=6,
            zone="2",
        )

        response = self.client.post(
            "/athlete/year/",
            {
                "date": day.isoformat(),
                "slot_index": "2",
                # The AYC cell may submit the underlying source plan id.
                "plan": str(source_plan.id),
                "athlete": str(athlete.id),
                "slot_text": "5km z1",
                "wu_text": "",
                "mob_text": "",
                "sprint_text": "",
                "core_text": "5km z1",
                "core2_text": "",
                "alt_text": "",
                "cd_text": "",
            },
        )

        self.assertIn(response.status_code, (200, 204))
        watch_slot.refresh_from_db()
        self.assertEqual(watch_slot.plan_id, flex_plan.id)
        self.assertEqual(watch_slot.source, "planned")
        self.assertEqual(watch_slot.watch_loads, [])
        self.assertEqual(_ayc_slot_session_km(watch_slot, athlete), "5.0")
        self.assertFalse(
            TrainingSlot.objects.filter(
                plan=source_plan,
                athlete=athlete,
                date=day,
                slot_index=2,
            ).exists()
        )

    def test_ayc_edit_creates_personal_override_for_shared_watch_source(self):
        _, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        shared_watch = TrainingSlot.objects.create(
            plan=plan,
            athlete=None,
            date=day,
            slot_index=1,
            source="watch_b",
            watch_loads=[{"zone": "2", "meters": 6500}],
        )
        TrainingSegment.objects.create(
            slot=shared_watch,
            order=1,
            type="CORE",
            text="6x1000m p1",
            distance_m=1000,
            norm_distance_m=6000,
            reps=6,
            zone="2",
        )

        response = self.client.post(
            "/athlete/year/",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "slot_text": "5km z1",
                "wu_text": "",
                "mob_text": "",
                "sprint_text": "",
                "core_text": "5km z1",
                "core2_text": "",
                "alt_text": "",
                "cd_text": "",
            },
        )

        self.assertIn(response.status_code, (200, 204))
        shared_watch.refresh_from_db()
        personal = TrainingSlot.objects.get(
            plan=plan, athlete=athlete, date=day, slot_index=1
        )
        self.assertEqual(shared_watch.source, "watch_b")
        self.assertEqual(shared_watch.watch_loads[0]["meters"], 6500)
        self.assertEqual(personal.source, "planned")
        self.assertEqual(personal.watch_loads, [])
        self.assertEqual(_ayc_slot_session_km(personal, athlete), "5.0")

    def test_ayc_edit_counts_added_cd_distance_in_planned_total(self):
        _, plan, athlete = self._user_plan_and_athlete()
        day = date.today()

        response = self.client.post(
            "/athlete/year/",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "slot_text": "",
                "wu_text": "3800m z1",
                "mob_text": "",
                "sprint_text": "",
                "core_text": "3x2000m z2 p107 - 2x1000m z2 p40",
                "core2_text": "",
                "alt_text": "",
                "cd_text": "1000m",
            },
        )

        self.assertIn(response.status_code, (200, 204))
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=day, slot_index=1)
        self.assertEqual(_ayc_slot_session_km(slot, athlete, CoachSettings.PAUSE_MODE_ALWAYS_STATIC), "12.8")

    def test_watch_slot_modal_marks_main_confirmation_required(self):
        _, plan, athlete = self._user_plan_and_athlete()
        plan.name = "Flex Planner test"
        plan.save(update_fields=["name"])
        day = date.today()
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=day,
            slot_index=1,
            source="watch_b",
            watch_loads=[{"zone": "2", "meters": 6500}],
        )
        TrainingSegment.objects.create(
            slot=slot,
            order=1,
            type="CORE",
            text="6x1000m p1",
            distance_m=1000,
            norm_distance_m=6000,
            reps=6,
            zone="2",
        )

        response = self.client.get(
            f"/slot-modal/{day:%Y/%m/%d}/1/?plan={plan.id}&athlete={athlete.id}&source=athlete_year"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-watch-slot="1"')

    def test_trainer_planning_print_uses_selected_week_range(self):
        user = get_user_model().objects.create_user(
            username="trainer-print-coach", password="secret", is_staff=True
        )
        plan = TrainingPlan.objects.create(
            owner=user, name="Printable plan", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        self.client.force_login(user)

        response = self.client.get(
            f"/planning/trainer/{plan.id}/?date=2026-10-12&weeks=3"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Print weeks")
        self.assertContains(response, "@page { size: A4 landscape")
        self.assertEqual(response.context["visible_weeks"], 3)
        default = self.client.get(f"/planning/trainer/{plan.id}/")
        self.assertEqual(default.context["visible_weeks"], 12)
        invalid = self.client.get(f"/planning/trainer/{plan.id}/?weeks=invalid")
        self.assertEqual(invalid.context["visible_weeks"], 12)


    def test_dco_print_is_available_after_athlete_selection(self):
        user = get_user_model().objects.create_user(
            username="dco-print-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=user, name="DCO Print Athlete", birth_year=2000, gender="X"
        )
        self.client.force_login(user)

        selection = self.client.get(
            "/coach/daily-overview/?date=2026-10-13&selection=selection"
        )
        result = self.client.get(
            f"/coach/daily-overview/?date=2026-10-13&selection=selection&athletes={athlete.id}&slots=both&ok=1"
        )

        self.assertNotContains(selection, "onclick=\"window.print()\"")
        self.assertNotContains(selection, "Select trains")
        self.assertNotContains(selection, 'value="trains"')
        self.assertContains(selection, 'value="planned_training"')

        legacy = self.client.get("/coach/daily-overview/?selection=trains&ok=1")
        self.assertEqual(legacy.context["selection_mode"], "all")
        self.assertContains(legacy, "DCO Print Athlete")

        self.assertContains(result, "Print")
        self.assertContains(result, "DCO Print Athlete")
        self.assertContains(result, "daily-print-grid")

    def test_dco_selects_athletes_linked_to_a_general_plan(self):
        coach = get_user_model().objects.create_user(username="dco-general", is_staff=True)
        other = get_user_model().objects.create_user(username="dco-general-other", is_staff=True)
        direct, grouped, based, unrelated = [
            Athlete.objects.create(owner=coach, name=name, birth_year=2000, gender="X")
            for name in ("Direct", "Grouped", "Base", "Unrelated")
        ]
        outside = Athlete.objects.create(owner=other, name="Outside", birth_year=2000, gender="X")
        plan = TrainingPlan.objects.create(
            owner=coach, name="Distance General Plan", plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        inaccessible_plan = TrainingPlan.objects.create(
            owner=other, name="Outside General Plan", plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=direct)
        group = Group.objects.create(owner=coach, name="Distance Group")
        group.athletes.add(grouped, outside)
        plan.groups.add(group)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=based, start_month=1, start_day=1, end_month=12, end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block, weekday=0, slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER, trainer_plan=plan,
        )
        self.client.force_login(coach)

        selection = self.client.get("/coach/daily-overview/")
        self.assertContains(selection, '<optgroup label="General Plans">')
        self.assertContains(selection, f'value="plan:{plan.id}"')
        self.assertNotContains(selection, inaccessible_plan.name)

        response = self.client.get("/coach/daily-overview/", {
            "selection": f"plan:{plan.id}", "ok": "1", "athletes": unrelated.id,
        })
        self.assertEqual(
            [row["athlete"] for row in response.context["rows"]], [based, direct, grouped],
        )
        self.assertIn(f"selection=plan%3A{plan.id}", response.context["next_day_url"])
        selector = self.client.get(response.context["selection_url"])
        self.assertContains(selector, f'value="plan:{plan.id}" selected')

    def test_ayc_session_km_includes_running_segments_but_excludes_alternative_and_strength(self):
        _, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=1)
        segment_data = [
            ("WU", "1km z1", 1000, 1, "1"),
            ("SPR", "4*100m", 100, 4, "1"),
            ("CORE", "3km z2", 3000, 1, "2"),
            ("CORE2", "2km z3", 2000, 1, "3"),
            ("CD", "500m z1", 500, 1, "1"),
            ("ALT", "5km z1", 5000, 1, "1"),
        ]
        for order, (segment_type, text, distance_m, reps, zone) in enumerate(segment_data, start=1):
            TrainingSegment.objects.create(
                slot=slot,
                order=order,
                type=segment_type,
                text=text,
                distance_m=distance_m,
                norm_distance_m=distance_m * reps,
                reps=reps,
                zone=zone,
            )

        response = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")
        self.assertEqual(response.status_code, 200)
        current_cell = next(
            cell
            for week in response.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(current_cell["session_km"], "4.9")
        self.assertContains(response, 'class="session-km-label">T 4.9</div>')

        athlete.see_session_km = False
        athlete.save(update_fields=["see_session_km"])
        hidden_response = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")
        self.assertNotContains(hidden_response, '<div class="session-km-label">')

    def test_ayc_active_pause_appears_in_session_km_and_z1_total(self):
        coach, plan, athlete = self._user_plan_and_athlete()
        CoachSettings.objects.create(
            user=coach,
            pause_mode=CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP,
        )
        day = date.today()
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            order=1,
            type="CORE",
            text="3x1000m z2 p1",
            distance_m=1000,
            norm_distance_m=3000,
            reps=3,
            zone="2",
        )

        response = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")
        cell = next(
            cell
            for week in response.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        week = next(week for week in response.context["week_rows"] if week["week_start"] <= day <= week["week_end"])
        self.assertEqual(cell["session_km"], "3.3")
        self.assertEqual(week["sum_z1_km"], "0.3")

        athlete.pause_mode = CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        athlete.save(update_fields=["pause_mode"])
        overridden = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")
        overridden_cell = next(
            cell
            for week in overridden.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(overridden_cell["session_km"], "3.0")

    def test_coach_session_km_is_shared_by_flex_and_dco(self):
        coach = get_user_model().objects.create_user(
            username="coach-session-km",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Coach Session KM Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Coach session km plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        day = date.today()
        slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
        for order, segment_type, text, distance_m in (
            (1, "WU", "1km z1", 1000),
            (2, "CORE", "3km z2", 3000),
            (3, "ALT", "5km z1", 5000),
        ):
            TrainingSegment.objects.create(
                slot=slot,
                order=order,
                type=segment_type,
                text=text,
                distance_m=distance_m,
                norm_distance_m=distance_m,
                zone="1" if segment_type != "CORE" else "2",
            )
        TrainingSegment.objects.create(
            slot=slot,
            order=4,
            type="CORE2",
            text="3x100m p1",
            distance_m=100,
            norm_distance_m=300,
            reps=3,
            zone="2",
        )
        settings = CoachSettings.objects.create(
            user=coach,
            see_session_km=True,
            pause_mode=CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP,
        )
        self.client.force_login(coach)

        week_start = day - timedelta(days=day.weekday())
        flex = self.client.get(
            f"/flex-planner/?start={week_start.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for cell in flex.context["week_rows"][0]["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["session_km"], "4.0")
        self.assertContains(flex, "flex-session-km-label")
        self.assertContains(flex, 'data-flex-pause-mode="active_unless_pp"')

        dco = self.client.get(
            f"/coach/daily-overview/?date={day.isoformat()}&selection=all&slots=am&ok=1"
        )
        self.assertEqual(dco.context["rows"][0]["session_km1"], "4.0")
        self.assertContains(dco, "daily-session-km-label")

        settings.see_session_km = False
        settings.save(update_fields=["see_session_km"])
        hidden_flex = self.client.get(
            f"/flex-planner/?start={week_start.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        hidden_cell = next(
            cell
            for cell in hidden_flex.context["week_rows"][0]["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(hidden_cell["session_km"], "")
        self.assertNotContains(hidden_flex, '<div class="flex-session-km-label')

        hidden_dco = self.client.get(
            f"/coach/daily-overview/?date={day.isoformat()}&selection=all&slots=am&ok=1"
        )
        self.assertEqual(hidden_dco.context["rows"][0]["session_km1"], "")
        self.assertNotContains(hidden_dco, '<div class="daily-session-km-label')

    def test_existing_trainer_plan_pm_pauses_follow_coach_mode_in_flex(self):
        coach = get_user_model().objects.create_user(
            username="coach-pm-pauses", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="PM Pause Athlete", birth_year=2000, gender="X"
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="PM pause trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        day = date.today()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
        )
        slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=2)
        TrainingSegment.objects.create(
            slot=slot, order=1, type="WU", text="3800m z1",
            distance_m=3800, norm_distance_m=3800, zone="1",
        )
        TrainingSegment.objects.create(
            slot=slot, order=2, type="CORE",
            text="4*1200m z2>z3 p2 (5:30-->5:00)",
            distance_m=1200, norm_distance_m=4800, reps=1, zone="2",
        )
        settings = CoachSettings.objects.create(
            user=coach, pause_mode=CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        )
        self.client.force_login(coach)
        week_start = day - timedelta(days=day.weekday())
        url = f"/flex-planner/?start={week_start.isoformat()}&weeks=1&athletes={athlete.id}"

        static = self.client.get(url)
        static_cell = next(
            cell for cell in static.context["week_rows"][0]["athlete_rows"][0]["pm_cells"]
            if cell["day"] == day
        )
        self.assertEqual(static_cell["session_km"], "8.6")

        settings.pause_mode = CoachSettings.PAUSE_MODE_ACTIVE_UNLESS_PP
        settings.save(update_fields=["pause_mode"])
        active = self.client.get(url)
        active_cell = next(
            cell for cell in active.context["week_rows"][0]["athlete_rows"][0]["pm_cells"]
            if cell["day"] == day
        )
        self.assertGreater(float(active_cell["session_km"]), float(static_cell["session_km"]))
        self.assertContains(active, '<tr data-flex-pause-mode="active_unless_pp">')
        self.assertFalse(TrainingSlot.objects.filter(athlete=athlete, date=day).exists())

        # Existing trainer-plan sessions in either half of the day must also
        # count an explicitly active `ap` when ordinary `p` is static.
        AthleteBasePlanningSlot.objects.create(
            block=block, weekday=day.weekday(), slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER, trainer_plan=plan,
        )
        am_slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
        TrainingSegment.objects.create(
            slot=am_slot, order=1, type="CORE", text="3*1000m z2 ap=50m",
            distance_m=1000, norm_distance_m=3000, reps=1, zone="2",
        )
        pm_main = slot.segments.get(type="CORE")
        pm_main.text = "4*1200m z2>z3 ap2 (5:30-->5:00)"
        pm_main.save(update_fields=["text"])
        settings.pause_mode = CoachSettings.PAUSE_MODE_ALWAYS_STATIC
        settings.save(update_fields=["pause_mode"])
        explicit = self.client.get(url)
        athlete_row = explicit.context["week_rows"][0]["athlete_rows"][0]
        am_cell = next(cell for cell in athlete_row["am_cells"] if cell["day"] == day)
        pm_cell = next(cell for cell in athlete_row["pm_cells"] if cell["day"] == day)
        self.assertEqual(am_cell["session_km"], "3.1")
        self.assertGreater(float(pm_cell["session_km"]), float(static_cell["session_km"]))
        self.assertContains(explicit, '<tr data-flex-pause-mode="always_static">')

    def test_ayc_current_week_totals_show_evaluated_amounts(self):
        user, plan, athlete = self._user_plan_and_athlete()
        day = date.today() - timedelta(days=date.today().weekday())
        for slot_index, km in ((1, 4), (2, 6)):
            slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=slot_index)
            TrainingSegment.objects.create(slot=slot, order=1, type="CORE", text=f"{km}km Z1",
                                           distance_m=km*1000, norm_distance_m=km*1000, zone="1")
            TrainingSegment.objects.create(slot=slot, order=2, type="ALT", text="20' Z2", duration_s=1200, zone="2")
            TrainingSegment.objects.create(slot=slot, order=3, type="CORE2", text="15 min")
        AthleteDayCheck.objects.create(athlete=athlete, date=day, slot_index=1, updated_by=user,
                                       status=AthleteDayCheck.STATUS_DONE_AS_PLANNED)
        response = self.client.get(f"/athlete/year/?start={day-timedelta(days=7)}&athlete={athlete.id}")
        self.assertContains(response, "T 4.0/10.0", count=2)
        weekly = response.context["week_rows"]
        self.assertFalse(weekly[0]["show_evaluated_totals"])
        self.assertEqual(weekly[1]["evaluated_alt"]["z2"], 20)
        self.assertEqual(weekly[1]["evaluated_alt"]["z7"], 15)
        self.assertEqual(weekly[1]["alt_z7_min"], 30)
        self.assertFalse(weekly[2]["show_evaluated_totals"])

    def test_ayc_week_totals_exclude_not_done_running_and_alternative_load(self):
        user, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        not_done_slot = TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=day, slot_index=1
        )
        TrainingSegment.objects.create(
            slot=not_done_slot,
            order=1,
            type="CORE",
            text="5km z1",
            distance_m=5000,
            norm_distance_m=5000,
            zone="1",
        )
        TrainingSegment.objects.create(
            slot=not_done_slot,
            order=2,
            type="ALT",
            text="30' z1",
            duration_s=1800,
            zone="1",
        )
        completed_slot = TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=day, slot_index=2
        )
        TrainingSegment.objects.create(
            slot=completed_slot,
            order=1,
            type="CORE",
            text="2km z2",
            distance_m=2000,
            norm_distance_m=2000,
            zone="2",
        )
        TrainingSegment.objects.create(
            slot=completed_slot,
            order=2,
            type="ALT",
            text="10' z2 // 3x 8' z4",
            duration_s=2040,
            zone="2",
        )
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=day,
            slot_index=1,
            status=AthleteDayCheck.STATUS_NOT_DONE,
            updated_by=user,
        )

        response = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}")

        self.assertEqual(response.status_code, 200)
        week = next(row for row in response.context["week_rows"] if row["week_start"] <= day <= row["week_end"])
        self.assertEqual(week["sum_tot_km"], "2.0")
        self.assertEqual(week["alt_z1_min"], 0)
        self.assertEqual(week["alt_z2_min"], 10)
        self.assertEqual(week["alt_z4_min"], 24)
        cell = next(cell for row in response.context['week_rows'] for cell in row['cells2'] if cell['day']==day)
        self.assertEqual(cell['session_alt_zones'],[{'zone':'2','minutes':'10'}, {'zone':'4','minutes':'24'}])
        self.assertContains(response,'class="session-alt-label">A</span>')
        self.assertContains(response,'class="session-zone-pill session-zone-z2" title="Alternative Z2: 10 min">10</span>')
        self.assertContains(response,'class="session-zone-pill session-zone-z4" title="Alternative Z4: 24 min">24</span>')

        self.assertContains(response,'ALT Z2 0/10 min')
        self.assertContains(response,'ALT Z4 0/24 min')
        self.assertNotContains(response,'ALT Z1 0/30 min')

    def test_base_planning_autosave_allows_intermediate_overlapping_blocks(self):
        user, _, athlete = self._user_plan_and_athlete()
        block1 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )
        block2 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 2",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=2,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "autosave": "1",
                "block_id": [str(block1.id), str(block2.id)],
                f"block_{block1.id}_label": "Winter",
                f"block_{block1.id}_start": "01-01",
                f"block_{block1.id}_end": "30-06",
                f"block_{block2.id}_label": "Summer",
                f"block_{block2.id}_start": "01-01",
                f"block_{block2.id}_end": "31-12",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200)
        future_blocks = list(AthleteBasePlanningBlock.objects.filter(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        ).order_by("sort_order"))
        self.assertEqual(len(future_blocks), 2)
        self.assertEqual((future_blocks[0].start_month, future_blocks[0].start_day, future_blocks[0].end_month, future_blocks[0].end_day), (1, 1, 6, 30))
        self.assertEqual((future_blocks[1].start_month, future_blocks[1].start_day, future_blocks[1].end_month, future_blocks[1].end_day), (1, 1, 12, 31))

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "autosave": "1",
                "block_id": [str(block1.id), str(block2.id)],
                f"block_{block1.id}_label": "Winter",
                f"block_{block1.id}_start": "01-01",
                f"block_{block1.id}_end": "30-06",
                f"block_{block2.id}_label": "Summer",
                f"block_{block2.id}_start": "01-07",
                f"block_{block2.id}_end": "31-12",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200)
        future_block2 = AthleteBasePlanningBlock.objects.get(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
            sort_order=2,
        )
        self.assertEqual((future_block2.start_month, future_block2.start_day, future_block2.end_month, future_block2.end_day), (7, 1, 12, 31))

    def test_base_planning_form_autosave_persists_slot_and_block_fields(self):
        _, _, athlete = self._user_plan_and_athlete()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Original",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )
        slot = AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_REST,
        )

        response = self.client.post(
            f"/planning/base/?athlete={athlete.id}",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "autosave": "1",
                "block_id": [str(block.id)],
                f"block_{block.id}_label": "Autosaved block",
                f"block_{block.id}_start": "01-01",
                f"block_{block.id}_end": "31-12",
                f"slot_{slot.id}_mode": AthleteBasePlanningSlot.MODE_TRAINING,
                f"slot_{slot.id}_training_text": "CORE=5 km z2",
                f"slot_{slot.id}_trainer_plan": "",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(response.json(), {"ok": True})
        editable_block = AthleteBasePlanningBlock.objects.get(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            effective_from=date.today() + timedelta(days=1),
        )
        self.assertEqual(editable_block.label, "Autosaved block")
        editable_slot = editable_block.slots.get(weekday=0, slot_index=1)
        self.assertEqual(editable_slot.mode, AthleteBasePlanningSlot.MODE_TRAINING)
        self.assertEqual(editable_slot.training_text, "CORE=5 km z2")

    def test_base_planning_slot_autosave_uses_full_form_save_path(self):
        user, _, athlete = self._user_plan_and_athlete()
        strength_plan = TrainingPlan.objects.create(
            owner=user,
            name="CORE Atverni",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        layout_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Layout block",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )
        AthleteBasePlanningSlot.objects.create(
            block=layout_block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=strength_plan,
        )
        page = self.client.get(f"/planning/base/?athlete={athlete.id}")

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'action="/planning/base/" id="basePlanningForm"')
        self.assertContains(page, 'const autosaveUrl = "/planning/base/";')
        self.assertContains(page, "const data = new FormData(planningForm);")
        self.assertContains(page, 'data.set("action", "save");')
        self.assertNotContains(page, 'data.set("action", "autosave_slot");')
        self.assertContains(page, 'class="base-action-bar')
        self.assertContains(page, 'class="base-block')
        self.assertContains(page, 'class="base-block-summary-meta"')
        self.assertContains(page, '>Actions</button>')
        self.assertContains(page, 'class="base-period-arrow"')
        self.assertContains(page, "Strength Atverni")
        self.assertNotContains(page, ">CORE Atverni<")

    def test_base_planning_block_copy_keeps_slots(self):
        user, plan, athlete = self._user_plan_and_athlete()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Winter",
            start_month=1,
            start_day=1,
            end_month=3,
            end_day=31,
            sort_order=1,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=1,
            slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="CORE=5 km z2",
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": f"copy_block:{block.id}",
            },
        )

        self.assertEqual(response.status_code, 302)
        copied = AthleteBasePlanningBlock.objects.get(athlete=athlete, label="Block 2")
        self.assertEqual((copied.start_month, copied.start_day, copied.end_month, copied.end_day), (1, 1, 3, 31))
        copied_slots = {
            (slot.weekday, slot.slot_index): slot
            for slot in copied.slots.all()
        }
        self.assertEqual(copied_slots[(0, 1)].mode, AthleteBasePlanningSlot.MODE_TRAINER)
        self.assertEqual(copied_slots[(0, 1)].trainer_plan, plan)
        self.assertEqual(copied_slots[(1, 2)].mode, AthleteBasePlanningSlot.MODE_TRAINING)
        self.assertEqual(copied_slots[(1, 2)].training_text, "CORE=5 km z2")

    def test_base_planning_autosave_does_not_delete_blocks(self):
        user, _, athlete = self._user_plan_and_athlete()
        block1 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=6,
            end_day=30,
            sort_order=1,
        )
        block2 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 2",
            start_month=7,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=2,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "autosave": "1",
                "block_id": [str(block1.id), str(block2.id)],
                "delete_block": [str(block2.id)],
                f"block_{block1.id}_label": "Block 1",
                f"block_{block1.id}_start": "01-01",
                f"block_{block1.id}_end": "30-06",
                f"block_{block2.id}_label": "Block 2",
                f"block_{block2.id}_start": "01-07",
                f"block_{block2.id}_end": "31-12",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(AthleteBasePlanningBlock.objects.filter(id=block2.id).exists())

    def test_base_planning_add_block_uses_posted_previous_end_date(self):
        user, plan, athlete = self._user_plan_and_athlete()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "add_block",
                "block_id": [str(block.id)],
                f"block_{block.id}_label": "Block 1",
                f"block_{block.id}_start": "01-01",
                f"block_{block.id}_end": "30-06",
            },
        )

        self.assertEqual(response.status_code, 302)
        blocks = list(AthleteBasePlanningBlock.objects.filter(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        ).order_by("sort_order"))
        self.assertEqual(len(blocks), 2)
        self.assertEqual((blocks[0].start_month, blocks[0].start_day, blocks[0].end_month, blocks[0].end_day), (1, 1, 6, 30))
        self.assertEqual((blocks[1].start_month, blocks[1].start_day, blocks[1].end_month, blocks[1].end_day), (7, 1, 12, 31))

    def test_base_planning_delete_block_button_deletes_immediately(self):
        user, _, athlete = self._user_plan_and_athlete()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Delete me",
            start_month=1,
            start_day=1,
            end_month=6,
            end_day=30,
            sort_order=1,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": f"delete_block:{block.id}",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(AthleteBasePlanningBlock.objects.filter(id=block.id).exists())
        self.assertFalse(AthleteBasePlanningBlock.objects.filter(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        ).exists())

    def test_base_planning_save_does_not_copy_even_with_copy_id_present(self):
        user, _, athlete = self._user_plan_and_athlete()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "copy_block_id": str(block.id),
                "block_id": [str(block.id)],
                f"block_{block.id}_label": "Saved label",
                f"block_{block.id}_start": "01-01",
                f"block_{block.id}_end": "31-12",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(AthleteBasePlanningBlock.objects.filter(athlete=athlete).count(), 2)
        future_block = AthleteBasePlanningBlock.objects.get(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        )
        self.assertEqual(future_block.label, "Saved label")
        block.refresh_from_db()
        self.assertEqual(block.label, "Block 1")

    def test_base_planning_add_block_rejects_after_year_end(self):
        user, _, athlete = self._user_plan_and_athlete()
        AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=1,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "add_block",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Cannot add a block")
        self.assertEqual(AthleteBasePlanningBlock.objects.filter(athlete=athlete).count(), 1)

    def test_base_planning_manual_save_keeps_block_dates(self):
        user, _, athlete = self._user_plan_and_athlete()
        block1 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 1",
            start_month=1,
            start_day=1,
            end_month=6,
            end_day=30,
            sort_order=1,
        )
        block2 = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Block 2",
            start_month=7,
            start_day=1,
            end_month=12,
            end_day=31,
            sort_order=2,
        )

        response = self.client.post(
            "/planning/base/",
            {
                "athlete_id": str(athlete.id),
                "kind": AthleteBasePlanningBlock.KIND_BASE,
                "action": "save",
                "block_id": [str(block1.id), str(block2.id)],
                f"block_{block1.id}_label": "Early",
                f"block_{block1.id}_start": "01-01",
                f"block_{block1.id}_end": "31-05",
                f"block_{block2.id}_label": "Late",
                f"block_{block2.id}_start": "01-06",
                f"block_{block2.id}_end": "31-12",
            },
        )

        self.assertEqual(response.status_code, 200)
        future_blocks = list(AthleteBasePlanningBlock.objects.filter(
            athlete=athlete,
            effective_from=date.today() + timedelta(days=1),
        ).order_by("sort_order"))
        self.assertEqual((future_blocks[0].start_month, future_blocks[0].start_day, future_blocks[0].end_month, future_blocks[0].end_day), (1, 1, 5, 31))
        self.assertEqual((future_blocks[1].start_month, future_blocks[1].start_day, future_blocks[1].end_month, future_blocks[1].end_day), (6, 1, 12, 31))

    def test_cd_is_saved_after_all_split_core_segments(self):
        user = get_user_model().objects.create_user(
            username="coach",
            password="secret",
        )
        plan = TrainingPlan.objects.create(owner=user, name="Plan")
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-modal/2026/01/05/1/?plan={plan.id}",
            {
                "plan": str(plan.id),
                "core_text": "1000m z3 // 1000m z4 // 1000m z5",
                "cd_text": "10min z1",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, date="2026-01-05", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))

        self.assertEqual([seg.type for seg in segments], ["CORE", "CORE", "CORE", "CD"])
        cd_order = next(seg.order for seg in segments if seg.type == "CD")
        core_orders = [seg.order for seg in segments if seg.type == "CORE"]
        self.assertGreater(cd_order, max(core_orders))

    def test_auto_wucd_is_applied_when_core_is_present(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/slot-modal/2026/01/06/1/?plan={plan.id}&athlete={athlete.id}",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-06", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].text, "1500m z0")
        self.assertEqual(segments[-1].text, "1000m z0")

    def test_auto_wucd_is_not_applied_without_core(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/slot-modal/2026/01/07/1/?plan={plan.id}&athlete={athlete.id}",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "mob_text": "drills",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-07", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["MOB"])

    def test_auto_wucd_is_not_applied_when_any_main_contains_z1(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/slot-modal/2026/01/09/1/?plan={plan.id}&athlete={athlete.id}",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "core_text": "1000m z1 // 1000m z2",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-09", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["CORE", "CORE"])

    def test_auto_wucd_is_applied_for_z2_only_main(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/slot-modal/2026/01/11/1/?plan={plan.id}&athlete={athlete.id}",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "core_text": "40min z2",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-11", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])

    def test_flex_can_copy_training_from_athlete_base_week(self):
        user = get_user_model().objects.create_user(
            username="base-copy-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Base Copy Athlete",
            birth_year=2000,
            gender="X",
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name="Flex Planner base copy")
        trainer_plan = TrainingPlan.objects.create(owner=user, name="Base copy trainer plan")
        shared = TrainingSlot.objects.create(plan=trainer_plan, date="2026-01-05", slot_index=1)
        shared.segments.create(type="CORE", text="10 km Z1")
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="WU=1000m z1\nCORE=6*400m z4\nCD=1000m z1",
        )
        AthleteBasePlanningSlot.objects.create(
            block=block, weekday=0, slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER, trainer_plan=trainer_plan,
        )
        self.client.force_login(user)

        page = self.client.get(f"/flex-planner/?start=2026-01-05&weeks=1&athletes={athlete.id}")
        copy_url = f"/slot-copy/2026/01/05/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        self.assertContains(page, f'data-flex-copy-url="{copy_url}"')
        self.assertNotContains(
            page, f'/slot-copy/2026/01/05/1/?plan={trainer_plan.id}&athlete={athlete.id}&source=flex'
        )
        copy_response = self.client.post(copy_url)
        self.assertEqual(copy_response.status_code, 200)
        clipboard = self.client.session.get("training_clipboard")
        self.assertEqual([item["type"] for item in clipboard["segments"]], ["WU", "CORE", "CD"])

        paste_response = self.client.post(
            f"/slot-paste/2026/01/06/2/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=flex_plan, athlete=athlete, date="2026-01-06", slot_index=2)
        self.assertEqual(
            [segment.text for segment in slot.segments.order_by("order", "id")],
            ["1000m z1", "6*400m z4", "1000m z1"],
        )

    def test_flex_modal_prefills_base_individual_training(self):
        user = get_user_model().objects.create_user(
            username="base-modal-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Base Modal Athlete",
            birth_year=2000,
            gender="X",
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=3,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="WU=1000m z1\nCORE=6*400m z4\nCD=1000m z1",
        )
        self.client.force_login(user)

        response = self.client.get(
            f"/slot-modal/2026/09/24/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1000m z1")
        self.assertContains(response, "6*400m z4")
        self.assertEqual(response.context["wu_text"], "1000m z1")
        self.assertEqual(response.context["core_text"], "6*400m z4")
        self.assertEqual(response.context["cd_text"], "1000m z1")

    def test_flex_modal_uses_current_effective_base_individual_training(self):
        user = get_user_model().objects.create_user(
            username="base-modal-effective-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Effective Base Modal Athlete",
            birth_year=2000,
            gender="X",
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        old_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            effective_from=date(2025, 1, 1),
        )
        AthleteBasePlanningSlot.objects.create(
            block=old_block,
            weekday=3,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="CORE=Old plan 10 km z1",
        )
        current_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            effective_from=date(2026, 1, 1),
        )
        AthleteBasePlanningSlot.objects.create(
            block=current_block,
            weekday=3,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="WU=1000m z1\nCORE=Current plan 8*400m z4\nCD=800m z1",
        )
        self.client.force_login(user)

        flex_response = self.client.get(
            f"/flex-planner/?start=2026-09-21&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_response.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == date(2026, 9, 24)
        )
        self.assertEqual(flex_cell["slot"].core_text(), "Current plan 8*400m z4")

        response = self.client.get(
            f"/slot-modal/2026/09/24/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["wu_text"], "1000m z1")
        self.assertEqual(response.context["core_text"], "Current plan 8*400m z4")
        self.assertEqual(response.context["cd_text"], "800m z1")

    def test_flex_modal_prefers_individual_base_training_over_assigned_trainer_plan(self):
        user = get_user_model().objects.create_user(
            username="base-modal-vs-trainer-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Individual Base Training Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="Assigned Trainer Plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=trainer_plan, athlete=athlete)
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        day = date(2026, 9, 24)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
            effective_from=date(2026, 1, 1),
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="WU=800m z1\nCORE=Individual 6*500m z3\nCD=600m z1",
        )
        trainer_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=day,
            slot_index=1,
        )
        trainer_slot.segments.create(type="CORE", text="Trainer plan 10 km z1", order=0)
        self.client.force_login(user)

        flex_page = self.client.get(
            f"/flex-planner/?start=2026-09-21&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["slot"].core_text(), "Individual 6*500m z3")

        response = self.client.get(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/"
            f"?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["wu_text"], "800m z1")
        self.assertEqual(response.context["core_text"], "Individual 6*500m z3")
        self.assertEqual(response.context["cd_text"], "600m z1")

    def test_flex_modal_prefills_training_from_source_plan_before_override(self):
        user = get_user_model().objects.create_user(
            username="source-plan-modal-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Source Plan Modal Athlete",
            birth_year=2000,
            gender="X",
        )
        source_plan = TrainingPlan.objects.create(owner=user, name="Visible source plan")
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        slot = TrainingSlot.objects.create(
            plan=source_plan,
            date=date(2026, 9, 24),
            slot_index=1,
        )
        TrainingSegment.objects.create(
            slot=slot,
            type="CORE",
            text="8 km z2",
            zone="2",
            distance_m=8000,
            norm_distance_m=8000,
        )
        self.client.force_login(user)

        response = self.client.get(
            f"/slot-modal/2026/09/24/1/?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "8 km z2")

    def test_flex_modal_exposes_reset_for_empty_override(self):
        user = get_user_model().objects.create_user(
            username="empty-override-reset-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Empty Override Athlete",
            birth_year=2000,
            gender="X",
        )
        source_plan = TrainingPlan.objects.create(owner=user, name="Reset source plan")
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        source_slot = TrainingSlot.objects.create(
            plan=source_plan,
            date=date(2026, 9, 24),
            slot_index=1,
        )
        TrainingSegment.objects.create(
            slot=source_slot,
            type="CORE",
            text="8 km z2",
            zone="2",
            distance_m=8000,
            norm_distance_m=8000,
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        empty_override = TrainingSlot.objects.create(
            plan=flex_plan,
            athlete=athlete,
            date=date(2026, 9, 24),
            slot_index=1,
        )
        self.client.force_login(user)

        response = self.client.get(
            f"/slot-modal/2026/09/24/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Reset to plan")

        reset_response = self.client.post(
            f"/slot-reset-override/2026/09/24/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(reset_response.status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(id=empty_override.id).exists())

    def test_flex_reset_resolves_personal_plan_when_modal_points_to_source_plan(self):
        user = get_user_model().objects.create_user(
            username="source-reset-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(owner=user, name="Source Reset Athlete", birth_year=2000, gender="X")
        source_plan = TrainingPlan.objects.create(owner=user, name="Source reset plan")
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        empty_override = TrainingSlot.objects.create(
            plan=flex_plan, athlete=athlete, date=date(2026, 9, 24), slot_index=1
        )
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-reset-override/2026/09/24/1/?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(id=empty_override.id).exists())

    def test_direct_flex_modal_reset_fallback_removes_override(self):
        user = get_user_model().objects.create_user(
            username="direct-reset-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(owner=user, name="Direct Reset Athlete", birth_year=2000, gender="X")
        source_plan = TrainingPlan.objects.create(owner=user, name="Direct source plan")
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        empty_override = TrainingSlot.objects.create(
            plan=flex_plan, athlete=athlete, date=date(2026, 9, 24), slot_index=1
        )
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-modal/2026/09/24/1/?plan={source_plan.id}&athlete={athlete.id}&source=flex",
            {"action": "reset_to_plan", "plan": str(source_plan.id), "athlete": str(athlete.id), "source": "flex"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(id=empty_override.id).exists())

    def test_flex_hides_empty_trainer_plan_from_base_planning(self):
        user = get_user_model().objects.create_user(
            username="empty-trainer-base-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Empty Trainer Base Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="Empty trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        block = AthleteBasePlanningBlock.objects.get(athlete=athlete)
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=3,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        TrainingSlot.objects.create(
            plan=trainer_plan,
            date=date(2026, 9, 24),
            slot_index=1,
        )
        self.client.force_login(user)

        response = self.client.get(
            f"/flex-planner/?start=2026-09-21&weeks=1&athletes={athlete.id}"
        )

        self.assertEqual(response.status_code, 200)
        target_cell = response.context["week_rows"][0]["athlete_rows"][0]["am_cells"][3]
        self.assertIsNone(target_cell["slot"])

    def test_flex_uses_base_planning_trainer_plan_for_each_daypart(self):
        user = get_user_model().objects.create_user(
            username="mixed-trainer-base-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user, name="Mixed Trainer Base Athlete", birth_year=2000, gender="X"
        )
        first_plan = TrainingPlan.objects.create(
            owner=user, name="A CORE", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        second_plan = TrainingPlan.objects.create(
            owner=user, name="B MILA", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block, weekday=0, slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER, trainer_plan=first_plan,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block, weekday=1, slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER, trainer_plan=second_plan,
        )
        monday_slot = TrainingSlot.objects.create(
            plan=first_plan, date=date(2026, 10, 12), slot_index=2
        )
        monday_slot.segments.create(type="CORE", text="40' z1", order=0)
        TrainingSlot.objects.create(
            plan=first_plan, date=date(2026, 10, 13), slot_index=2
        )
        tuesday_slot = TrainingSlot.objects.create(
            plan=second_plan, date=date(2026, 10, 13), slot_index=2
        )
        tuesday_slot.segments.create(type="CORE", text="5*1000m z3", order=0)
        self.client.force_login(user)

        response = self.client.get(
            f"/flex-planner/?start=2026-10-12&weeks=1&athletes={athlete.id}"
        )

        self.assertEqual(response.status_code, 200)
        pm_cells = response.context["week_rows"][0]["athlete_rows"][0]["pm_cells"]
        self.assertEqual(pm_cells[0]["slot"].core_text(), "40' z1")
        self.assertEqual(pm_cells[0]["plan_id"], first_plan.id)
        self.assertEqual(pm_cells[1]["slot"].core_text(), "5*1000m z3")
        self.assertEqual(pm_cells[1]["plan_id"], second_plan.id)

    def test_flex_keeps_trainer_plan_id_for_copying_source_training(self):
        user = get_user_model().objects.create_user(
            username="trainer-source-copy-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Trainer Source Copy Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="Trainer source plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        source_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=date(2026, 10, 12),
            slot_index=1,
        )
        source_slot.segments.create(type="CORE", text="1200m z2", order=0)
        self.client.force_login(user)

        response = self.client.get(
            f"/flex-planner/?start=2026-10-12&weeks=1&athletes={athlete.id}"
        )

        self.assertEqual(response.status_code, 200)
        target_cell = response.context["week_rows"][0]["athlete_rows"][0]["am_cells"][0]
        self.assertEqual(target_cell["plan_id"], trainer_plan.id)

        copy_response = self.client.post(
            f"/slot-copy/2026/10/12/1/?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200)
        clipboard = self.client.session.get("training_clipboard")
        self.assertEqual(clipboard["segments"][0]["text"], "1200m z2")

    def test_flex_shows_same_base_trainer_plan_for_multiple_athletes(self):
        user = get_user_model().objects.create_user(
            username="multi-base-flex-coach",
            password="secret",
            is_staff=True,
        )
        athletes = [
            Athlete.objects.create(owner=user, name=f"Multi Base Athlete {index}", birth_year=2000, gender="X")
            for index in (1, 2)
        ]
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="Shared base trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 12),
        )
        day = date(2026, 10, 13)
        source_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=day,
            slot_index=2,
        )
        source_slot.segments.create(type="CORE", text="1600m z2", zone="2", order=1)
        for athlete in athletes:
            block = AthleteBasePlanningBlock.objects.create(
                athlete=athlete,
                planning_kind=AthleteBasePlanningBlock.KIND_BASE,
                start_month=1,
                start_day=1,
                end_month=12,
                end_day=31,
            )
            AthleteBasePlanningSlot.objects.create(
                block=block,
                weekday=day.weekday(),
                slot_index=2,
                mode=AthleteBasePlanningSlot.MODE_TRAINER,
                trainer_plan=trainer_plan,
            )

        self.client.force_login(user)
        response = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athletes[0].id}&athletes={athletes[1].id}"
        )
        self.assertEqual(response.status_code, 200)
        rows = response.context["week_rows"][0]["athlete_rows"]
        self.assertEqual(len(rows), 2)
        for row in rows:
            cell = next(cell for cell in row["pm_cells"] if cell["day"] == day)
            self.assertIsNotNone(cell["slot"])
            self.assertEqual(cell["slot"].core_text(), "1600m z2")

    def test_group_auto_wucd_is_applied_for_base_plan_training(self):
        user = get_user_model().objects.create_user(
            username="groupcoach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Group Athlete",
            birth_year=2000,
            gender="X",
        )
        group = Group.objects.create(
            owner=user,
            name="Group",
            auto_wucd_enabled=True,
            auto_wu_m=1200,
            auto_cd_m=800,
        )
        group.athletes.add(athlete)
        plan = TrainingPlan.objects.create(owner=user, name="Group Plan")
        plan.groups.add(group)
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-modal/2026/01/10/1/?plan={plan.id}",
            {
                "plan": str(plan.id),
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete__isnull=True, date="2026-01-10", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].text, "1200m z0")
        self.assertEqual(segments[-1].text, "800m z0")

    def test_athlete_auto_wucd_overrides_group_base_training(self):
        user = get_user_model().objects.create_user(
            username="mixedcoach",
            password="secret",
            is_staff=True,
        )
        group = Group.objects.create(
            owner=user,
            name="Mixed Group",
            auto_wucd_enabled=True,
            auto_wu_m=700,
            auto_cd_m=700,
        )
        group_athlete = Athlete.objects.create(
            owner=user,
            name="Group Setting Athlete",
            birth_year=2000,
            gender="X",
        )
        athlete_setting_athlete = Athlete.objects.create(
            owner=user,
            name="Athlete Setting Athlete",
            birth_year=2000,
            gender="X",
            auto_wucd_enabled=True,
            auto_wu_m=1500,
            auto_cd_m=1000,
        )
        group.athletes.add(group_athlete, athlete_setting_athlete)
        plan = TrainingPlan.objects.create(owner=user, name="Mixed Plan")
        plan.groups.add(group)
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-modal/2026/01/11/1/?plan={plan.id}",
            {
                "plan": str(plan.id),
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        base_slot = TrainingSlot.objects.get(plan=plan, athlete__isnull=True, date="2026-01-11", slot_index=1)
        base_segments = list(base_slot.segments.order_by("order", "id"))
        self.assertEqual(base_segments[0].text, "700m z0")
        self.assertEqual(base_segments[-1].text, "700m z0")

        athlete_slot = TrainingSlot.objects.get(plan=plan, athlete=athlete_setting_athlete, date="2026-01-11", slot_index=1)
        athlete_segments = list(athlete_slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in athlete_segments], ["WU", "CORE", "CD"])
        self.assertEqual(athlete_segments[0].text, "1500m z0")
        self.assertEqual(athlete_segments[-1].text, "1000m z0")
        self.assertFalse(TrainingSlot.objects.filter(plan=plan, athlete=group_athlete, date="2026-01-11", slot_index=1).exists())

    def test_athlete_year_can_create_training_without_existing_slot(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/athlete/year/?year=2026&athlete={athlete.id}",
            {
                "date": "2026-01-08",
                "slot_index": "1",
                "plan": str(plan.id),
                "slot_text": "1000m z3",
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-08", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[1].text, "1000m z3")

    def test_athlete_year_wucd_distance_without_zone_defaults_to_z0(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/athlete/year/?year=2026&athlete={athlete.id}",
            {
                "date": "2026-01-08",
                "slot_index": "1",
                "plan": str(plan.id),
                "wu_text": "1000m",
                "slot_text": "1000m z3",
                "core_text": "1000m z3",
                "cd_text": "800m",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-08", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].text, "1000m")
        self.assertEqual(segments[0].zone, "0")
        self.assertEqual(segments[0].distance_m, 1000)
        self.assertEqual(segments[-1].text, "800m")
        self.assertEqual(segments[-1].zone, "0")
        self.assertEqual(segments[-1].distance_m, 800)

    def test_athlete_year_keeps_race_calendar_main_with_manual_wucd(self):
        user, plan, athlete = self._user_plan_and_athlete()
        race_day = date(2026, 11, 14)
        race = RaceEvent.objects.create(owner=user, name="Calendar 7K", date=race_day)
        distance = RaceEventDistance.objects.create(race=race, distance="custom", custom_distance_m=7000)
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)

        response = self.client.post(
            f"/athlete/year/?year=2026&athlete={athlete.id}",
            {
                "date": race_day.isoformat(),
                "slot_index": "2",
                "plan": str(plan.id),
                "slot_text": "3000m z1\n1×7050m z5\n2500m z1",
                "wu_text": "3000m z1",
                "core_text": "1×7050m z5",
                "cd_text": "2500m z1",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=athlete, date=race_day, slot_index=2)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([segment.type for segment in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].text, "3000m z1")
        self.assertEqual(segments[1].text, '"Calendar 7K" 7000m Race')
        self.assertEqual(segments[1].special, "RACE_PENDING")
        self.assertEqual(segments[1].norm_distance_m, 7000)
        self.assertEqual(segments[2].text, "2500m z1")

    def test_athlete_year_watch_import_marks_main_as_calendar_race(self):
        user, plan, athlete = self._user_plan_and_athlete()
        race_day = date(2026, 11, 14)
        race = RaceEvent.objects.create(owner=user, name="Watch race", date=race_day)
        distance = RaceEventDistance.objects.create(race=race, distance="custom", custom_distance_m=7000)
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)

        response = self.client.post(
            f"/slot-modal/2026/11/14/2/?plan={plan.id}&athlete={athlete.id}&source=athlete_year",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "source": "athlete_year",
                "wu_text": "3000m z1",
                "core_text": "7000m z5",
                "cd_text": "2500m z1",
                "watch_origin": "watch_d",
                "watch_loads": '[{"segment":"CORE","zone":"5","meters":7000,"seconds":1500}]',
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(athlete=athlete, date=race_day, slot_index=2)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([segment.type for segment in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[1].text, "7000m z5")
        self.assertEqual(segments[1].special, "RACE_PENDING")
        self.assertTrue(slot.plan.name.startswith("Flex Planner"))
        self.assertEqual(slot.source, "watch_d")
        self.assertEqual(slot.watch_loads[0]["meters"], 7000)

    def test_slot_modal_wucd_distance_without_zone_defaults_to_z0(self):
        _, plan, athlete = self._user_plan_and_athlete()

        response = self.client.post(
            f"/slot-modal/2026/01/08/1/?plan={plan.id}&athlete={athlete.id}",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "wu_text": "1000m",
                "core_text": "1000m z3",
                "cd_text": "800m",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date="2026-01-08", slot_index=1)
        segments = list(slot.segments.order_by("order", "id"))
        self.assertEqual([seg.type for seg in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].zone, "0")
        self.assertEqual(segments[0].distance_m, 1000)
        self.assertEqual(segments[-1].zone, "0")
        self.assertEqual(segments[-1].distance_m, 800)

    def test_athlete_diary_modal_writes_to_the_flex_plan_visible_to_both_accounts(self):
        coach = get_user_model().objects.create_user(username="flex-source-coach", is_staff=True)
        login = get_user_model().objects.create_user(username="Flex_Source_Runner")
        athlete = Athlete.objects.create(
            owner=coach, name="Flex Source Runner", birth_year=2000, gender="X", extended_edit_rights=True,
        )
        unrelated = TrainingPlan.objects.create(owner=login, name="Flex Planner Athlete")
        canonical = TrainingPlan.objects.create(owner=coach, name="Flex Planner Coach")
        day = date.today() - timedelta(days=1)
        original = TrainingSlot.objects.create(plan=canonical, athlete=athlete, date=day, slot_index=2)
        original.segments.create(type="CORE", text="5 x 1000m Z2")
        path = reverse("slot_modal", args=[day.year, day.month, day.day, 2])
        path += f"?source=athlete_year&athlete={athlete.pk}&plan={canonical.pk}"

        self.client.force_login(login)
        response = self.client.post(path, {"core_text": "6 x 1000m Z2"})
        self.assertLess(response.status_code, 300)
        self.assertContains(self.client.get(path), "6 x 1000m Z2")
        diary_url = f"/athlete/year/?start={day.isoformat()}"
        self.assertContains(self.client.get(diary_url), "6 x 1000m Z2")
        self.assertEqual(original.core_text(), "6 x 1000m Z2")
        self.assertFalse(TrainingSlot.objects.filter(plan=unrelated, athlete=athlete, date=day).exists())
        self.client.force_login(coach)
        self.assertContains(self.client.get(f"{diary_url}&athlete={athlete.pk}"), "6 x 1000m Z2")
        self.assertContains(self.client.get(
            f"/flex-planner/?start={day.isoformat()}&athletes={athlete.pk}",
        ), "6 x 1000m Z2")

    def test_athlete_year_can_save_flex_override_outside_flex_plan_date_range(self):
        user = get_user_model().objects.create_user(
            username="ayc-flex-range-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="AYC Flex Range Athlete",
            birth_year=2000,
            gender="X",
        )
        flex_plan = TrainingPlan.objects.create(
            owner=user,
            name="Flex Planner old range",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 7),
        )
        self.client.force_login(user)

        response = self.client.post(
            f"/athlete/year/?year=2026&athlete={athlete.id}",
            {
                "date": "2026-03-10",
                "slot_index": "1",
                "plan": str(flex_plan.id),
                "slot_text": "1000m z3",
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=flex_plan, athlete=athlete, date="2026-03-10", slot_index=1)
        self.assertEqual(slot.core_text(), "1000m z3")

    def test_flex_delete_blocks_base_planning_training_in_athlete_year_calendar(self):
        user = get_user_model().objects.create_user(
            username="ayc-flex-delete-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Brenn Style Athlete",
            birth_year=2010,
            gender="M",
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="5 km z2",
        )
        flex_slot = TrainingSlot.objects.create(
            plan=flex_plan,
            athlete=athlete,
            date=date(2026, 9, 21),
            slot_index=1,
        )
        flex_slot.segments.create(type="CORE", text="3 km z3", zone="3", order=1)
        self.client.force_login(user)

        response = self.client.post(
            f"/slot-modal/2026/09/21/1/?plan={flex_plan.id}&athlete={athlete.id}&source=flex",
            {"action": "delete"},
        )

        self.assertEqual(response.status_code, 200)
        empty_override = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=athlete,
            date=date(2026, 9, 21),
            slot_index=1,
        )
        self.assertFalse(empty_override.segments.exists())

        page = self.client.get(f"/athlete/year/?year=2026&athlete={athlete.id}&hide=none")

        self.assertEqual(page.status_code, 200)
        target_cell = None
        for week in page.context["week_rows"]:
            for cell in week["cells1"]:
                if cell["day"] == date(2026, 9, 21):
                    target_cell = cell
                    break
            if target_cell:
                break
        self.assertIsNotNone(target_cell)
        self.assertIsNone(target_cell["slot"])

    def test_athlete_year_uses_same_active_plan_as_flex_for_standard_strength(self):
        user = get_user_model().objects.create_user(
            username="ayc-strength-plan-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="AYC Strength Plan Athlete",
            birth_year=2000,
            gender="X",
        )
        active_plan = TrainingPlan.objects.create(owner=user, name="Active athlete plan")
        PlanMembership.objects.create(plan=active_plan, athlete=athlete)
        TrainingPlan.objects.create(owner=user, name=f"Flex Planner {user.id}")
        program = StandardStrengthProgram.objects.create(owner=user, name="Monday strength")
        day = date(2026, 10, 12)
        active_slot = TrainingSlot.objects.create(plan=active_plan, date=day, slot_index=1)
        active_slot.segments.create(
            type="MOB",
            text=program.name,
            standard_strength_program=program,
            order=1,
        )

        old_plan = TrainingPlan.objects.create(owner=user, name="Old unrelated plan")
        TrainingSlot.objects.create(
            plan=old_plan,
            athlete=athlete,
            date=day,
            slot_index=1,
        )
        self.client.force_login(user)

        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["slot"].plan_id, active_plan.id)
        self.assertEqual(
            flex_cell["slot"].segments.all()[0].standard_strength_program,
            program,
        )

        ayc_page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(ayc_cell["slot"].id, active_slot.id)
        self.assertContains(ayc_page, "Monday strength")

    def test_ayc_override_is_visible_in_ayc_and_flex_when_plans_overlap(self):
        user = get_user_model().objects.create_user(
            username="ayc-visible-override-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Visible Override Athlete",
            birth_year=2000,
            gender="X",
        )
        old_plan = TrainingPlan.objects.create(owner=user, name="A old plan")
        current_plan = TrainingPlan.objects.create(owner=user, name="Z current plan")
        PlanMembership.objects.create(plan=old_plan, athlete=athlete)
        PlanMembership.objects.create(plan=current_plan, athlete=athlete)
        day = date.today()
        old_slot = TrainingSlot.objects.create(plan=old_plan, date=day, slot_index=1)
        old_slot.segments.create(type="CORE", text="800m z1", zone="1", order=1)
        current_slot = TrainingSlot.objects.create(plan=current_plan, date=day, slot_index=1)
        current_slot.segments.create(type="CORE", text="1000m z2", zone="2", order=1)

        self.client.force_login(user)
        save_response = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(current_plan.id),
                "slot_text": "1200m z3",
                "core_text": "1200m z3",
            },
        )
        self.assertEqual(save_response.status_code, 200)

        ayc_page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(ayc_cell["slot"].plan_id, current_plan.id)
        self.assertEqual(ayc_cell["slot"].core_text(), "1200m z3")

        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["plan"].id, current_plan.id)
        self.assertIsNotNone(flex_cell["plan_id"])
        self.assertEqual(flex_cell["slot"].plan_id, current_plan.id)
        self.assertEqual(flex_cell["slot"].core_text(), "1200m z3")

    def test_flex_keeps_targeted_override_visible_after_source_plan_end(self):
        user = get_user_model().objects.create_user(
            username="flex-override-after-plan-end-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Override After Plan End Athlete",
            birth_year=2000,
            gender="X",
        )
        day = date(2026, 10, 13)
        plan = TrainingPlan.objects.create(
            owner=user,
            name="Short source plan",
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 12),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        override = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=day,
            slot_index=2,
        )
        override.segments.create(type="CORE", text="2000m z3", zone="3", order=1)

        self.client.force_login(user)
        ayc_page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells2"]
            if cell["day"] == day
        )
        self.assertIsNotNone(ayc_cell["slot"])
        self.assertEqual(ayc_cell["slot"].core_text(), "2000m z3")

        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["pm_cells"]
            if cell["day"] == day
        )
        self.assertIsNotNone(flex_cell["slot"])
        self.assertEqual(flex_cell["slot"].core_text(), "2000m z3")

    def test_flex_uses_explicit_athlete_slot_without_membership(self):
        user = get_user_model().objects.create_user(
            username="flex-explicit-slot-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(owner=user, name="Explicit Slot Athlete", birth_year=2000, gender="X")
        day = date(2026, 10, 13)
        plan = TrainingPlan.objects.create(owner=user, name="Explicit source plan")
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=2)
        slot.segments.create(type="CORE", text="5*1000m z2", zone="2", order=1)
        self.client.force_login(user)

        page = self.client.get(f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}")
        cell = next(
            cell
            for week in page.context["week_rows"]
            for cell in week["athlete_rows"][0]["pm_cells"]
            if cell["day"] == day
        )
        self.assertIsNotNone(cell["slot"])
        self.assertEqual(cell["slot"].core_text(), "5*1000m z2")

    def test_ayc_override_is_visible_for_base_assigned_trainer_plan(self):
        user = get_user_model().objects.create_user(
            username="ayc-base-override-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Base Override Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(owner=user, name="Base trainer plan")
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        day = date.today()
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        base_slot = TrainingSlot.objects.create(plan=trainer_plan, date=day, slot_index=1)
        base_slot.segments.create(type="CORE", text="1000m z2", zone="2", order=1)

        self.client.force_login(user)
        save_response = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(trainer_plan.id),
                "slot_text": "1200m z3",
                "core_text": "1200m z3",
            },
        )
        self.assertEqual(save_response.status_code, 200)
        self.assertTrue(
            TrainingSlot.objects.filter(
                plan=trainer_plan,
                athlete=athlete,
                date=day,
                slot_index=1,
            ).exists()
        )

        ayc_page = self.client.get(f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none")
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(ayc_cell["slot"].plan_id, trainer_plan.id)
        self.assertEqual(ayc_cell["slot"].core_text(), "1200m z3")

        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["slot"].plan_id, trainer_plan.id)
        self.assertEqual(flex_cell["slot"].core_text(), "1200m z3")

    def test_ayc_modal_saves_to_flex_plan_not_clicked_source_plan(self):
        user = get_user_model().objects.create_user(
            username="ayc-modal-flex-target-coach",
            password="secret",
            is_staff=True,
        )
        athlete_user = get_user_model().objects.create_user(
            username="AYC Modal Flex Target Athlete",
            password="secret",
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="AYC Modal Flex Target Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="AYC modal trainer source",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        flex_plan = TrainingPlan.objects.create(owner=user, name="Flex Planner AYC modal target")
        day = date.today()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        source_slot = TrainingSlot.objects.create(plan=trainer_plan, date=day, slot_index=1)
        source_slot.segments.create(type="CORE", text="DL 30' Z1", zone="1", order=1)
        self.client.force_login(athlete_user)

        modal = self.client.get(
            f"/slot-modal/{day:%Y/%m/%d}/1/?plan={trainer_plan.id}&athlete={athlete.id}&source=athlete_year"
        )
        self.assertEqual(modal.status_code, 200)
        self.assertContains(modal, f'value="{flex_plan.id}"')

        # Mirror the AYC modal submission: the hidden modal plan is sent along
        # with the AYC source marker, rather than the clicked cell's source ID.
        saved = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(flex_plan.id),
                "source": "athlete_year",
                "slot_text": "DL 40' Z2 8000m",
                "core_text": "DL 40' Z2 8000m",
            },
        )
        self.assertEqual(saved.status_code, 200)
        self.assertFalse(
            TrainingSlot.objects.filter(
                plan=trainer_plan,
                athlete=athlete,
                date=day,
                slot_index=1,
            ).exists()
        )
        override = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=athlete,
            date=day,
            slot_index=1,
        )
        self.assertEqual(override.core_text(), "DL 40' Z2 8000m")

        # The athlete and coach should both read the same override.
        self.client.force_login(user)
        ayc_page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        self.assertContains(ayc_page, 'var modalPlanField = form.querySelector(\'[name="plan"]\')')
        self.assertContains(ayc_page, 'formData.append("source", "athlete_year")')
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(ayc_cell["slot"].plan_id, flex_plan.id)
        self.assertEqual(ayc_cell["slot"].core_text(), "DL 40' Z2 8000m")

        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertEqual(flex_cell["slot"].core_text(), "DL 40' Z2 8000m")

    def test_flex_hides_trainer_slot_when_base_planning_is_rest(self):
        user = get_user_model().objects.create_user(
            username="flex-rest-base-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Rest Base Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(owner=user, name="Rest override plan")
        PlanMembership.objects.create(plan=trainer_plan, athlete=athlete)
        day = date.today()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_REST,
        )
        slot = TrainingSlot.objects.create(plan=trainer_plan, date=day, slot_index=1)
        slot.segments.create(type="CORE", text="1000m z2", zone="2", order=1)

        self.client.force_login(user)
        flex_page = self.client.get(
            f"/flex-planner/?start={day.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["am_cells"]
            if cell["day"] == day
        )
        self.assertIsNone(flex_cell["slot"])

        ayc_page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        ayc_cell = next(
            cell
            for week in ayc_page.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertIsNone(ayc_cell["slot"])

        personal_override = TrainingSlot.objects.create(
            plan=trainer_plan,
            athlete=athlete,
            date=day,
            slot_index=1,
        )
        personal_override.segments.create(
            type="CORE", text="800m z3", zone="3", order=1
        )
        ayc_with_personal_override = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&hide=none"
        )
        override_cell = next(
            cell
            for week in ayc_with_personal_override.context["week_rows"]
            for cell in week["cells1"]
            if cell["day"] == day
        )
        self.assertEqual(override_cell["slot"].core_text(), "800m z3")

    def test_flex_personal_copy_overrides_base_planning_rest(self):
        user = get_user_model().objects.create_user(
            username="flex-copy-over-rest-coach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Extra Day Copy Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=user,
            name="Own trainer plan for rest-day copy",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=trainer_plan, athlete=athlete)
        source_day = date(2026, 11, 19)
        target_day = date(2026, 11, 22)
        source_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=source_day,
            slot_index=2,
        )
        source_slot.segments.create(type="CORE", text="8*400m z4", order=0)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=target_day.weekday(),
            slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_REST,
        )

        self.client.force_login(user)
        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/2/"
            f"?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200)
        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/2/"
            f"?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200)

        flex_page = self.client.get(
            f"/flex-planner/?start=2026-11-16&weeks=1&athletes={athlete.id}"
        )
        flex_cell = next(
            cell
            for week in flex_page.context["week_rows"]
            for cell in week["athlete_rows"][0]["pm_cells"]
            if cell["day"] == target_day
        )
        self.assertEqual(flex_cell["slot"].core_text(), "8*400m z4")

    def test_athlete_year_shows_pending_evaluation_reminders_for_past_week(self):
        coach = get_user_model().objects.create_user(
            username="ayc-reminder-coach",
            password="secret",
            is_staff=True,
        )
        athlete_user = get_user_model().objects.create_user(
            username="Reminder Athlete",
            password="secret",
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Reminder Athlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Reminder plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        yesterday = date.today() - timedelta(days=1)
        today = date.today()
        old_day = date.today() - timedelta(days=8)
        completed_day = date.today() - timedelta(days=2)

        for day, text in (
            (yesterday, "Yesterday reminder training"),
            (today, "Today should wait"),
            (old_day, "Old should be ignored"),
            (completed_day, "Completed should be ignored"),
        ):
            slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
            slot.segments.create(type="CORE", text=text, zone="2", order=1)

        rest = plan.slots.create(date=yesterday, slot_index=2)
        rest.segments.create(type="CORE", text="OFF")

        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=completed_day,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            rpe=5,
            comment="Done already",
            updated_by=athlete_user,
        )

        self.client.force_login(athlete_user)
        response = self.client.get(f"/athlete/year/?year={today.year}")

        reminders = response.context["pending_evaluation_reminders"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["date"], yesterday)
        self.assertEqual(reminders[0]["slot_index"], 1)
        self.assertEqual(reminders[0]["plan_text"], "Yesterday reminder training")
        self.assertContains(response, "Open evaluations")
        self.assertContains(response, "Yesterday reminder training")
        self.assertContains(response, f'data-evaluation-date="{yesterday:%Y-%m-%d}"', html=False)
        self.assertNotContains(response, f'data-evaluation-date="{today:%Y-%m-%d}"', html=False)
        self.assertNotContains(response, f'data-evaluation-date="{old_day:%Y-%m-%d}"', html=False)
        self.assertNotContains(response, f'data-evaluation-date="{completed_day:%Y-%m-%d}"', html=False)

    def test_mobile_pm_training_contains_modal_prefill_values(self):
        template_path = get_template("core/athlete_year_calendar.html").origin.name
        template_source = Path(template_path).read_text(encoding="utf-8")
        pm_mobile_block = template_source.split(
            '<div class="ayc-mobile-slot-label">PM</div>', 1
        )[1].split('</div>\n          </div>', 1)[0]

        for field in ("wu", "mob", "sprint", "core", "core2", "alt", "cd"):
            self.assertIn(f'data-prefill-{field}=', pm_mobile_block)

    def test_authenticated_pages_offer_post_logout_to_login(self):
        self._user_plan_and_athlete()

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'method="post" action="/logout/"', html=False)

        logout_response = self.client.post("/logout/")
        self.assertRedirects(logout_response, "/login/", fetch_redirect_response=False)

    def test_authenticated_user_can_change_password_with_complexity_rules(self):
        user = get_user_model().objects.create_user(
            username="password-change-user", password="OldPass1!"
        )
        self.client.force_login(user)

        page = self.client.get("/password-change/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Change password")
        self.assertContains(page, "special character")

        invalid = self.client.post(
            "/password-change/",
            {
                "old_password": "OldPass1!",
                "new_password1": "short",
                "new_password2": "short",
            },
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, "at least 8 characters")

        changed = self.client.post(
            "/password-change/",
            {
                "old_password": "OldPass1!",
                "new_password1": "NewPass2!",
                "new_password2": "NewPass2!",
            },
        )
        self.assertRedirects(changed, "/password-change/done/")
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewPass2!"))

    def test_athlete_sees_base_planning_tab_as_read_only(self):
        coach = get_user_model().objects.create_user(
            username="baseplanningcoach", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="baseplanningathlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="baseplanningathlete",
            birth_year=2000,
            gender="X",
        )
        self.client.force_login(athlete_user)

        settings_response = self.client.get("/athlete/settings/?tab=base-planning")
        self.assertEqual(settings_response.status_code, 200)
        self.assertContains(settings_response, "Base planning")
        self.assertContains(settings_response, "readonly=1", html=False)

        base_response = self.client.get(
            f"/planning/base/?athlete={athlete.id}&embedded=1&kind=base"
        )
        self.assertEqual(base_response.status_code, 200)
        self.assertContains(base_response, "View only")
        self.assertNotContains(base_response, 'class="mila-logout"')

    def test_athlete_with_base_planning_rights_can_edit_and_only_use_own_trainers_groups(self):
        coach = get_user_model().objects.create_user(
            username="base-rights-coach", password="secret"
        )
        other_coach = get_user_model().objects.create_user(
            username="other-base-rights-coach", password="secret"
        )
        athlete_user = get_user_model().objects.create_user(
            username="base-rights-athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="base-rights-athlete",
            birth_year=2000,
            gender="X",
            can_change_base_planning=True,
        )
        own_plan = TrainingPlan.objects.create(
            owner=coach,
            name="Own athlete group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        foreign_plan = TrainingPlan.objects.create(
            owner=other_coach,
            name="Foreign athlete group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Year",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        slot = AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_REST,
        )

        self.client.force_login(athlete_user)
        page = self.client.get(
            f"/planning/base/?athlete={athlete.id}&embedded=1&kind=base"
        )
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "View only")
        self.assertContains(page, own_plan.name)
        self.assertNotContains(page, foreign_plan.name)

        response = self.client.post(
            f"/planning/base/?athlete={athlete.id}&embedded=1&kind=base",
            {
                "athlete_id": str(athlete.id),
                "kind": "base",
                "embedded": "1",
                "action": "autosave_slot",
                "slot_id": str(slot.id),
                "mode": AthleteBasePlanningSlot.MODE_TRAINER,
                "trainer_plan": str(own_plan.id),
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        edited_slot = AthleteBasePlanningSlot.objects.get(id=response.json()["slot_id"])
        self.assertEqual(edited_slot.trainer_plan_id, own_plan.id)

        response = self.client.post(
            f"/planning/base/?athlete={athlete.id}&embedded=1&kind=base",
            {
                "athlete_id": str(athlete.id),
                "kind": "base",
                "embedded": "1",
                "action": "autosave_slot",
                "slot_id": str(edited_slot.id),
                "mode": AthleteBasePlanningSlot.MODE_TRAINER,
                "trainer_plan": str(foreign_plan.id),
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200, response.content.decode())
        edited_slot.refresh_from_db()
        self.assertIsNone(edited_slot.trainer_plan_id)
    def test_mobile_ayc_template_contains_week_reports_and_vitals_popup(self):
        _, _, athlete = self._user_plan_and_athlete()
        athlete.week_report_enabled = True
        athlete.daily_vitals_enabled = True
        athlete.save(update_fields=["week_report_enabled", "daily_vitals_enabled"])

        response = self.client.get(f"/athlete/year/?year=2026&athlete={athlete.id}")
        self.assertEqual(response.status_code, 200)
        template_source = response.content.decode()

        self.assertIn('class="ayc-mobile-week-report"', template_source)
        for field in ("comm_athlete", "comm_trainer", "match_report", "injuries"):
            self.assertIn(f'data-field="{field}"', template_source)
        self.assertIn('class="btn btn-sm btn-outline-danger ayc-mobile-vitals-button"', template_source)
        self.assertIn('id="mobileVitalsModal"', template_source)
        self.assertIn('class="ayc-mobile-vitals-avg"', template_source)
        self.assertIn('document.body.appendChild(modalEl);', template_source)

    def test_mobile_diary_defaults_to_week_and_keeps_day_compact(self):
        _, _, athlete = self._user_plan_and_athlete()
        response = self.client.get(f"/athlete/year/?start=2026-12-28&athlete={athlete.id}")
        self.assertContains(response, 'class="ayc-mobile is-week-view"')
        self.assertContains(response, 'data-overview-day="2026-12-28"')
        self.assertContains(response, 'type="hidden" name="start" value="2026-12-28"', html=False)
        self.assertContains(response, ".ayc-mobile:not(.is-week-view) .ayc-mobile-week-report { display: none; }")
        self.assertContains(response, ".ayc-mobile:not(.is-week-view) .ayc-mobile-summary,")

    def test_mobile_diary_can_show_full_training_inside_week_day_button(self):
        _, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=1)
        slot.segments.create(type="CORE", text="5000m Z2 Test mobile week", order=0)
        url = f"/athlete/year/?start={day.isoformat()}&athlete={athlete.pk}"
        self.assertNotContains(self.client.get(url), 'class="ayc-mobile-overview-training"')
        athlete.see_whole_training_in_week = True
        athlete.save(update_fields=["see_whole_training_in_week"])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        overview = response.content.decode().split(f'data-overview-day="{day.isoformat()}"', 1)[1].split("</button>", 1)[0]
        self.assertIn('class="ayc-mobile-overview-training"', overview)
        self.assertIn("5000m Z2 Test mobile week", overview)
        self.assertNotIn("comment-display", overview)

    def test_simple_diary_view_is_staff_only_and_keeps_evaluations(self):
        coach, plan, athlete = self._user_plan_and_athlete()
        day = date.today()
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=day, slot_index=1)
        slot.segments.create(type="CORE", text="5000m z2 Hidden detailed training", order=0)
        AthleteDayCheck.objects.create(
            athlete=athlete,
            date=day,
            slot_index=1,
            status=AthleteDayCheck.STATUS_DONE_AS_PLANNED,
            checked=True,
            rpe=4,
            comment="Visible evaluation",
            updated_by=coach,
        )

        simple_response = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}&simple=1"
        )
        self.assertEqual(simple_response.status_code, 200)
        self.assertTrue(simple_response.context["simple_diary_view"])
        self.assertContains(simple_response, "athlete-year-calendar-page ayc-simple-view", html=False)
        self.assertContains(simple_response, 'name="simple" value="1" checked', html=False)
        self.assertNotContains(simple_response, '<div class="training-content">', html=False)
        self.assertContains(simple_response, 'class="session-zone-pills"', html=False)
        self.assertContains(simple_response, 'session-zone-z2', html=False)
        self.assertContains(simple_response, ".ayc-simple-view .session-zone-pill", html=False)
        self.assertContains(simple_response, "Visible evaluation")

        normal_response = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}"
        )
        self.assertFalse(normal_response.context["simple_diary_view"])
        self.assertContains(normal_response, '<div class="training-content">', html=False)
        self.assertContains(normal_response, "Hidden detailed training")

        athlete_user = get_user_model().objects.create_user(
            username=athlete.name,
            password="secret",
        )
        self.client.force_login(athlete_user)
        athlete_response = self.client.get(f"/athlete/year/?year={day.year}&simple=1")
        self.assertEqual(athlete_response.status_code, 200)
        self.assertFalse(athlete_response.context["simple_diary_view"])
        self.assertNotContains(athlete_response, 'name="simple"', html=False)
        self.assertContains(athlete_response, "Hidden detailed training")

    def test_desktop_ayc_has_compact_navigation_and_collapsible_week_reports(self):
        _, _, athlete = self._user_plan_and_athlete()
        athlete.week_report_enabled = True
        athlete.daily_vitals_enabled = True
        athlete.save(update_fields=["week_report_enabled", "daily_vitals_enabled"])
        AthleteDailyVital.objects.create(
            athlete=athlete,
            date=date.today(),
            sleep_quality=Decimal("7.0"),
        )

        response = self.client.get(f"/athlete/year/?year=2026&athlete={athlete.id}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="aycDesktopPrev"', html=False)
        self.assertContains(response, 'id="aycDesktopToday"', html=False)
        self.assertContains(response, 'id="aycDesktopNext"', html=False)
        self.assertContains(response, 'name="start"', html=False)
        self.assertContains(response, 'type="date"', html=False)
        self.assertNotContains(response, '<span class="ayc-control-label">Year</span>', html=False)
        self.assertContains(response, 'url.searchParams.set("start", currentStart.getFullYear()', html=False)
        self.assertContains(response, 'moveCalendarStart(-1)', html=False)
        self.assertContains(response, 'moveCalendarStart(1)', html=False)
        self.assertNotContains(response, 'max-height: calc(100vh - 270px)', html=False)
        self.assertNotContains(response, 'tableWrap.scrollTo({', html=False)
        self.assertNotContains(response, 'weekRows[currentIndex].scrollIntoView', html=False)
        self.assertContains(response, "Zones &amp; times")
        self.assertContains(response, "Today's training")
        self.assertContains(response, 'class="week-report-details"', html=False)
        self.assertContains(response, 'class="week-report-indicator', html=False)
        self.assertContains(response, 'class="week-report-summary-label">Week report</span>', html=False)
        self.assertContains(response, 'class="week-report-col">Report</th>', html=False)
        self.assertContains(response, 'class="daypart-label">AM</span>', html=False)
        self.assertContains(response, 'class="daypart-label">PM</span>', html=False)
        self.assertContains(response, 'table.classList.toggle("week-report-expanded"', html=False)
        self.assertContains(response, 'data-vitals-sleep-quality="7.0"', html=False)
        self.assertContains(response, 'data-field="sleep_quality"', html=False)
        self.assertContains(response, 'value="7.0"', html=False)
        self.assertContains(response, 'class="weekend-head">Sat</th>', html=False)
        self.assertContains(response, 'class="weekend-cell"', html=False)
        self.assertContains(response, 'class="ayc-mobile-day-nav"', html=False)
        self.assertContains(response, 'data-day-target=', html=False)
        self.assertContains(response, 'position: sticky', html=False)
        template_source = get_template("core/athlete_year_calendar.html").template.source
        slot_partial = get_template("core/partials/ayc_slot_segments.html").template.source
        feedback_partial = get_template("core/partials/ayc_session_feedback.html").template.source
        self.assertIn(".week-report-indicator-trainer.has-content", template_source)
        self.assertIn("background: #138a4b !important", template_source)
        self.assertIn(".daily-vital-input:focus", template_source)
        self.assertIn('class="training-content"', slot_partial)
        self.assertIn('function selectDay(week, day)', template_source)
        self.assertIn("-webkit-line-clamp: 2", template_source)
        self.assertIn("overflow-wrap: anywhere", template_source)
        self.assertIn('class="report-preview-text" title=', feedback_partial)
        self.assertIn('data-evaluation-slot="{{ evaluation_slot }}"', feedback_partial)
        self.assertIn('with d=cell.report evaluation_slot=1', template_source)
        self.assertIn('with d=cell.report evaluation_slot=2', template_source)
        self.assertIn('class="slotrow session-feedback-row', template_source)
        self.assertIn(".year-table .comment-display { min-height: 30px; }", template_source)
        self.assertIn(".session-feedback-row td", template_source)
        self.assertIn("grid-template-columns: 1fr;", template_source)
        self.assertIn("min-height: 28px;", template_source)

    def test_desktop_history_navigation_shifts_the_cutoff_one_week(self):
        _, _, athlete = self._user_plan_and_athlete()
        base = f"/athlete/year/?year={date.today().year}&athlete={athlete.id}&hide=t4"
        current = self.client.get(base)
        previous = self.client.get(base + "&week_offset=1")
        following = self.client.get(base + "&week_offset=-1")

        self.assertEqual(
            previous.context["week_rows"][0]["week_start"],
            current.context["week_rows"][0]["week_start"] - timedelta(days=7),
        )
        self.assertEqual(
            following.context["week_rows"][0]["week_start"],
            current.context["week_rows"][0]["week_start"] + timedelta(days=7),
        )

    def test_diary_start_week_and_next_navigation_cross_year_boundary(self):
        _, _, athlete = self._user_plan_and_athlete()
        response = self.client.get(
            f"/athlete/year/?start=2026-12-28&athlete={athlete.id}&hide=t1"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["calendar_start"], date(2026, 12, 28))
        self.assertEqual(response.context["week_rows"][0]["week_start"], date(2026, 12, 28))
        self.assertEqual(response.context["week_rows"][1]["week_start"], date(2027, 1, 4))
        self.assertEqual(len(response.context["week_rows"]), 53)
        self.assertContains(response, 'value="2026-12-28"', html=False)
        self.assertContains(response, 'moveCalendarStart(1)', html=False)

        following = self.client.get(
            f"/athlete/year/?start=2027-01-04&athlete={athlete.id}&hide=t1"
        )
        self.assertEqual(following.context["week_rows"][0]["week_start"], date(2027, 1, 4))

        midweek = self.client.get(
            f"/athlete/year/?start=2027-01-07&athlete={athlete.id}&hide=t1"
        )
        self.assertEqual(midweek.context["calendar_start"], date(2027, 1, 4))

    def test_ayc_toolbar_modals_are_moved_outside_team_stacking_context(self):
        _, _, athlete = self._user_plan_and_athlete()

        response = self.client.get(f"/athlete/year/?year=2026&athlete={athlete.id}")

        self.assertEqual(response.status_code, 200)
        for modal_id in ("todayTrainingModal", "zonesTimesModal"):
            self.assertContains(response, f'id="{modal_id}"')
            self.assertContains(response, f'data-bs-target="#{modal_id}"')
        self.assertContains(response, '["todayTrainingModal", "zonesTimesModal"].forEach')
        self.assertContains(response, 'document.body.appendChild(modal);')

    def test_mobile_vitals_batch_saves_all_four_values(self):
        _, _, athlete = self._user_plan_and_athlete()
        athlete.daily_vitals_enabled = True
        athlete.save(update_fields=["daily_vitals_enabled"])
        day = date.today().isoformat()

        response = self.client.post(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}",
            {
                "date": day,
                "daily_vitals_submit": "1",
                "daily_vitals_batch": "1",
                "sleep_hours": "7.75",
                "sleep_quality": "8",
                "morning_hr": "48",
                "hrv": "72",
            },
        )

        self.assertRedirects(response, f"/athlete/year/?year={date.today().year}&athlete={athlete.id}")
        vital = AthleteDailyVital.objects.get(athlete=athlete, date=day)
        self.assertEqual(vital.sleep_hours, 7.75)
        self.assertEqual(vital.sleep_quality, 8)
        self.assertEqual(vital.morning_hr, 48)
        self.assertEqual(vital.hrv, 72)

        page = self.client.get(f"/athlete/year/?year={date.today().year}&athlete={athlete.id}")
        self.assertContains(page, 'id="mobileVitalsForm"')
        self.assertContains(page, 'id="mobileVitalsSleepQuality" name="sleep_quality"', html=False)
        self.assertContains(page, 'max="10" step="0.1" inputmode="decimal"', html=False)
        self.assertContains(page, 'X-Requested-With', html=False)
        self.assertContains(page, 'bootstrap.Modal.getOrCreateInstance(modalEl).hide()', html=False)
        for field_name in ("sleep_hours", "sleep_quality", "morning_hr", "hrv"):
            self.assertContains(page, f'name="{field_name}"', html=False)

        ajax_response = self.client.post(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}",
            {
                "date": day,
                "daily_vitals_submit": "1",
                "daily_vitals_batch": "1",
                "sleep_hours": "8.25",
                "sleep_quality": "9,5",
                "morning_hr": "46",
                "hrv": "77",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(ajax_response.status_code, 204)
        vital.refresh_from_db()
        self.assertEqual(vital.sleep_hours, 8.25)
        self.assertEqual(vital.sleep_quality, Decimal("9.5"))
        self.assertEqual(vital.morning_hr, 46)
        self.assertEqual(vital.hrv, 77)

        refreshed_page = self.client.get(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}"
        )
        self.assertContains(refreshed_page, 'data-vitals-sleep-hours="8.25"', html=False)
        self.assertContains(refreshed_page, 'data-vitals-sleep-quality="9.5"', html=False)
        self.assertContains(refreshed_page, 'data-vitals-morning-hr="46"', html=False)
        self.assertContains(refreshed_page, 'data-vitals-hrv="77"', html=False)

    def test_coach_can_save_future_vitals_and_training_report_for_selected_athlete(self):
        _, _, athlete = self._user_plan_and_athlete()
        athlete.daily_vitals_enabled = True
        athlete.save(update_fields=["daily_vitals_enabled"])
        future_day = date.today() + timedelta(days=2)

        vital_response = self.client.post(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}",
            {
                "date": future_day.isoformat(),
                "daily_vitals_submit": "1",
                "daily_vitals_batch": "1",
                "sleep_hours": "7.5",
                "sleep_quality": "8",
                "morning_hr": "49",
                "hrv": "70",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(vital_response.status_code, 204)
        self.assertTrue(
            AthleteDailyVital.objects.filter(athlete=athlete, date=future_day).exists()
        )

        desktop_vital_response = self.client.post(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}",
            {
                "date": future_day.isoformat(),
                "daily_vitals_submit": "1",
                "field": "morning_hr",
                "value": "47",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(desktop_vital_response.status_code, 204)
        saved_vital = AthleteDailyVital.objects.get(athlete=athlete, date=future_day)
        self.assertEqual(saved_vital.morning_hr, 47)

        report_response = self.client.post(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}",
            {
                "date": future_day.isoformat(),
                "slot_index": "1",
                "report_submit": "1",
                "check_status": "done_as_planned",
                "rpe": "6",
                "pain": AthleteDayCheck.PAIN_NONE,
                "report_comment": "Coach test report",
            },
        )
        self.assertEqual(report_response.status_code, 200)
        saved_report = AthleteDayCheck.objects.get(
            athlete=athlete, date=future_day, slot_index=1
        )
        self.assertEqual(saved_report.rpe, 6)
        self.assertEqual(saved_report.comment, "Coach test report")

        not_done_response = self.client.post(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}",
            {
                "date": future_day.isoformat(),
                "slot_index": "2",
                "report_submit": "1",
                "check_status": "not_done",
                "rpe": "",
                "pain": AthleteDayCheck.PAIN_NONE,
                "report_comment": "Had to rest",
            },
        )
        self.assertEqual(not_done_response.status_code, 200)
        not_done_report = AthleteDayCheck.objects.get(
            athlete=athlete, date=future_day, slot_index=2
        )
        self.assertEqual(not_done_report.rpe, 0)
        self.assertEqual(not_done_report.comment, "Had to rest")

        desktop_page = self.client.get(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}"
        )
        desktop_vitals_script = desktop_page.content.decode().split(
            "function postDailyVital(el)", 1
        )[1].split("</script>", 1)[0]
        self.assertNotIn("window.location.reload();", desktop_vitals_script)
        self.assertIn('"X-Requested-With": "XMLHttpRequest"', desktop_vitals_script)

    def test_not_done_evaluation_defaults_rpe_to_zero_and_keeps_comment_minimum(self):
        source = get_template("core/athlete_year_calendar.html").template.source

        self.assertIn('function setNotDoneRpe(statusId, rpeId)', source)
        self.assertIn('setVal(rpeId, "0")', source)
        self.assertIn('setNotDoneRpe("reportT1Status", "reportT1Rpe")', source)
        self.assertIn('setNotDoneRpe("reportT2Status", "reportT2Rpe")', source)
        self.assertIn('comment.length >= 4', source)

    def test_shared_coach_can_save_vitals_for_accessible_athlete(self):
        owner = get_user_model().objects.create_user(
            username="athleteowner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="sharedcoach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Shared athlete",
            birth_year=2000,
            gender="X",
            daily_vitals_enabled=True,
            is_private=False,
        )
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)
        self.client.force_login(shared_coach)

        dashboard = self.client.get("/")
        self.assertNotContains(dashboard, "View as coach")
        planning = self.client.get('/planning/')
        self.assertContains(planning, "View as coach")
        self.assertContains(planning, "athleteowner")

        own_page = self.client.get(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}"
        )
        self.assertNotContains(own_page, "Shared athlete")

        self.client.post("/", {"coach_view_owner": str(owner.id)})

        page = self.client.get(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}"
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Shared athlete")

        response = self.client.post(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}",
            {
                "date": date.today().isoformat(),
                "daily_vitals_submit": "1",
                "field": "hrv",
                "value": "81",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            AthleteDailyVital.objects.get(athlete=athlete, date=date.today()).hrv,
            81,
        )

        report_response = self.client.post(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}",
            {
                "date": date.today().isoformat(),
                "slot_index": "1",
                "report_submit": "1",
                "check_status": "adjusted_ok",
                "rpe": "5",
                "pain": AthleteDayCheck.PAIN_NONE,
                "report_comment": "Shared coach report",
            },
        )
        self.assertEqual(report_response.status_code, 200)
        shared_report = AthleteDayCheck.objects.get(
            athlete=athlete, date=date.today(), slot_index=1
        )
        self.assertEqual(shared_report.status, "adjusted_ok")
        self.assertEqual(shared_report.comment, "Shared coach report")

    def test_coach_view_dropdown_is_not_transitive(self):
        coach_a = get_user_model().objects.create_user(
            username="coach-a", password="secret", is_staff=True
        )
        coach_b = get_user_model().objects.create_user(
            username="coach-b", password="secret", is_staff=True
        )
        coach_c = get_user_model().objects.create_user(
            username="coach-c", password="secret", is_staff=True
        )
        CoachAccess.objects.create(owner=coach_b, grantee=coach_a, can_edit=True)
        CoachAccess.objects.create(owner=coach_c, grantee=coach_b, can_edit=True)

        Athlete.objects.create(
            owner=coach_b,
            name="B athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        Athlete.objects.create(
            owner=coach_c,
            name="C athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )

        self.client.force_login(coach_a)
        dashboard = self.client.get("/")
        self.assertContains(dashboard, "coach-b")
        self.assertNotContains(dashboard, "coach-c")

        self.client.post("/", {"coach_view_owner": str(coach_c.id)})
        athletes_page = self.client.get("/coach/athletes/", follow=True)
        self.assertNotContains(athletes_page, "C athlete")

        self.client.post("/", {"coach_view_owner": str(coach_b.id)})
        athletes_page = self.client.get("/coach/athletes/", follow=True)
        self.assertContains(athletes_page, "B athlete")
        self.assertNotContains(athletes_page, "C athlete")

    def test_view_only_coach_access_blocks_writes(self):
        owner = get_user_model().objects.create_user(
            username="view-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="view-only-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="View only athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        CoachAccess.objects.create(owner=owner, grantee=shared_coach)

        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        page = self.client.get(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}"
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "View only athlete")

        response = self.client.post(
            f"/athlete/year/?year={date.today().year}&athlete={athlete.id}",
            {
                "date": date.today().isoformat(),
                "daily_vitals_submit": "1",
                "field": "hrv",
                "value": "81",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AthleteDailyVital.objects.filter(athlete=athlete).exists())

    def test_edit_access_coach_can_edit_shared_trainer_planning_slot(self):
        owner = get_user_model().objects.create_user(
            username="slot-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="slot-edit-coach", password="secret", is_staff=True
        )
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Shared trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)
        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        day = date.today()
        response = self.client.post(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/?plan={plan.id}",
            {
                "core_text": "1000m z2",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete__isnull=True, date=day, slot_index=1)
        self.assertEqual(slot.core_text(), "1000m z2")

    def test_edit_access_coach_can_open_and_save_shared_flex_slot(self):
        owner = get_user_model().objects.create_user(
            username="flex-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="flex-edit-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Shared Flex Athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        plan = TrainingPlan.objects.create(owner=owner, name="Flex Planner shared")
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)
        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        day = date.today()
        open_response = self.client.get(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/?plan={plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(open_response.status_code, 200)
        self.assertContains(open_response, "Plan training")

        save_response = self.client.post(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/?plan={plan.id}&athlete={athlete.id}&source=flex",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "source": "flex",
                "core_text": "1000m z2",
            },
        )
        self.assertEqual(save_response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=day, slot_index=1)
        self.assertEqual(slot.core_text(), "1000m z2")

    def test_edit_access_coach_can_copy_shared_flex_slot(self):
        owner = get_user_model().objects.create_user(
            username="flex-copy-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="flex-copy-coach", password="secret", is_staff=True
        )
        source_athlete = Athlete.objects.create(
            owner=owner,
            name="Flex Copy Source",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        target_athlete = Athlete.objects.create(
            owner=owner,
            name="Flex Copy Target",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Shared flex copy source",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=source_athlete)
        PlanMembership.objects.create(plan=plan, athlete=target_athlete)
        source_day = date.today()
        target_day = source_day + timedelta(days=1)
        source_slot = TrainingSlot.objects.create(
            plan=plan,
            date=source_day,
            slot_index=1,
        )
        source_slot.segments.create(type="CORE", text="1000m z2", order=0)
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)

        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/1/"
            f"?plan={plan.id}&athlete={source_athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200)

        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/1/"
            f"?plan={plan.id}&athlete={target_athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200)

        flex_plan = TrainingPlan.objects.get(owner=owner, name__startswith="Flex Planner")
        copied_slot = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=target_athlete,
            date=target_day,
            slot_index=1,
        )
        self.assertEqual(copied_slot.core_text(), "1000m z2")

    def test_edit_access_coach_can_copy_slot_when_flex_cell_points_to_flex_plan(self):
        owner = get_user_model().objects.create_user(
            username="flex-copy-flex-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="flex-copy-flex-coach", password="secret", is_staff=True
        )
        source_athlete = Athlete.objects.create(
            owner=owner,
            name="Flex Override Source",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        target_athlete = Athlete.objects.create(
            owner=owner,
            name="Flex Override Target",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        flex_plan = TrainingPlan.objects.create(owner=owner, name="Flex Planner shared overrides")
        source_day = date.today()
        target_day = source_day + timedelta(days=1)
        source_slot = TrainingSlot.objects.create(
            plan=flex_plan,
            athlete=source_athlete,
            date=source_day,
            slot_index=1,
        )
        source_slot.segments.create(type="CORE", text="800m z3", order=0)
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)

        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/1/"
            f"?plan={flex_plan.id}&athlete={source_athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200, copy_response.content.decode())

        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/1/"
            f"?plan={flex_plan.id}&athlete={target_athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200, paste_response.content.decode())

        copied_slot = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=target_athlete,
            date=target_day,
            slot_index=1,
        )
        self.assertEqual(copied_slot.core_text(), "800m z3")

    def test_edit_access_coach_can_copy_shared_source_for_athlete_owner(self):
        source_owner = get_user_model().objects.create_user(
            username="flex-cross-owner", password="secret", is_staff=True
        )
        athlete_owner = get_user_model().objects.create_user(
            username="flex-cross-athlete-owner", password="secret", is_staff=True
        )
        source_plan = TrainingPlan.objects.create(
            owner=source_owner,
            name="Shared trainer source",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        athlete = Athlete.objects.create(
            owner=athlete_owner,
            name="Cross owner athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        target = Athlete.objects.create(
            owner=athlete_owner,
            name="Cross owner target",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        PlanMembership.objects.create(plan=source_plan, athlete=athlete)
        PlanMembership.objects.create(plan=source_plan, athlete=target)
        source_day = date.today()
        target_day = source_day + timedelta(days=1)
        source_slot = TrainingSlot.objects.create(
            plan=source_plan,
            date=source_day,
            slot_index=1,
        )
        source_slot.segments.create(type="CORE", text="1200m z2", order=0)
        CoachAccess.objects.create(owner=source_owner, grantee=athlete_owner, can_edit=False)

        self.client.force_login(athlete_owner)
        self.client.post(
            "/",
            {"coach_view_owner": str(source_owner.id)},
        )
        # Switch back to the athlete owner: this is the owner whose Flex
        # Planner override may be changed.
        self.client.post("/", {"coach_view_owner": str(athlete_owner.id)})

        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/1/"
            f"?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200, copy_response.content.decode())

        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/1/"
            f"?plan={source_plan.id}&athlete={target.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200, paste_response.content.decode())

        flex_plan = TrainingPlan.objects.get(owner=athlete_owner, name__startswith="Flex Planner")
        copied_slot = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=target,
            date=target_day,
            slot_index=1,
        )
        self.assertEqual(copied_slot.core_text(), "1200m z2")

    def test_flex_copy_from_shared_trainer_plan_is_visible_in_active_coach_flex_view(self):
        active_coach = get_user_model().objects.create_user(
            username="flex-copy-active-coach", password="secret", is_staff=True
        )
        source_coach = get_user_model().objects.create_user(
            username="flex-copy-source-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=active_coach,
            name="Flex shared-plan copy athlete",
            birth_year=2000,
            gender="X",
        )
        source_plan = TrainingPlan.objects.create(
            owner=source_coach,
            name="Shared trainer plan for Flex copy",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        CoachAccess.objects.create(owner=source_coach, grantee=active_coach, can_edit=True)

        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        target_day = date(2026, 11, 22)
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=target_day.weekday(),
            slot_index=2,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=source_plan,
        )
        source_day = date(2026, 11, 21)
        source_slot = TrainingSlot.objects.create(
            plan=source_plan,
            date=source_day,
            slot_index=2,
        )
        source_slot.segments.create(type="CORE", text="8*400m z4", order=0)

        self.client.force_login(active_coach)
        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/2/"
            f"?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200)
        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/2/"
            f"?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200)

        active_flex_plan = TrainingPlan.objects.get(
            owner=active_coach, name__startswith="Flex Planner"
        )
        copied_slot = TrainingSlot.objects.get(
            plan=active_flex_plan,
            athlete=athlete,
            date=target_day,
            slot_index=2,
        )
        self.assertEqual(copied_slot.core_text(), "8*400m z4")

        response = self.client.get(
            f"/flex-planner/?start=2026-11-16&weeks=1&athletes={athlete.id}"
        )
        self.assertEqual(response.status_code, 200)
        pm_cells = response.context["week_rows"][0]["athlete_rows"][0]["pm_cells"]
        self.assertEqual(pm_cells[target_day.weekday()]["slot"].core_text(), "8*400m z4")

    def test_flex_copy_from_own_trainer_plan_to_extra_athlete_day_is_visible(self):
        coach = get_user_model().objects.create_user(
            username="flex-own-plan-copy-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Own plan extra day athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=coach,
            name="Own trainer plan for extra day copy",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=trainer_plan, athlete=athlete)
        source_day = date(2026, 11, 19)
        target_day = date(2026, 11, 22)
        source_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=source_day,
            slot_index=2,
        )
        source_slot.segments.create(type="CORE", text="8*400m z4", order=0)

        self.client.force_login(coach)
        copy_response = self.client.post(
            f"/slot-copy/{source_day.year}/{source_day.month}/{source_day.day}/2/"
            f"?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(copy_response.status_code, 200)
        paste_response = self.client.post(
            f"/slot-paste/{target_day.year}/{target_day.month}/{target_day.day}/2/"
            f"?plan={trainer_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(paste_response.status_code, 200)

        flex_plan = TrainingPlan.objects.get(owner=coach, name__startswith="Flex Planner")
        copied_slot = TrainingSlot.objects.get(
            plan=flex_plan,
            athlete=athlete,
            date=target_day,
            slot_index=2,
        )
        self.assertEqual(copied_slot.core_text(), "8*400m z4")

        response = self.client.get(
            f"/flex-planner/?start=2026-11-16&weeks=1&athletes={athlete.id}"
        )
        self.assertEqual(response.status_code, 200)
        pm_cells = response.context["week_rows"][0]["athlete_rows"][0]["pm_cells"]
        self.assertEqual(pm_cells[target_day.weekday()]["slot"].core_text(), "8*400m z4")

    def test_edit_access_coach_can_save_shared_ayc_training(self):
        owner = get_user_model().objects.create_user(
            username="ayc-shared-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="ayc-shared-edit-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Shared AYC Athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Shared AYC plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        day = date.today()
        TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)

        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        page = self.client.get(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}"
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Shared AYC Athlete")
        self.assertContains(page, 'var aycCoachUser = true;', html=False)

        future_day = day + timedelta(days=2)
        modal = self.client.get(
            f"/slot-modal/{future_day.year}/{future_day.month}/{future_day.day}/1/?plan={plan.id}&athlete={athlete.id}&source=athlete_year"
        )
        self.assertEqual(modal.status_code, 200)
        self.assertTrue(modal.context["athlete_year_can_edit_training"])

        response = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "slot_text": "1000m z2",
                "core_text": "1000m z2",
            },
        )
        self.assertEqual(response.status_code, 200)
        saved = TrainingSlot.objects.get(
            plan=plan, athlete=athlete, date=day, slot_index=1
        )
        self.assertEqual(saved.core_text(), "1000m z2")

    def test_flex_modal_uses_flex_plan_when_source_plan_is_trainer_planning(self):
        owner = get_user_model().objects.create_user(
            username="flex-source-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="flex-source-edit-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Source Plan Athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        source_plan = TrainingPlan.objects.create(
            owner=owner,
            name="Source trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        flex_plan = TrainingPlan.objects.create(owner=owner, name="Flex Planner source owner")
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)
        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        day = date.today()
        open_response = self.client.get(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/?plan={source_plan.id}&athlete={athlete.id}&source=flex"
        )
        self.assertEqual(open_response.status_code, 200)
        self.assertContains(open_response, f'value="{flex_plan.id}"')

        save_response = self.client.post(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/1/?plan={source_plan.id}&athlete={athlete.id}&source=flex",
            {
                "plan": str(source_plan.id),
                "athlete": str(athlete.id),
                "source": "flex",
                "core_text": "1000m z3",
            },
        )
        self.assertEqual(save_response.status_code, 200)
        self.assertFalse(TrainingSlot.objects.filter(plan=source_plan, athlete=athlete).exists())
        slot = TrainingSlot.objects.get(plan=flex_plan, athlete=athlete, date=day, slot_index=1)
        self.assertEqual(slot.core_text(), "1000m z3")

    def test_edit_access_coach_can_add_wucd_to_shared_base_trainer_training_in_ayc(self):
        owner = get_user_model().objects.create_user(
            username="ayc-base-shared-owner", password="secret", is_staff=True
        )
        shared_coach = get_user_model().objects.create_user(
            username="ayc-base-shared-edit-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="Shared Base AYC Athlete",
            birth_year=2000,
            gender="X",
            is_private=False,
        )
        plan = TrainingPlan.objects.create(
            owner=owner,
            name="Shared base trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        day = date.today()
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=plan,
        )
        source_slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
        source_slot.segments.create(type="CORE", text="1000m z2", order=0)
        CoachAccess.objects.create(owner=owner, grantee=shared_coach, can_edit=True)

        self.client.force_login(shared_coach)
        self.client.post("/", {"coach_view_owner": str(owner.id)})

        response = self.client.post(
            f"/athlete/year/?year={day.year}&athlete={athlete.id}",
            {
                "date": day.isoformat(),
                "slot_index": "1",
                "plan": str(plan.id),
                "slot_text": "1000m z2",
                "wu_text": "800m",
                "core_text": "1000m z2",
                "cd_text": "600m",
            },
        )
        self.assertEqual(response.status_code, 200)
        saved = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=day, slot_index=1)
        segments = list(saved.segments.order_by("order", "id"))
        self.assertEqual([segment.type for segment in segments], ["WU", "CORE", "CD"])
        self.assertEqual(segments[0].zone, "0")
        self.assertEqual(segments[-1].zone, "0")

    def test_athlete_year_modal_uses_flex_plan_when_source_plan_is_trainer_planning(self):
        owner = get_user_model().objects.create_user(
            username="ayc-source-owner", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=owner,
            name="AYC Source Plan Athlete",
            birth_year=2000,
            gender="X",
        )
        source_plan = TrainingPlan.objects.create(
            owner=owner,
            name="AYC source trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        flex_plan = TrainingPlan.objects.create(owner=owner, name="Flex Planner ayc source owner")
        self.client.force_login(owner)

        day = date.today()
        open_response = self.client.get(
            f"/slot-modal/{day.year}/{day.month}/{day.day}/2/?plan={source_plan.id}&athlete={athlete.id}&source=athlete_year"
        )
        self.assertEqual(open_response.status_code, 200)
        self.assertContains(open_response, f'value="{flex_plan.id}"')

    def test_ayc_modal_prefers_individual_base_training_over_shared_flex_slot(self):
        coach = get_user_model().objects.create_user(
            username="ayc-base-modal-coach", password="secret", is_staff=True
        )
        athlete_name = "AYC Base Modal Athlete"
        athlete_user = get_user_model().objects.create_user(
            username=athlete_name, password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach, name=athlete_name, birth_year=2000, gender="X"
        )
        flex_plan = TrainingPlan.objects.create(owner=coach, name="Flex Planner AYC base modal")
        day = date.today()
        base_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=base_block,
            weekday=day.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="WU=Geen\nSPR=Z2\nCORE=DL 40' Z2 8000m",
        )
        shared_slot = TrainingSlot.objects.create(
            plan=flex_plan, date=day, slot_index=1
        )
        shared_slot.segments.create(type="CORE", text="DL 30' Z1", zone="1", order=1)
        self.client.force_login(athlete_user)

        modal_url = (
            f"/slot-modal/{day:%Y/%m/%d}/1/?plan={flex_plan.id}"
            f"&athlete={athlete.id}&source=athlete_year"
            "&prefill_wu=Geen&prefill_sprint=Z2"
            "&prefill_core=DL%2040%27%20Z2%208000m"
        )
        modal = self.client.get(modal_url)
        self.assertEqual(modal.status_code, 200)
        self.assertEqual(modal.context["wu_text"], "Geen")
        self.assertEqual(modal.context["sprint_text"], "Z2")
        self.assertEqual(modal.context["core_text"], "DL 40' Z2 8000m")

        # An explicit athlete-specific override remains the source of truth.
        personal_slot = TrainingSlot.objects.create(
            plan=flex_plan, athlete=athlete, date=day, slot_index=1
        )
        personal_slot.segments.create(
            type="CORE", text="Personal override", zone="3", order=1
        )
        override_modal = self.client.get(modal_url)
        self.assertEqual(override_modal.status_code, 200)
        self.assertEqual(override_modal.context["core_text"], "Personal override")

    def test_athlete_cannot_edit_future_training_in_ayc_slot_modal(self):
        coach = get_user_model().objects.create_user(
            username="future-ayc-coach", password="secret"
        )
        athlete_user = get_user_model().objects.create_user(
            username="Future AYC Athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Future AYC Athlete", birth_year=2000, gender="X"
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Future AYC plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        future_day = date.today() + timedelta(days=1)

        self.client.force_login(athlete_user)
        response = self.client.post(
            f"/slot-modal/{future_day:%Y/%m/%d}/1/?athlete={athlete.id}&plan={plan.id}&source=athlete_year",
            {
                "athlete": str(athlete.id),
                "plan": str(plan.id),
                "source": "athlete_year",
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            TrainingSlot.objects.filter(athlete=athlete, date=future_day, slot_index=1).exists()
        )

        past_day = date.today() - timedelta(days=1)
        empty_slot_response = self.client.post(
            f"/slot-modal/{past_day:%Y/%m/%d}/2/?athlete={athlete.id}&plan={plan.id}&source=athlete_year",
            {
                "athlete": str(athlete.id),
                "plan": str(plan.id),
                "source": "athlete_year",
                "core_text": "1000m z3",
            },
        )
        self.assertEqual(empty_slot_response.status_code, 403)
        self.assertFalse(
            TrainingSlot.objects.filter(athlete=athlete, date=past_day, slot_index=2).exists()
        )

        self.client.force_login(coach)
        coach_response = self.client.post(
            f"/slot-modal/{future_day:%Y/%m/%d}/1/?athlete={athlete.id}&plan={plan.id}&source=athlete_year",
            {
                "athlete": str(athlete.id),
                "plan": str(plan.id),
                "source": "athlete_year",
                "core_text": "1000m z3",
            },
        )
        self.assertEqual(coach_response.status_code, 200)
        self.assertTrue(
            TrainingSlot.objects.filter(athlete=athlete, date=future_day, slot_index=1).exists()
        )

    def test_athlete_with_extended_edit_rights_can_add_future_ayc_training(self):
        coach = get_user_model().objects.create_user(
            username="extended-rights-coach", password="secret"
        )
        athlete_user = get_user_model().objects.create_user(
            username="Extended Rights Athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Extended Rights Athlete",
            birth_year=2000,
            gender="X",
            extended_edit_rights=True,
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Extended rights plan")
        future_day = date.today() + timedelta(days=1)

        self.client.force_login(athlete_user)
        response = self.client.post(
            f"/slot-modal/{future_day:%Y/%m/%d}/2/?athlete={athlete.id}&plan={plan.id}&source=athlete_year",
            {
                "athlete": str(athlete.id),
                "plan": str(plan.id),
                "source": "athlete_year",
                "core_text": "1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertTrue(
            TrainingSlot.objects.filter(athlete=athlete, date=future_day, slot_index=2).exists()
        )

    def test_extended_rights_show_am_pm_evaluations_on_empty_future_day(self):
        coach = get_user_model().objects.create_user(
            username="empty-evaluation-coach", password="secret"
        )
        athlete_user = get_user_model().objects.create_user(
            username="Empty Evaluation Athlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Empty Evaluation Athlete",
            birth_year=2000,
            gender="X",
            extended_edit_rights=True,
        )
        future_day = date.today() + timedelta(days=1)

        self.client.force_login(athlete_user)
        page = self.client.get(f"/athlete/year/?year={future_day.year}&athlete={athlete.id}")
        self.assertEqual(page.status_code, 200)
        report = next(
            cell
            for week in page.context["week_rows"]
            for cell in week["cells3"]
            if cell["day"] == future_day
        )
        self.assertTrue(report["has_slot1"])
        self.assertTrue(report["has_slot2"])
        self.assertContains(page, f'data-date="{future_day:%Y-%m-%d}"', html=False)
        self.assertContains(page, 'data-t1-enabled="1"', html=False)
        self.assertContains(page, 'data-t2-enabled="1"', html=False)

        response = self.client.post(
            f"/athlete/year/?year={future_day.year}&athlete={athlete.id}",
            {
                "date": future_day.isoformat(),
                "slot_index": "1",
                "report_submit": "1",
                "check_status": "done_as_planned",
                "rpe": "5",
                "pain": AthleteDayCheck.PAIN_NONE,
                "report_comment": "Future watch report",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            AthleteDayCheck.objects.filter(
                athlete=athlete, date=future_day, slot_index=1, comment="Future watch report"
            ).exists()
        )

    def test_athlete_year_pm_training_contains_modal_prefill_values(self):
        template_path = get_template("core/athlete_year_calendar.html").origin.name
        template_source = Path(template_path).read_text(encoding="utf-8")
        self.assertIn('if (aycTrainingIsEditable(box.getAttribute("data-date")))', template_source)
        pm_desktop_block = template_source.split(
            '<tr class="slotrow {% if today >= w.week_start and today <= w.week_end %}current-week{% endif %}">',
            1,
        )[1].split("{% if show_training_reports %}", 1)[0]

        for field in ("wu", "mob", "sprint", "core", "core2", "alt", "cd"):
            self.assertIn(f'data-prefill-{field}=', pm_desktop_block)


class SegmentRepTimeDisplayTests(TestCase):
    def test_zone_hr_label_uses_manual_zone_heart_rate(self):
        athlete = Athlete.objects.create(
            name="HR Runner",
            birth_year=2000,
            gender="X",
            zone_hr_bpm={"1": 145, "2": 160, "3": 172},
        )
        segment = TrainingSegment(type="CORE", text="20' z2", zone="2", duration_s=1200)

        self.assertEqual(_segment_hr_label(athlete, segment), "HR160")

    def test_zone_hr_label_accepts_text_ranges_and_z4_z5(self):
        athlete = Athlete.objects.create(
            name="Text HR Runner",
            birth_year=2000,
            gender="X",
            zone_hr_bpm={"4": "160-170", "5": "max 170"},
        )

        self.assertEqual(
            _segment_hr_label(
                athlete,
                TrainingSegment(type="CORE", text="400m z4", zone="4"),
            ),
            "HR160-170",
        )
        self.assertEqual(
            _segment_hr_label(
                athlete,
                TrainingSegment(type="CORE", text="200m z5", zone="5"),
            ),
            "HRmax 170",
        )

    def test_zone_hr_label_lists_distinct_zones_for_compound_segment(self):
        athlete = Athlete.objects.create(
            name="Compound HR Runner",
            birth_year=2000,
            gender="X",
            zone_hr_bpm={"1": 145, "2": 160, "3": 172},
        )
        segment = TrainingSegment(
            type="CORE",
            text="4*(300m z2-100m z1)",
            zone="2",
        )

        self.assertEqual(_segment_hr_label(athlete, segment), "HR160/HR<145")

    def test_progressive_zone_hr_label_uses_arrow(self):
        athlete = Athlete.objects.create(
            name="Progressive HR Runner",
            birth_year=2000,
            gender="X",
            zone_hr_bpm={"1": 145, "2": 155, "3": 165},
        )
        segment = TrainingSegment(type="CORE", text="1000m z2>z3")

        self.assertEqual(_segment_hr_label(athlete, segment), "HR155-->HR165")

    def test_progressive_zone_hr_label_includes_intermediate_configured_zones(self):
        athlete = Athlete.objects.create(
            name="Long Progressive HR Runner",
            birth_year=2000,
            gender="X",
            zone_hr_bpm={"1": 145, "2": 155, "3": 165},
        )
        segment = TrainingSegment(type="CORE", text="1000m z1>z4")

        self.assertEqual(_segment_hr_label(athlete, segment), "HR<145-->HR155-->HR165")

    def test_display_text_includes_hr_next_to_indicative_time(self):
        athlete = Athlete.objects.create(
            name="Displayed HR Runner",
            birth_year=2000,
            gender="X",
            zone_speed_mps={"2": 1000 / 300},
            zone_hr_bpm={"2": 160},
        )
        segment = TrainingSegment(type="CORE", text="20' z2", zone="2", duration_s=1200)

        class Segments:
            def all(self):
                return [segment]

        class Slot:
            segments = Segments()

        _annotate_slot_segment_display_times(Slot(), athlete)

        self.assertEqual(segment.display_text, "20' z2 (5:00 min/km; HR160)")

    def test_compound_reps_show_split_times_for_current_and_goal_pr(self):
        athlete = Athlete.objects.create(
            name="Runner",
            birth_year=2000,
            gender="X",
            pr_1500_s=295,
            target_pr_1500_s=285,
        )
        segment = TrainingSegment(
            type="CORE",
            text="2*(600m-400m) t15",
            t_type="1500",
            reps=2,
            distance_m=1000,
            norm_distance_m=2000,
        )

        self.assertEqual(_segment_rep_time_label(athlete, segment), "1:58/1:19-->1:54/1:16")

    def test_compound_reps_use_zones_inside_parentheses_per_part(self):
        athlete = Athlete.objects.create(
            name="Zone Runner",
            birth_year=2000,
            gender="X",
            zone_speed_mps={
                "1": 100 / 30,
                "2": 300 / 76,
                "3": 3.4,
                "4": 3.8,
                "5": 4.2,
                "6": 4.6,
            },
        )
        segment = TrainingSegment(
            type="CORE",
            text="24*(300m z2-100m z1)",
            reps=24,
            distance_m=400,
            norm_distance_m=9600,
        )

        self.assertEqual(_segment_rep_time_label(athlete, segment), "1:16/0:30")

    def test_compound_reps_keep_outer_zone_for_all_parts(self):
        athlete = Athlete.objects.create(
            name="Outer Zone Runner",
            birth_year=2001,
            gender="X",
            zone_speed_mps={
                "1": 100 / 30,
                "2": 300 / 76,
                "3": 3.4,
                "4": 3.8,
                "5": 4.2,
                "6": 4.6,
            },
        )
        segment = TrainingSegment(
            type="CORE",
            text="24*(300m-100m) z2",
            zone="2",
            reps=24,
            distance_m=400,
            norm_distance_m=9600,
        )

        self.assertEqual(_segment_rep_time_label(athlete, segment), "1:16/0:25")

    def test_duration_reps_show_current_and_goal_t_pace(self):
        athlete = Athlete.objects.create(
            name="Time Runner",
            birth_year=2000,
            gender="X",
            pr_1500_s=300,
            target_pr_1500_s=285,
        )
        segment = TrainingSegment(
            type="CORE",
            text="10*1' t15",
            t_type="1500",
            reps=10,
            duration_s=600,
        )

        self.assertEqual(_segment_rep_time_label(athlete, segment), "3:20-->3:10 min/km")

    def test_duration_segment_shows_zone_pace(self):
        athlete = Athlete.objects.create(
            name="Zone Time Runner",
            birth_year=2000,
            gender="X",
            zone_speed_mps={"3": 1000 / 240},
        )
        segment = TrainingSegment(
            type="CORE",
            text='90" z3',
            zone="3",
            duration_s=90,
        )

        self.assertEqual(_segment_rep_time_label(athlete, segment), "4:00 min/km")


class RaceSelectDisplayTests(TestCase):
    def test_hide_past_events_is_a_persistent_user_preference(self):
        from unittest.mock import patch

        coach = get_user_model().objects.create_user(username="hide-past-coach", is_staff=True)
        RaceEvent.objects.create(owner=coach, name="Yesterday race", date=date(2026, 11, 30))
        RaceEvent.objects.create(owner=coach, name="Today race", date=date(2026, 12, 1))
        RaceEvent.objects.create(owner=coach, name="Ongoing race", date=date(2026, 11, 30), end_date=date(2026, 12, 2))
        self.client.force_login(coach)
        url = reverse("race_calendar")
        with patch("core.views.coach.timezone.localdate", return_value=date(2026, 12, 1)):
            self.assertContains(self.client.get(url, {"year": 2026}), "Yesterday race")
            save = {"action": "save_hide_past_events", "year": 2026, "show_all": "1"}
            self.assertEqual(self.client.post(url, {**save, "hide_past_events": "1"}).status_code, 302)
            for period in ("full", "indoor"):
                page = self.client.get(url, {"year": 2026, "period": period, "view": "year_list"})
                self.assertTrue(page.context["hide_past_events"])
                self.assertNotContains(page, "Yesterday race")
                self.assertContains(page, "Today race")
                self.assertContains(page, "Ongoing race")
            self.assertEqual(self.client.post(url, save).status_code, 302)
            self.assertContains(self.client.get(url, {"year": 2026}), "Yesterday race")

    def test_distance_categories_are_editable_and_enforced_per_athlete(self):
        coach = get_user_model().objects.create_user(username="race-category-coach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Test runner", birth_year=2000, gender="V")
        race = RaceEvent.objects.create(owner=coach, name="Cross country", date="2026-12-10")
        original = race.distances.create(distance="custom", custom_distance_m=8500)
        self.assertEqual(original.category, "")
        self.client.force_login(coach)
        response = self.client.post(reverse("race_calendar_distance_add", args=[race.pk]), {
            f"category_{original.pk}": "M", "custom_distance_m": 8500, "new_category": "V",
        })
        self.assertEqual(response.status_code, 302)
        original.refresh_from_db()
        women = race.distances.get(category="V")
        self.assertEqual(original.display_category_distance, "8500m · Men")
        self.assertEqual(women.display_category_distance, "8500m · Women")
        page = self.client.get("/race-calendar/?year=2026&show_all=1")
        self.assertContains(page, f'name="category_{original.pk}"')
        row = next(row for row in page.context["race_rows"] if row["race"] == race)
        cells = next(row["distance_entries"] for row in row["athlete_rows"] if row["athlete"] == athlete)
        self.assertEqual([cell["distance"] for cell in cells], [women])
        response = self.client.post(reverse("race_calendar_entries_save", args=[race.pk]), {
            "athletes": [athlete.pk], f"coach_{athlete.pk}_{original.pk}": "1",
            f"coach_{athlete.pk}_{women.pk}": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(RaceEntry.objects.filter(athlete=athlete).values_list("race_distance_id", flat=True)), [women.pk])

    def test_save_distances_keeps_indoor_season_anchor_year(self):
        coach = get_user_model().objects.create_user(username="indoorreturncoach", is_staff=True)
        race = RaceEvent.objects.create(owner=coach, name="January indoor meeting", date="2027-01-16")
        self.client.force_login(coach)
        page = self.client.get("/race-calendar/?year=2026&view=year_list&period=indoor")
        self.assertContains(page, 'name="year" value="2026"')
        response = self.client.post(f"/race-calendar/{race.id}/distances/add/", {
            "year": "2026", "view": "year_list", "period": "indoor", "distances": "1500",
            "race_type_filter": "race_other", "show_all": "1",
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["year"], 2026)
        self.assertEqual(response.context["period_mode"], "indoor")
        self.assertEqual(response.context["view_mode"], "year_list")
        self.assertContains(response, "January indoor meeting")
        self.assertTrue(race.distances.filter(distance="1500").exists())

    def test_multiday_race_creation_and_validation_keep_single_day_default(self):
        coach = get_user_model().objects.create_user(username="multidaycoach", is_staff=True)
        self.client.force_login(coach)
        single = self.client.post("/race-calendar/?year=2026&view=year_list", {
            "name": "Single meeting", "date": "2026-07-16", "end_date": "2026-07-18", "view": "year_list",
        })
        self.assertEqual(single.status_code, 302)
        self.assertIsNone(RaceEvent.objects.get(name="Single meeting").end_date)
        multi = self.client.post("/race-calendar/?year=2026&view=year_list", {
            "name": "Three day nationals", "date": "2026-07-16", "multiple_days": "1", "end_date": "2026-07-18", "view": "year_list", "race_type": "championship",
        }, follow=True)
        self.assertEqual(multi.status_code, 200)
        self.assertEqual(RaceEvent.objects.get(name="Three day nationals").end_date, date(2026, 7, 18))
        self.assertEqual(RaceEvent.objects.get(name="Three day nationals").race_type, "championship")
        self.assertEqual(RaceEvent.objects.get(name="Single meeting").race_type, "race_other")
        self.assertContains(multi, "18-07-2026")
        for end_date in ("2026-07-15", ""):
            invalid = self.client.post("/race-calendar/?year=2026&view=year_list", {
                "name": "Invalid meeting", "date": "2026-07-16", "multiple_days": "1", "end_date": end_date,
            })
            self.assertEqual(invalid.status_code, 200)
            self.assertTrue(invalid.context["errors"])
            self.assertFalse(RaceEvent.objects.filter(name="Invalid meeting").exists())

    def test_multiday_race_crossing_year_is_visible_on_all_calendar_days(self):
        coach = get_user_model().objects.create_user(username="multiyearcoach", is_staff=True)
        race = RaceEvent.objects.create(owner=coach, name="New year meeting", date="2026-12-31", end_date="2027-01-02")
        self.client.force_login(coach)
        page = self.client.get("/race-calendar/?year=2027&view=calendar&period=full")
        self.assertEqual([row["race"].id for row in page.context["race_rows"]], [race.id])
        cells = [cell for month in page.context["month_rows"] for week in month["weeks"] for cell in week if cell["in_month"]]
        self.assertEqual([cell["day"] for cell in cells if cell["races"]], [date(2027, 1, 1), date(2027, 1, 2)])

    def test_race_type_filter_combines_with_athlete_filter_and_survives_save(self):
        coach = get_user_model().objects.create_user(username="typefiltercoach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Type filter athlete", birth_year=2000, gender="X")
        races = {}
        for value, label in RaceEvent.RACE_TYPE_CHOICES:
            race = RaceEvent.objects.create(owner=coach, name=f"Meeting {value}", date="2026-07-16", race_type=value)
            distance = RaceEventDistance.objects.create(race=race, distance="1500")
            races[value] = race
            if value == "championship":
                RaceEntry.objects.create(race_distance=distance, athlete=athlete, coach_selected=True)
        self.client.force_login(coach)
        for value in races:
            page = self.client.get(f"/race-calendar/?year=2026&view=year_list&race_type_filter={value}")
            self.assertEqual([row["race"].id for row in page.context["race_rows"]], [races[value].id])
            self.assertContains(page, 'id="raceTypeFilter"')
        filtered = self.client.get(f"/race-calendar/?year=2026&view=year_list&race_type_filter=race_other&race_athlete=athlete:{athlete.id}&show_all=0")
        self.assertEqual(filtered.context["race_rows"], [])
        saved = self.client.post(f"/race-calendar/{races['championship'].id}/distances/add/", {
            "view": "year_list", "race_type_filter": "championship", "distances": "5000",
        }, follow=True)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.context["race_type_filter"], "championship")
        self.assertEqual([row["race"].id for row in saved.context["race_rows"]], [races["championship"].id])

    def test_race_delete_requires_no_selected_athletes_even_outside_filter(self):
        coach = get_user_model().objects.create_user(username="deletecoach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Linked athlete", birth_year=2000, gender="X")
        other = Athlete.objects.create(owner=coach, name="Filter athlete", birth_year=2000, gender="X")
        self.client.force_login(coach)
        for flag in ("coach_selected", "athlete_selected", "target_selected"):
            with self.subTest(flag=flag):
                race = RaceEvent.objects.create(owner=coach, name="Protected meeting", date="2026-07-16")
                distance = RaceEventDistance.objects.create(race=race, distance="1500")
                entry = RaceEntry.objects.create(race_distance=distance, athlete=athlete, **{flag: True})
                page = self.client.get(f"/race-calendar/?year=2026&view=year_list&race_athlete=athlete:{other.id}&show_all=1")
                row = next(row for row in page.context["race_rows"] if row["race"].id == race.id)
                self.assertFalse(row["can_delete"])
                response = self.client.post(f"/race-calendar/{race.id}/delete/")
                self.assertEqual(response.status_code, 409)
                self.assertTrue(RaceEvent.objects.filter(id=race.id).exists())
                self.assertTrue(RaceEntry.objects.filter(id=entry.id).exists())
                saved = self.client.post(f"/race-calendar/{race.id}/entries/save/", {
                    "athletes": str(athlete.id),
                }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                self.assertEqual(saved.status_code, 200)
                if flag == "athlete_selected":
                    # A coach cannot clear the athlete's own checkbox.
                    self.assertFalse(saved.json()["can_delete"])
                    RaceEntry.objects.filter(id=entry.id).update(athlete_selected=False)
                    saved = self.client.post(f"/race-calendar/{race.id}/entries/save/", {
                        "athletes": str(athlete.id),
                    }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                self.assertTrue(saved.json()["can_delete"])
                deleted = self.client.post(f"/race-calendar/{race.id}/delete/", {"view": "year_list"})
                self.assertEqual(deleted.status_code, 302)
                self.assertFalse(RaceEvent.objects.filter(id=race.id).exists())

    def test_race_type_defaults_saves_and_colors_list(self):
        coach = get_user_model().objects.create_user(username="typecoach", is_staff=True)
        other = get_user_model().objects.create_user(username="typeother", is_staff=True)
        race = RaceEvent.objects.create(owner=coach, name="Typed meeting", date="2026-07-16")
        self.assertEqual(race.race_type, "race_other")
        self.client.force_login(coach)
        for value, label in RaceEvent.RACE_TYPE_CHOICES:
            response = self.client.post(f"/race-calendar/{race.id}/type/", {"race_type": value})
            self.assertEqual(response.status_code, 200)
            race.refresh_from_db()
            self.assertEqual(race.race_type, value)
            page = self.client.get("/race-calendar/?year=2026&view=year_list")
            self.assertContains(page, f'race-list-item race-type-{value}')
            self.assertContains(page, label)
        invalid = self.client.post(f"/race-calendar/{race.id}/type/", {"race_type": "invalid"})
        self.assertEqual(invalid.status_code, 400)
        self.client.force_login(other)
        self.assertEqual(self.client.post(f"/race-calendar/{race.id}/type/", {"race_type": "race_gold"}).status_code, 404)

    def test_athlete_cannot_change_shared_race_type(self):
        coach = get_user_model().objects.create_user(username="typeowner", is_staff=True)
        user = get_user_model().objects.create_user(username="typeathlete")
        Athlete.objects.create(owner=coach, name="typeathlete", birth_year=2000, gender="X")
        race = RaceEvent.objects.create(owner=coach, name="Shared typed meeting", date="2026-07-16")
        self.client.force_login(user)
        response = self.client.post(f"/race-calendar/{race.id}/type/", {"race_type": "championship"})
        self.assertEqual(response.status_code, 403)
        race.refresh_from_db()
        self.assertEqual(race.race_type, "race_other")

    def test_year_planner_embeds_working_race_list_and_preserves_mode_after_add(self):
        coach = get_user_model().objects.create_user(username="yearracecoach", is_staff=True)
        other = get_user_model().objects.create_user(username="otherracecoach", is_staff=True)
        RaceEvent.objects.create(owner=other, name="Private other race", date="2026-07-16")
        self.client.force_login(coach)
        planner = self.client.get("/planning/year/?year=2026")
        self.assertContains(planner, 'id="yearRaceToggle"')
        self.assertContains(planner, 'id="yearPlannerBack"')
        self.assertContains(planner, 'plannerBack.hidden = opening')
        self.assertContains(planner, 'opening ? "← Year Planner"')
        self.assertContains(planner, "view=year_list")

        response = self.client.post("/race-calendar/?view=year_list&year=2026", {
            "view": "year_list", "period": "full", "name": "Embedded meeting", "date": "2026-07-16",
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["view_mode"], "year_list")
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertContains(response, "Embedded meeting")
        self.assertNotContains(response, "Private other race")
        self.assertNotContains(response, 'aria-label="View mode"')
        self.assertNotContains(response, "view=calendar")
        self.assertContains(response, 'name="view" value="year_list"')
        race = RaceEvent.objects.get(owner=coach, name="Embedded meeting")
        added = self.client.post(f"/race-calendar/{race.id}/distances/add/", {
            "view": "year_list", "period": "full", "distances": "1500",
        }, follow=True)
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.context["view_mode"], "year_list")
        self.assertTrue(race.distances.filter(distance="1500").exists())

        standalone = self.client.get("/race-calendar/?year=2026&view=calendar")
        self.assertContains(standalone, 'aria-label="View mode"')
        self.assertEqual(standalone["X-Frame-Options"], "DENY")

    def test_embedded_race_list_keeps_athlete_selection_private(self):
        coach = get_user_model().objects.create_user(username="embeddedowner", is_staff=True)
        user = get_user_model().objects.create_user(username="embeddedathlete")
        Athlete.objects.create(owner=coach, name="embeddedathlete", birth_year=2000, gender="X")
        Athlete.objects.create(owner=coach, name="Private teammate", birth_year=2000, gender="X")
        race = RaceEvent.objects.create(owner=coach, name="Athlete meeting", date="2026-07-16")
        RaceEventDistance.objects.create(race=race, distance="1500")
        self.client.force_login(user)
        response = self.client.get("/race-calendar/?year=2026&view=year_list")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Athlete meeting")
        self.assertNotContains(response, "Private teammate")
        self.assertNotContains(response, 'aria-label="View mode"')

    def test_athlete_uses_race_calendar_with_own_selection_controls(self):
        coach = get_user_model().objects.create_user(
            username="calendarowner", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="calendarathlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach, name="calendarathlete", birth_year=2000, gender="X"
        )
        race = RaceEvent.objects.create(owner=coach, name="Shared race", date="2026-07-16")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        self.client.force_login(athlete_user)

        response = self.client.get("/race-calendar/?year=2026&period=full")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["view_mode"], "list")
        self.assertContains(response, "Shared race")
        self.assertContains(response, "calendarathlete")
        self.assertContains(response, "Add race")
        self.assertContains(response, 'class="race-entry-athlete"', html=False)
        self.assertContains(response, "open>", html=False)
        self.assertContains(
            response,
            f'name="coach_{athlete.id}_{distance.id}" value="1"  disabled',
            html=False,
        )
        self.assertContains(
            response,
            f'name="athlete_{athlete.id}_{distance.id}" value="1"',
            html=False,
        )
        self.assertNotContains(response, "Save selections")
        self.assertContains(response, 'data-auto-save="1"', html=False)

        athlete_calendar = self.client.get("/race-calendar/?year=2026&view=calendar&period=full")
        self.assertContains(athlete_calendar, 'class="race-calendar-event race-calendar-none"', html=False)
        self.assertNotContains(athlete_calendar, '<span class="race-calendar-count">', html=False)

        auto_save_response = self.client.post(
            f"/race-calendar/{race.id}/entries/save/",
            {f"athlete_{athlete.id}_{distance.id}": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(auto_save_response.status_code, 200)
        self.assertEqual(auto_save_response.json(), {"ok": True, "can_delete": False})
        self.assertTrue(RaceEntry.objects.get(race_distance=distance, athlete=athlete).athlete_selected)

        add_from_list = self.client.post(
            "/race-calendar/",
            {
                "name": "Athlete list race",
                "date": "2026-09-01",
                "view": "list",
                "period": "full",
            },
        )
        self.assertEqual(add_from_list.status_code, 302)
        self.assertTrue(
            RaceEvent.objects.filter(owner=coach, name="Athlete list race").exists()
        )
        athlete_distance_response = self.client.post(
            f"/race-calendar/{race.id}/distances/add/",
            {
                "distances": "800",
                "remove_distances": str(distance.id),
                "view": "list",
                "period": "full",
            },
        )
        self.assertEqual(athlete_distance_response.status_code, 302)
        self.assertTrue(RaceEventDistance.objects.filter(id=distance.id).exists())
        self.assertTrue(
            RaceEventDistance.objects.filter(race=race, distance="800").exists()
        )
        athlete_distance_page = self.client.get(
            "/race-calendar/?year=2026&view=list&period=full"
        )
        self.assertContains(athlete_distance_page, "Save distances")
        self.assertNotContains(athlete_distance_page, 'name="remove_distances"', html=False)

        athlete_calendar_add = self.client.get(
            "/race-calendar/?year=2026&view=calendar&period=full"
        )
        self.assertContains(athlete_calendar_add, 'id="addRaceDateModal"', html=False)
        self.assertContains(athlete_calendar_add, 'data-bs-target="#addRaceDateModal"', html=False)
        add_from_calendar = self.client.post(
            "/race-calendar/",
            {
                "name": "Athlete calendar race",
                "date": "2026-09-02",
                "view": "calendar",
                "period": "full",
            },
        )
        self.assertEqual(add_from_calendar.status_code, 302)
        self.assertTrue(
            RaceEvent.objects.filter(owner=coach, name="Athlete calendar race").exists()
        )

        participating_calendar = self.client.get(
            "/race-calendar/?year=2026&view=calendar&period=full"
        )
        self.assertContains(participating_calendar, 'class="race-calendar-event race-calendar-pending"', html=False)
        self.assertNotContains(participating_calendar, '<span class="race-calendar-count">', html=False)

        planning_response = self.client.get("/planning/")
        self.assertNotContains(planning_response, 'href="/race-calendar/"', html=False)
        self.assertNotContains(planning_response, "/race-select/?scope=athlete", html=False)

    def test_race_agreement_changes_pending_pill_to_filled_target_pill(self):
        coach = get_user_model().objects.create_user(
            username="agreementcoach", password="secret", is_staff=True
        )
        athlete_user = get_user_model().objects.create_user(
            username="agreementathlete", password="secret"
        )
        athlete = Athlete.objects.create(
            owner=coach, name="agreementathlete", birth_year=2000, gender="X"
        )
        plan = TrainingPlan.objects.create(
            owner=coach,
            name="Agreement plan",
            start_date="2026-01-01",
            end_date="2026-12-31",
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        race = RaceEvent.objects.create(owner=coach, name="Agreement race", date="2026-07-16")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")

        self.client.force_login(coach)
        coach_response = self.client.post(
            f"/race-calendar/{race.id}/entries/save/",
            {
                "athletes": str(athlete.id),
                f"coach_{athlete.id}_{distance.id}": "1",
                "view": "list",
                "period": "full",
            },
        )
        self.assertEqual(coach_response.status_code, 302)
        entry = RaceEntry.objects.get(race_distance=distance, athlete=athlete)
        self.assertTrue(entry.coach_selected)
        self.assertFalse(entry.athlete_selected)
        pending_segment = TrainingSegment.objects.filter(
            slot__athlete=athlete, text__contains="Agreement race", special="RACE_PENDING"
        ).first()
        self.assertIsNotNone(pending_segment)
        pending_html = get_template("core/partials/segment_display.html").render(
            {"seg": pending_segment}
        )
        self.assertIn("pill-race-pending", pending_html)
        pending_calendar = self.client.get(
            "/race-calendar/?year=2026&view=list&period=full"
        )
        self.assertNotContains(pending_calendar, "race-summary-pill", html=False)

        self.client.force_login(athlete_user)
        athlete_pending_calendar = self.client.get(
            "/race-calendar/?year=2026&period=full"
        )
        self.assertContains(athlete_pending_calendar, "race-choice-pending", html=False)
        self.assertContains(athlete_pending_calendar, "1500m")
        self.assertContains(athlete_pending_calendar, "refreshAthleteRacePill", html=False)

        athlete_response = self.client.post(
            f"/race-calendar/{race.id}/entries/save/",
            {
                f"athlete_{athlete.id}_{distance.id}": "1",
                f"target_{athlete.id}_{distance.id}": "1",
                "view": "list",
                "period": "full",
            },
        )
        self.assertEqual(athlete_response.status_code, 302)
        entry.refresh_from_db()
        self.assertTrue(entry.coach_selected)
        self.assertTrue(entry.athlete_selected)
        self.assertTrue(entry.target_selected)
        confirmed_segment = TrainingSegment.objects.filter(
            slot__athlete=athlete, text__contains="Agreement race", special="IMPORTANT_RACE"
        ).first()
        self.assertIsNotNone(confirmed_segment)
        confirmed_html = get_template("core/partials/segment_display.html").render(
            {"seg": confirmed_segment}
        )
        self.assertIn("pill-important-race", confirmed_html)

    def test_race_calendar_list_hides_distance_choices_until_race_is_opened(self):
        coach = get_user_model().objects.create_user(
            username="racecalendarcoach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Race list athlete", birth_year=2000, gender="X"
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=coach,
            name="Race group",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        base_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Race block",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=base_block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        race = RaceEvent.objects.create(
            owner=coach, name="Track meeting", date="2026-07-16"
        )
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(
            race_distance=distance,
            athlete=athlete,
            coach_selected=True,
            athlete_selected=True,
        )
        self.client.force_login(coach)

        response = self.client.get("/race-calendar/?year=2026&view=list&period=full")

        self.assertEqual(response.status_code, 200)
        source = response.content.decode()
        list_section = source.split('<div class="race-list">', 1)[1].split(
            '<div class="modal fade"', 1
        )[0]
        self.assertIn('class="race-list-item race-type-race_other"', list_section)
        self.assertIn(f'data-bs-target="#raceModal{race.id}"', list_section)
        self.assertIn("1500m", list_section)
        self.assertNotIn('name="distances"', list_section)
        self.assertNotIn("Save distances", list_section)
        self.assertContains(response, "race-list-columns", html=False)
        self.assertContains(response, 'class="race-distance-management"', html=False)
        self.assertContains(response, 'class="race-entry-athlete"', html=False)
        self.assertNotContains(response, "Save selections")
        self.assertContains(response, 'data-auto-save="1"', html=False)
        self.assertNotContains(response, "Open selected", html=False)
        self.assertContains(response, "refreshRaceSummary", html=False)
        self.assertContains(response, f'value="plan:{trainer_plan.id}"', html=False)
        self.assertContains(response, "Race group")
        self.assertContains(response, f'data-plan-ids="{trainer_plan.id}"', html=False)
        self.assertContains(response, 'class="race-distance-participants">· 1</span>', html=False)
        self.assertContains(response, 'class="race-participant-badge"', html=False)
        self.assertContains(response, 'class="race-filter-panel', html=False)
        self.assertContains(response, 'class="race-filter-form"', html=False)
        self.assertContains(response, 'class="race-add-panel', html=False)
        self.assertContains(response, 'class="race-month-group"', html=False)
        self.assertContains(response, "max-width: 1480px", html=False)
        self.assertContains(response, "grid-template-columns: repeat(auto-fit, minmax(410px, 1fr))", html=False)
        self.assertContains(response, f'value="athlete:{athlete.id}"', html=False)

        trainer_auto_save = self.client.post(
            f"/race-calendar/{race.id}/entries/save/",
            {
                "athletes": str(athlete.id),
                f"coach_{athlete.id}_{distance.id}": "1",
                f"target_{athlete.id}_{distance.id}": "1",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(trainer_auto_save.status_code, 200)
        self.assertEqual(trainer_auto_save.json(), {"ok": True, "can_delete": False})
        saved_entry = RaceEntry.objects.get(race_distance=distance, athlete=athlete)
        self.assertTrue(saved_entry.coach_selected)
        self.assertTrue(saved_entry.target_selected)

    def test_race_calendar_scope_filters_races_and_distance_counts(self):
        coach = get_user_model().objects.create_user(
            username="racefiltercoach", password="secret", is_staff=True
        )
        athlete_one = Athlete.objects.create(
            owner=coach, name="Filtered athlete", birth_year=2000, gender="X"
        )
        athlete_two = Athlete.objects.create(
            owner=coach, name="Other athlete", birth_year=2001, gender="X"
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=coach, name="Filtered group", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        PlanMembership.objects.create(plan=trainer_plan, athlete=athlete_one)
        shared_race = RaceEvent.objects.create(
            owner=coach, name="Shared filtered race", date="2026-07-16"
        )
        shared_distance = RaceEventDistance.objects.create(race=shared_race, distance="1500")
        RaceEntry.objects.create(race_distance=shared_distance, athlete=athlete_one, coach_selected=True)
        athlete_two_entry = RaceEntry.objects.create(
            race_distance=shared_distance,
            athlete=athlete_two,
            coach_selected=True,
            target_selected=True,
        )
        other_race = RaceEvent.objects.create(
            owner=coach, name="Other athlete race", date="2026-07-17"
        )
        other_distance = RaceEventDistance.objects.create(race=other_race, distance="800")
        RaceEntry.objects.create(race_distance=other_distance, athlete=athlete_two, coach_selected=True)
        self.client.force_login(coach)

        response = self.client.get(
            f"/race-calendar/?year=2026&view=list&period=full&race_group=plan:{trainer_plan.id}&race_athlete=athlete:{athlete_one.id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Shared filtered race")
        self.assertNotContains(response, "Other athlete race")
        self.assertContains(response, 'class="race-distance-participants">· 1</span>', html=False)
        self.assertNotContains(response, 'class="race-distance-participants">· 2</span>', html=False)
        self.assertContains(response, f'value="plan:{trainer_plan.id}" selected', html=False)
        self.assertContains(response, f'value="athlete:{athlete_one.id}" selected', html=False)
        top_athlete_selector = response.content.decode().split('id="raceAthlete"', 1)[1].split('</select>', 1)[0]
        self.assertIn(f'value="athlete:{athlete_one.id}" selected', top_athlete_selector)
        self.assertNotIn(f'value="athlete:{athlete_two.id}"', top_athlete_selector)
        self.assertContains(response, 'data-initial-filter="participating"', html=False)
        popup_athlete_filter = response.content.decode().split(
            'class="form-select form-select-sm race-athlete-filter"', 1
        )[1].split("</select>", 1)[0]
        self.assertIn('value="participating"', popup_athlete_filter)
        self.assertIn('value="participating" selected', popup_athlete_filter)
        self.assertNotIn("athlete:", popup_athlete_filter)
        self.assertContains(response, 'row.dataset.participating === "1"', html=False)
        self.assertContains(response, "this.form.querySelector('[name=show_all]').checked=false", html=False)
        self.assertNotRegex(response.content.decode(), r'name="show_all" value="1" checked')
        self.assertContains(response, 'class="form-check-input race-expand-toggle"', html=False)
        self.assertRegex(response.content.decode(), r'class="form-check-input race-expand-toggle"[^>]*checked')
        self.assertContains(response, '<span>Athlete</span><span>Attend</span><span>Distance</span><span>Trainer</span><span>Athlete</span><span>Target</span>', html=False)
        self.assertContains(response, 'class="race-entry-distance-list"', html=False)
        self.assertContains(
            response,
            '--race-entry-grid-columns: minmax(130px, 1fr) 54px 130px 64px 64px 64px;',
            html=False,
        )
        self.assertContains(response, 'grid-template-columns: var(--race-entry-grid-columns)', html=False)
        self.assertContains(
            response,
            'grid-template-columns: var(--race-entry-distance-columns)',
            html=False,
        )
        self.assertContains(response, '--race-entry-distance-columns: 54px 130px 64px 64px 64px;', html=False)
        self.assertContains(
            response,
            '--race-entry-grid-columns: minmax(0, 1fr) 36px 52px 36px 36px 36px;',
            html=False,
        )
        self.assertContains(
            response,
            '--race-entry-distance-columns: 36px 52px 36px 36px 36px;',
            html=False,
        )
        self.assertContains(response, 'row.open = toggle.checked', html=False)

        group_response = self.client.get(
            f"/race-calendar/?year=2026&view=list&period=full&race_group=plan:{trainer_plan.id}&race_athlete=all"
        )
        self.assertContains(group_response, 'data-initial-filter="participating"', html=False)
        self.assertNotRegex(
            group_response.content.decode(),
            r'name="show_all" value="1" checked',
        )

        scoped_calendar = self.client.get(
            f"/race-calendar/?year=2026&view=calendar&period=full&race_group=plan:{trainer_plan.id}&race_athlete=all&show_all=1"
        )
        self.assertContains(scoped_calendar, 'class="race-calendar-event race-calendar-pending"', html=False)
        self.assertContains(scoped_calendar, 'class="race-calendar-count">1</span>', html=False)
        self.assertNotContains(scoped_calendar, 'class="race-calendar-event race-calendar-target-pending"', html=False)

        all_calendar = self.client.get(
            "/race-calendar/?year=2026&view=calendar&period=full&race_group=all&race_athlete=all&show_all=1"
        )
        self.assertContains(all_calendar, 'class="race-calendar-event race-calendar-target-pending"', html=False)
        self.assertContains(all_calendar, 'class="race-calendar-count">2</span>', html=False)

        athlete_two_entry.athlete_selected = True
        athlete_two_entry.save(update_fields=["athlete_selected"])
        confirmed_calendar = self.client.get(
            "/race-calendar/?year=2026&view=calendar&period=full&race_group=all&race_athlete=all&show_all=1"
        )
        self.assertContains(confirmed_calendar, 'class="race-calendar-event race-calendar-target-confirmed"', html=False)

    def test_race_calendar_group_filter_only_lists_active_coach_plans(self):
        logged_in = get_user_model().objects.create_user(
            username="race-group-grantee", password="secret", is_staff=True
        )
        active_owner = get_user_model().objects.create_user(
            username="race-group-owner", password="secret", is_staff=True
        )
        CoachAccess.objects.create(owner=active_owner, grantee=logged_in, can_edit=True)
        own_plan = TrainingPlan.objects.create(
            owner=logged_in, name="Own hidden group", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        active_plan = TrainingPlan.objects.create(
            owner=active_owner, name="Active coach group", plan_kind=TrainingPlan.PLAN_KIND_TRAINER
        )
        self.client.force_login(logged_in)
        session = self.client.session
        session["active_coach_owner_id"] = active_owner.id
        session.save()

        response = self.client.get("/race-calendar/?year=2026&view=list")

        self.assertContains(response, "Active coach group")
        self.assertNotContains(response, "Own hidden group")
        self.assertContains(response, f'value="plan:{active_plan.id}"', html=False)
        self.assertNotContains(response, f'value="plan:{own_plan.id}"', html=False)

    def test_races_overview_redirects_directly_to_calendar(self):
        coach = get_user_model().objects.create_user(
            username="racesredirectcoach", password="secret", is_staff=True
        )
        self.client.force_login(coach)

        response = self.client.get("/races/")

        self.assertRedirects(response, "/race-calendar/", fetch_redirect_response=False)

    def test_target_checkbox_makes_race_important_without_athlete_checkbox(self):
        race = RaceEvent(name="Target Race", date="2026-07-16")
        distance = RaceEventDistance(race=race, distance="1500")
        athlete = Athlete(name="Runner", birth_year=2000, gender="X")
        entry = RaceEntry(
            race_distance=distance,
            athlete=athlete,
            coach_selected=False,
            athlete_selected=False,
            target_selected=True,
        )

        count = _race_selected_count(entry)

        self.assertEqual(count, 3)
        self.assertIn("Race!", _race_line_text(race, distance, count))


class StandardStrengthAccessTests(TestCase):
    def test_long_exercise_saves_and_invalid_edit_preserves_the_program(self):
        coach = get_user_model().objects.create_user(username="strength-long-row", is_staff=True)
        self.client.force_login(coach)
        exercise = "Dead bug. Tegenovergestelde arm en been langzaam uitstrekken. " * 6
        create = self.client.post(reverse("standard_strength_create"), {
            "name": "Atverni Base 5", "exercise": ["Doe de oefeningen 3 keer.", exercise],
            "sets": ["", "1"], "reps": ["", '55"'],
        })
        self.assertRedirects(create, reverse("standard_strength_list"))
        program = StandardStrengthProgram.objects.get(owner=coach)
        self.assertEqual(list(program.exercises.values_list("exercise", "sets", "reps")), [
            ("Doe de oefeningen 3 keer.", "", ""), (exercise.strip(), "1", '55"'),
        ])
        edit = self.client.post(reverse("standard_strength_edit", args=[program.pk]), {
            "name": "Changed name", "exercise": ["Replacement"], "sets": ["9" * 41],
        })
        self.assertContains(edit, "Row 1: Sets must be at most 40 characters.")
        self.assertContains(edit, "Replacement")
        program.refresh_from_db()
        self.assertEqual(program.name, "Atverni Base 5")
        self.assertEqual(program.exercises.count(), 2)

    def test_unused_program_requires_confirmation_before_permanent_delete(self):
        coach = get_user_model().objects.create_user(
            username="strengthdeletecoach", password="secret", is_staff=True,
        )
        program = StandardStrengthProgram.objects.create(owner=coach, name="Unused circuit")
        self.client.force_login(coach)

        confirmation = self.client.get(reverse("standard_strength_delete", args=[program.id]))

        self.assertContains(confirmation, "This cannot be undone")
        self.assertContains(confirmation, "Permanently delete")
        self.assertTrue(StandardStrengthProgram.objects.filter(pk=program.pk).exists())
        response = self.client.post(reverse("standard_strength_delete", args=[program.id]))
        self.assertRedirects(response, reverse("standard_strength_list"))
        self.assertFalse(StandardStrengthProgram.objects.filter(pk=program.pk).exists())

    def test_used_program_can_only_be_archived_and_restored(self):
        coach = get_user_model().objects.create_user(
            username="strengtharchivecoach", password="secret", is_staff=True,
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Strength history")
        slot = TrainingSlot.objects.create(plan=plan, date=date(2026, 11, 16), slot_index=1)
        program = StandardStrengthProgram.objects.create(owner=coach, name="Used circuit")
        segment = TrainingSegment.objects.create(
            slot=slot, order=1, type="MOB", text=program.name,
            standard_strength_program=program,
        )
        program.refresh_from_db()
        self.assertTrue(program.has_been_used)
        segment.delete()
        self.client.force_login(coach)

        listing = self.client.get(reverse("standard_strength_list"))
        self.assertContains(listing, "Archive")
        self.assertNotContains(listing, reverse("standard_strength_delete", args=[program.id]))
        blocked = self.client.post(reverse("standard_strength_delete", args=[program.id]))
        self.assertEqual(blocked.status_code, 409)
        self.assertContains(blocked, "cannot be deleted", status_code=409)
        self.assertTrue(StandardStrengthProgram.objects.filter(pk=program.pk).exists())

        archived = self.client.post(reverse("standard_strength_archive", args=[program.id]))
        self.assertRedirects(archived, reverse("standard_strength_list"))
        program.refresh_from_db()
        self.assertIsNotNone(program.archived_at)
        listing = self.client.get(reverse("standard_strength_list"))
        self.assertContains(listing, "Archived strength programs (1)")
        self.assertContains(listing, "Restore")

        restored = self.client.post(
            reverse("standard_strength_archive", args=[program.id]), {"action":"restore"},
        )
        self.assertRedirects(restored, reverse("standard_strength_list"))
        program.refresh_from_db()
        self.assertIsNone(program.archived_at)

    def test_athlete_can_open_program_from_trainer_plan_selected_in_base_planning(self):
        User = get_user_model()
        coach = User.objects.create_user(username="basecoach", password="secret", is_staff=True)
        athlete_user = User.objects.create_user(username="baseathlete", password="secret")
        athlete = Athlete.objects.create(
            owner=coach,
            name="baseathlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=coach,
            name="Base linked trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Full year",
            effective_from=date(2026, 8, 1),
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=0,
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        program = StandardStrengthProgram.objects.create(owner=coach, name="Base circuit")
        older_block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete, label="Previous plan", sort_order=0,
            effective_from=date(2026, 1, 1),
            start_month=1, start_day=1, end_month=12, end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=older_block, weekday=0, slot_index=1, mode=AthleteBasePlanningSlot.MODE_REST,
        )
        trainer_slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=date(2026, 8, 10),
            slot_index=1,
        )
        TrainingSegment.objects.create(
            slot=trainer_slot,
            order=1,
            type="MOB",
            text=program.name,
            standard_strength_program=program,
        )

        self.client.force_login(athlete_user)
        response = self.client.get(f"/planning/standard-strength/{program.id}/")

        self.assertEqual(response.status_code, 200)

    def test_athlete_can_open_program_used_after_more_than_200_other_segments(self):
        User = get_user_model()
        coach = User.objects.create_user(username="strengthcoach", password="secret", is_staff=True)
        athlete_user = User.objects.create_user(username="strengthathlete", password="secret")
        athlete = Athlete.objects.create(
            owner=coach,
            name="strengthathlete",
            birth_year=2000,
            gender="X",
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Strength access plan")
        program = StandardStrengthProgram.objects.create(owner=coach, name="Standard circuit")

        slots = [
            TrainingSlot(
                plan=plan,
                date=date(2026, 1, 1) + timedelta(days=index),
                slot_index=1,
            )
            for index in range(201)
        ]
        TrainingSlot.objects.bulk_create(slots)
        TrainingSegment.objects.bulk_create([
            TrainingSegment(
                slot=slot,
                order=1,
                type="MOB",
                text=program.name,
                standard_strength_program=program,
            )
            for slot in slots
        ])

        athlete_slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=date(2026, 12, 31),
            slot_index=1,
        )
        TrainingSegment.objects.create(
            slot=athlete_slot,
            order=1,
            type="MOB",
            text=program.name,
            standard_strength_program=program,
        )

        self.client.force_login(athlete_user)
        response = self.client.get(f"/planning/standard-strength/{program.id}/")

        self.assertEqual(response.status_code, 200)

    def test_unrelated_athlete_cannot_open_program(self):
        User = get_user_model()
        coach = User.objects.create_user(username="othercoach", password="secret", is_staff=True)
        athlete_user = User.objects.create_user(username="unrelatedathlete", password="secret")
        Athlete.objects.create(
            owner=coach,
            name="unrelatedathlete",
            birth_year=2000,
            gender="X",
        )
        program = StandardStrengthProgram.objects.create(owner=coach, name="Private circuit")

        self.client.force_login(athlete_user)
        response = self.client.get(f"/planning/standard-strength/{program.id}/")

        self.assertEqual(response.status_code, 403)


class AthleteTimeInputFormatTests(TestCase):
    def test_400m_format_accepts_more_than_60_seconds(self):
        self.assertEqual(_parse_pr_time_to_seconds("72.35"), 72.35)

    def test_athlete_form_marks_each_time_field_with_its_fixed_format(self):
        user = get_user_model().objects.create_user(
            username="timeformatcoach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=user,
            name="Time Format Athlete",
            birth_year=2000,
            gender="X",
        )
        self.client.force_login(user)

        response = self.client.get(f"/coach/athletes/{athlete.id}/edit/?tab=zones")

        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('id="see_session_km"', html)
        self.assertRegex(html, r'id="see_session_km"[^>]*checked')
        self.assertIn('class="zone-time-grid"', html)
        self.assertEqual(html.count("zone-card zone-card-z"), 6)
        self.assertEqual(html.count("Heart rate ranges: use"), 1)
        self.assertNotIn("Zones must increase in speed from Z1 to Z5.", html)
        self.assertIn('class="pr-time-grid"', html)
        self.assertIn('class="pr-time-groups"', html)
        self.assertEqual(html.count('<section class="pr-time-group '), 4)
        for group_name in ("Sprint", "Middle Distance", "Long Distance", "Road"):
            self.assertIn(f">{group_name}</h6>", html)
        sprint_group = html.split('<section class="pr-time-group pr-time-group-sprint"', 1)[1].split('</section>', 1)[0]
        middle_group = html.split('<section class="pr-time-group pr-time-group-middle"', 1)[1].split('</section>', 1)[0]
        self.assertIn('name="t4"', sprint_group)
        self.assertNotIn('name="pr_600"', sprint_group)
        self.assertIn('name="pr_600"', middle_group)
        for name in ("pr_800", "pr_1000", "pr_1500"):
            self.assertIn(f'name="{name}"', middle_group)
        self.assertEqual(html.count('class="col-md-2 pr-time-card"'), 10)
        self.assertEqual(html.count('data-time-label="PR"'), 10)
        self.assertEqual(html.count('data-time-label="Goal"'), 10)
        self.assertIn('id="athleteInputTabs"', html)
        self.assertIn('athlete-tabs-sticky', html)
        self.assertIn('class="time-format-details"', html)
        self.assertNotIn("Fixed format:", html)
        self.assertNotIn("Athlete ID:", html)
        for section_title in ("Basic information", "Athlete Diary", "Planner permissions", "Training defaults", "Connections"):
            self.assertIn(section_title, html)
        diary_section = html.split('>Athlete Diary</h6>', 1)[1].split('</section>', 1)[0]
        self.assertIn('name="view_weeks_ahead"', diary_section)
        self.assertIn('name="training_reports_enabled"', diary_section)
        self.assertIn('name="see_session_km"', diary_section)
        self.assertIn("Periodisation and race calendar", html)
        self.assertIn("Whereabouts calendar", html)
        self.assertIn('class="permission-subgroup"', html)
        self.assertIn(">Editing</div>", html)
        self.assertNotIn(">Training calendar</label>", html)
        self.assertIn('class="connections-details"', html)
        self.assertRegex(html, r'class="[^"]*athlete-form-actions')
        self.assertEqual(html.count('class="embedded-planner-frame"'), 2)
        self.assertIn("mila-embedded-planner-height", html)
        self.assertNotIn("min-height:780px", html)
        for name in ("t4", "target_t4"):
            self.assertIn(f'name="{name}"', html)
            self.assertRegex(html, rf'name="{name}"[^>]+data-time-format="seconds-hundredths"')
        for name in (
            "pr_600", "target_pr_600", "pr_800", "target_pr_800",
            "pr_1000", "target_pr_1000", "pr_1500", "target_pr_1500",
        ):
            self.assertRegex(html, rf'name="{name}"[^>]+data-time-format="minutes-seconds-hundredths"')
        for name in (
            "pr_3000", "target_pr_3000", "pr_5000", "target_pr_5000",
            "pr_10000", "target_pr_10000",
        ):
            self.assertRegex(html, rf'name="{name}"[^>]+data-time-format="minutes-seconds"')
        for name in ("thm", "target_thm", "tm", "target_tm"):
            self.assertRegex(html, rf'name="{name}"[^>]+data-time-format="hours-minutes-seconds"')
        for zone in range(1, 6):
            self.assertRegex(html, rf'name="z{zone}_pace"[^>]+data-time-format="minutes-seconds"')

    def test_zone_speed_warning_only_appears_after_invalid_order(self):
        user = get_user_model().objects.create_user(
            username="zone-order-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=user, name="Zone Order Athlete", birth_year=2000, gender="X"
        )
        self.client.force_login(user)

        response = self.client.post(
            f"/coach/athletes/{athlete.id}/edit/",
            {
                "active_tab": "zones",
                "name": athlete.name,
                "birth_year": "2000",
                "gender": "X",
                "zone_method": "manual",
                "z1_pace": "5:00",
                "z2_pace": "5:10",
                "z3_pace": "4:30",
                "z4_pace": "4:00",
                "z5_pace": "3:30",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Zones must increase in speed from Z1 to Z5.")

    def test_fill_missing_pbs_accepts_blank_hundredths(self):
        source = get_template("core/coach_athlete_form.html").template.source

        self.assertIn('seconds ? seconds + "." + (hundredths || "00") : ""', source)
        self.assertIn('minutes && seconds ? minutes + ":" + seconds + "." + (hundredths || "00") : ""', source)
        self.assertIn("target._setFixedTimeSeconds(calculatedSeconds)", source)

    def test_selected_athlete_name_is_shown_to_coaches_across_tabs(self):
        source = get_template("core/coach_athlete_form.html").template.source

        self.assertIn('{% elif not self_view and athlete %}', source)
        self.assertIn('id="athleteInputSelector"', source)
        self.assertIn('class="form-select athlete-input-selector"', source)
        self.assertIn("athlete-header-actions", source)
        self.assertIn("athlete-saved-notice", source)
        self.assertIn("{% for choice in athlete_choices %}", source)
        self.assertIn("choice.id == athlete.id", source)
        self.assertIn("?tab={{ active_tab }}", source)

    def test_athlete_input_navigation_is_alphabetical_and_scoped_to_active_coach(self):
        User = get_user_model()
        admin = User.objects.create_user(
            username="athlete-nav-admin", password="secret", is_staff=True, is_superuser=True
        )
        active_coach = User.objects.create_user(
            username="athlete-nav-active", password="secret", is_staff=True
        )
        unrelated_coach = User.objects.create_user(
            username="athlete-nav-unrelated", password="secret", is_staff=True
        )
        CoachAccess.objects.create(owner=active_coach, grantee=admin, can_edit=True)
        previous = Athlete.objects.create(owner=active_coach, name="Ada Runner", birth_year=2000, gender="X")
        current = Athlete.objects.create(owner=active_coach, name="Mira Runner", birth_year=2000, gender="X")
        following = Athlete.objects.create(owner=active_coach, name="Zoey Runner", birth_year=2000, gender="X")
        unrelated = Athlete.objects.create(owner=unrelated_coach, name="Aaron Outsider", birth_year=2000, gender="X")
        self.client.force_login(admin)
        session = self.client.session
        session["active_coach_owner_id"] = active_coach.id
        session.save()

        response = self.client.get(f"/coach/athletes/{current.id}/edit/?tab=base-planning")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'value="/coach/athletes/{previous.id}/edit/?tab=base-planning"', html=False)
        self.assertContains(response, f'value="/coach/athletes/{following.id}/edit/?tab=base-planning"', html=False)
        self.assertNotContains(response, f'/coach/athletes/{unrelated.id}/edit/', html=False)

    def test_athlete_info_opens_first_accessible_athlete_with_selector(self):
        coach = get_user_model().objects.create_user(
            username="athlete-selector-coach", password="secret", is_staff=True)
        second = Athlete.objects.create(owner=coach, name="Zoey Selector", birth_year=2000, gender="X")
        first = Athlete.objects.create(owner=coach, name="Ada Selector", birth_year=2000, gender="X")
        self.client.force_login(coach)

        response = self.client.get("/coach/athletes/")

        self.assertRedirects(response, f"/coach/athletes/{first.id}/edit/", fetch_redirect_response=False)
        page = self.client.get(response.url)
        self.assertContains(page, 'id="athleteInputSelector"', html=False)
        self.assertContains(page, f'value="/coach/athletes/{first.id}/edit/?tab=general"', html=False)
        self.assertContains(page, f'value="/coach/athletes/{second.id}/edit/?tab=general"', html=False)
        self.assertNotContains(page, '<table', html=False)

    def test_personal_athlete_settings_never_shows_selector(self):
        coach = get_user_model().objects.create_user(
            username="athlete-settings-owner", password="secret", is_staff=True)
        athlete_user = get_user_model().objects.create_user(
            username="Personal Runner", password="secret")
        Athlete.objects.create(owner=coach, name="Personal Runner", birth_year=2000, gender="X")
        Athlete.objects.create(owner=coach, name="Other Runner", birth_year=2000, gender="X")
        self.client.force_login(athlete_user)

        response = self.client.get("/athlete/settings/")

        self.assertEqual(response.status_code,200)
        self.assertNotContains(response,'id="athleteInputSelector"',html=False)
        self.assertContains(response,'Athlete settings')

    def test_trainer_and_athlete_can_change_see_session_km(self):
        User = get_user_model()
        coach = User.objects.create_user(username="session-km-coach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(
            owner=coach,
            name="sessionkmrunner",
            birth_year=2000,
            gender="X",
        )
        athlete_user = User.objects.create_user(username="sessionkmrunner", password="secret")
        form_data = {
            "name": athlete.name,
            "birth_year": "2000",
            "gender": "X",
            "zone_method": "manual",
            "z1_pace": "6:00",
            "z2_pace": "5:30",
            "z3_pace": "5:00",
            "z4_pace": "4:30",
            "z5_pace": "4:00",
        }

        self.client.force_login(coach)
        trainer_response = self.client.post(f"/coach/athletes/{athlete.id}/edit/", form_data)
        self.assertEqual(trainer_response.status_code, 302)
        athlete.refresh_from_db()
        self.assertFalse(athlete.see_session_km)

        self.client.force_login(athlete_user)
        athlete_response = self.client.post(
            "/athlete/settings/",
            {**form_data, "see_session_km": "on"},
        )
        self.assertEqual(athlete_response.status_code, 302)
        athlete.refresh_from_db()
        self.assertTrue(athlete.see_session_km)

    def test_trainer_and_athlete_can_set_non_negative_alternative_hr_correction(self):
        User = get_user_model()
        coach = User.objects.create_user(username="alt-hr-coach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=coach,name="althrrunner",birth_year=2000,gender="X")
        athlete_user = User.objects.create_user(username="althrrunner", password="secret")
        form_data = {
            "name": athlete.name, "birth_year": "2000", "gender": "X", "zone_method": "manual",
            "z1_pace": "6:00", "z2_pace": "5:30", "z3_pace": "5:00",
            "z4_pace": "4:30", "z5_pace": "4:00",
        }

        self.assertEqual(athlete.alternative_hr_correction,10)
        self.client.force_login(coach)
        page=self.client.get(f"/coach/athletes/{athlete.id}/edit/")
        self.assertContains(page,'Alternative HR correction (Alternative → Running)')
        self.assertContains(page,'name="alternative_hr_correction"')
        self.assertEqual(self.client.post(f"/coach/athletes/{athlete.id}/edit/",
                         {**form_data,"alternative_hr_correction":"15"}).status_code,302)
        athlete.refresh_from_db()
        self.assertEqual(athlete.alternative_hr_correction,15)

        self.client.force_login(athlete_user)
        self.assertContains(self.client.get("/athlete/settings/"),'Alternative HR correction (Alternative → Running)')
        self.assertEqual(self.client.post("/athlete/settings/",
                         {**form_data,"alternative_hr_correction":"4"}).status_code,302)
        athlete.refresh_from_db()
        self.assertEqual(athlete.alternative_hr_correction,4)

        rejected=self.client.post("/athlete/settings/",
                                  {**form_data,"alternative_hr_correction":"-1"})
        self.assertEqual(rejected.status_code,200)
        self.assertContains(rejected,"Alternative HR correction must be 0 or higher.")
        athlete.refresh_from_db()
        self.assertEqual(athlete.alternative_hr_correction,4)

    def test_athlete_can_change_start_on_ayc_setting(self):
        User = get_user_model()
        athlete = Athlete.objects.create(
            name="startaycrunner",
            birth_year=2000,
            gender="X",
        )
        athlete_user = User.objects.create_user(username="startaycrunner", password="secret")
        form_data = {
            "name": athlete.name,
            "birth_year": "2000",
            "gender": "X",
            "zone_method": "manual",
            "z1_pace": "6:00",
            "z2_pace": "5:30",
            "z3_pace": "5:00",
            "z4_pace": "4:30",
            "z5_pace": "4:00",
        }

        self.assertFalse(athlete.start_on_ayc)
        self.client.force_login(athlete_user)
        settings_page = self.client.get("/athlete/settings/")
        self.assertContains(settings_page, "Start on Diary")
        self.assertContains(settings_page, 'name="start_on_ayc"')
        self.assertNotContains(settings_page, 'name="mobile_diary_week_view"')

        response = self.client.post(
            "/athlete/settings/",
            {**form_data, "start_on_ayc": "on"},
        )

        self.assertEqual(response.status_code, 302)
        athlete.refresh_from_db()
        self.assertTrue(athlete.start_on_ayc)

    def test_coach_can_change_start_on_ayc_setting_for_athlete(self):
        coach = get_user_model().objects.create_user(
            username="startayccoach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach,
            name="Start AYC coach athlete",
            birth_year=2000,
            gender="X",
        )
        form_data = {
            "name": athlete.name,
            "birth_year": "2000",
            "gender": "X",
            "zone_method": "manual",
            "z1_pace": "6:00",
            "z2_pace": "5:30",
            "z3_pace": "5:00",
            "z4_pace": "4:30",
            "z5_pace": "4:00",
            "start_on_ayc": "on",
        }

        self.client.force_login(coach)
        response = self.client.post(f"/coach/athletes/{athlete.id}/edit/", form_data)

        self.assertEqual(response.status_code, 302)
        athlete.refresh_from_db()
        self.assertTrue(athlete.start_on_ayc)


class TrainingSegmentLabelTests(TestCase):
    def test_main_labels_replace_core_labels(self):
        self.assertEqual(TrainingSegment(type="CORE").get_type_display(), "Main")
        self.assertEqual(TrainingSegment(type="CORE2").get_type_display(), "Strength")

    def test_watch_slot_uses_actual_zone_time_for_segment_label_and_totals(self):
        from core.stats import athlete_week_stats

        coach = get_user_model().objects.create_user(username="watchsourcecoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(
            owner=coach,
            name="Watch Source Athlete",
            birth_year=2000,
            gender="X",
            zone_speed_mps={"1": 3.0, "2": 4.0},
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Watch source plan")
        day = date(2026, 10, 22)
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=day,
            slot_index=1,
            source="watch_a",
            watch_loads=[
                {"segment": "CORE", "zone": "1", "meters": 300, "seconds": 100},
                {"segment": "CORE", "zone": "2", "meters": 800, "seconds": 200},
            ],
        )
        segment = slot.segments.create(type="CORE", text="20' z2", zone="2", duration_s=1200)

        self.assertEqual(_segment_rep_time_label(athlete, segment), "4:10 min/km")
        loads = _ayc_slot_loads_for_totals(slot, athlete)
        self.assertEqual(sum(load["meters"] for load in loads), 1100)
        weekly = athlete_week_stats(plan, athlete, day)
        self.assertEqual(weekly["zones"]["1"]["distance_m"], 300)
        self.assertEqual(weekly["zones"]["1"]["duration_s"], 100)
        self.assertEqual(weekly["zones"]["2"]["distance_m"], 800)
        self.assertEqual(weekly["zones"]["2"]["duration_s"], 200)


class WatchProcessedMainRepTests(TestCase):
    def test_processed_main_reps_are_saved_separately_and_skip_recovery_laps(self):
        from core.watch_processing import save_processed_main_reps

        coach = get_user_model().objects.create_user(username="watch-rep-layer", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Rep Layer Athlete", birth_year=2000, gender="X")
        plan = TrainingPlan.objects.create(owner=coach, name="Rep layer plan")
        raw_loads = [
            {"segment": "CORE", "zone": "4", "meters": 202, "seconds": 40.5},
            {"segment": "CORE", "zone": "1", "meters": 45, "seconds": 30},
            {"segment": "CORE", "zone": "4", "meters": 198, "seconds": 41},
            {"segment": "CORE", "zone": "5", "meters": 151, "seconds": 25.5},
            {"segment": "CORE", "zone": "1", "meters": 40, "seconds": 28},
            {"segment": "CORE", "zone": "5", "meters": 149, "seconds": 24.8},
        ]
        slot = TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=date(2026, 10, 27), slot_index=1,
            source="watch_c", watch_loads=raw_loads,
        )
        slot.segments.create(type="CORE", text="2*200m z4", order=1, reps=2, distance_m=200, norm_distance_m=400, zone="4")
        slot.segments.create(type="CORE", text="2*150m z5", order=2, reps=2, distance_m=150, norm_distance_m=300, zone="5")
        km_before = _ayc_slot_session_km(slot, athlete)

        processed = save_processed_main_reps(slot)
        slot.refresh_from_db()

        self.assertEqual([rep["distance_m"] for rep in processed], [200, 200, 150, 150])
        self.assertEqual([rep["measured_distance_m"] for rep in processed], [202, 198, 151, 149])
        self.assertEqual(processed[0]["pace_seconds_per_km"], round(40.5 * 1000 / 202, 2))
        self.assertEqual([rep["rep"] for rep in processed], [1, 2, 3, 4])
        self.assertEqual(slot.watch_loads, raw_loads)
        self.assertEqual(slot.watch_main_reps, processed)
        self.assertEqual(_ayc_slot_session_km(slot, athlete), km_before)

    def test_main_rep_distance_uses_planned_distance_despite_gps_drift(self):
        from core.watch_processing import processed_main_reps

        coach = get_user_model().objects.create_user(username="watch-rep-rounded", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Rounded Rep Athlete", birth_year=2000, gender="X")
        plan = TrainingPlan.objects.create(owner=coach, name="Rounded rep plan")
        slot = TrainingSlot.objects.create(
            plan=plan, athlete=athlete, date=date(2026, 10, 27), slot_index=1,
            source="watch_c", watch_loads=[
                {"segment": "CORE", "zone": "2", "meters": 190, "seconds": 40},
                {"segment": "CORE", "zone": "1", "meters": 50, "seconds": 30},
                {"segment": "CORE", "zone": "2", "meters": 250, "seconds": 45},
                {"segment": "CORE", "zone": "5", "meters": 160, "seconds": 25},
                {"segment": "CORE", "zone": "5", "meters": 140, "seconds": 24},
            ],
        )
        slot.segments.create(type="CORE", text="2*200m z2", order=1, reps=2, distance_m=200, norm_distance_m=400, zone="2")
        slot.segments.create(type="CORE", text="2*150m z5", order=2, reps=2, distance_m=150, norm_distance_m=300, zone="5")

        processed = processed_main_reps(slot)

        self.assertEqual([rep["distance_m"] for rep in processed], [200, 200, 150, 150])
        self.assertEqual([rep["measured_distance_m"] for rep in processed], [190, 250, 160, 140])

    def test_ayc_watch_source_indicator_appears_without_session_totals(self):
        for source, label in (
            ("watch_a", "Polar A"),
            ("watch_b", "Polar B"),
            ("watch_c", "Garmin C"),
        ):
            with self.subTest(source=source):
                html = render_to_string(
                    "core/partials/ayc_slot_segments.html",
                    {
                        "cell": {
                            "slot": {"source": source, "text": "800m z1"},
                            "slot_index": 1,
                            "whereabouts": [],
                            "session_km": "",
                            "session_zones": [],
                        },
                        "show_session_km": False,
                        "show_session_zones": False,
                    },
                )
                self.assertIn(f'aria-label="View measured Main reps from {label}"', html)
                self.assertIn("watch-source-indicator", html)

        planned_html = render_to_string(
            "core/partials/ayc_slot_segments.html",
            {
                "cell": {
                    "slot": {"source": "planned", "text": "800m z1"},
                    "slot_index": 1,
                    "whereabouts": [],
                    "session_km": "",
                    "session_zones": [],
                },
                "show_session_km": False,
                "show_session_zones": False,
            },
        )
        self.assertNotIn("watch-source-indicator", planned_html)

    def test_flex_planner_shows_measured_reps_clock_for_watch_training(self):
        coach = get_user_model().objects.create_user(
            username="flex-watch-clock", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Flex Clock Athlete", birth_year=2000, gender="X"
        )
        plan = TrainingPlan.objects.create(owner=coach, name="Flex clock plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        monday = date(2026, 11, 9)
        slot = TrainingSlot.objects.create(
            plan=plan,
            athlete=athlete,
            date=monday,
            slot_index=1,
            source="watch_c",
            watch_loads=[
                {"segment": "CORE", "zone": "3", "meters": 800, "seconds": 180},
                {"segment": "CORE", "zone": "3", "meters": 800, "seconds": 178},
            ],
        )
        slot.segments.create(
            type="CORE", text="2x800m z3", order=1, reps=2,
            distance_m=800, norm_distance_m=1600, zone="3",
        )
        self.client.force_login(coach)

        response = self.client.get(
            f"/flex-planner/?start={monday.isoformat()}&weeks=1&athletes={athlete.id}"
        )

        self.assertEqual(response.status_code, 200)
        cell = response.context["week_rows"][0]["athlete_rows"][0]["am_cells"][0]
        self.assertEqual(cell["watch_source"], "watch_c")
        self.assertEqual(len(json.loads(cell["watch_main_reps_json"])), 2)
        self.assertContains(response, 'data-flex-watch-reps-btn')
        self.assertContains(response, 'data-watch-model="Garmin C"')
        self.assertContains(response, 'id="flexWatchRepsPopup"')

        slot.source = "planned"
        slot.watch_loads = []
        slot.watch_main_reps = []
        slot.save(update_fields=["source", "watch_loads", "watch_main_reps"])
        planned = self.client.get(
            f"/flex-planner/?start={monday.isoformat()}&weeks=1&athletes={athlete.id}"
        )
        self.assertNotContains(planned, 'data-watch-model="Garmin C"')

    def test_watch_main_time_label_ignores_short_recovery_laps(self):
        segment = TrainingSegment(
            type="CORE",
            text="3x2000m z2 p1",
            distance_m=2000,
            norm_distance_m=6000,
            reps=3,
        )
        label = _watch_actual_time_label(
            [
                {"meters": 2000, "seconds": 420},
                {"meters": 200, "seconds": 8},
                {"meters": 2000, "seconds": 430},
            ],
            segment,
        )
        self.assertNotIn("0:08", label)
        self.assertIn("7:10-->7:00 (3:35-->3:30 min/km)", label)

    def test_watch_short_rep_time_labels_match_each_segments_distance(self):
        loads = [
            {"meters": 190, "seconds": 38.463, "zone": "5"},
            {"meters": 40, "seconds": 45.663, "zone": "1"},
            {"meters": 250, "seconds": 44.631, "zone": "5"},
            {"meters": 30, "seconds": 44.411, "zone": "1"},
            {"meters": 200, "seconds": 41.864, "zone": "5"},
            {"meters": 30, "seconds": 44.629, "zone": "1"},
            {"meters": 190, "seconds": 41.614, "zone": "4"},
            {"meters": 30, "seconds": 45.027, "zone": "1"},
            {"meters": 200, "seconds": 40.956, "zone": "5"},
            {"meters": 30, "seconds": 119.496, "zone": "1"},
            {"meters": 190, "seconds": 41.825, "zone": "4"},
            {"meters": 40, "seconds": 49.550, "zone": "1"},
            {"meters": 200, "seconds": 43.900, "zone": "4"},
            {"meters": 30, "seconds": 44.905, "zone": "1"},
            {"meters": 200, "seconds": 41.867, "zone": "5"},
            {"meters": 30, "seconds": 89.702, "zone": "1"},
            {"meters": 200, "seconds": 39.784, "zone": "5"},
            {"meters": 40, "seconds": 45.120, "zone": "1"},
            {"meters": 190, "seconds": 43.002, "zone": "4"},
            {"meters": 50, "seconds": 142.302, "zone": "1"},
            {"meters": 230, "seconds": 382.1, "zone": "1"},
            {"meters": 150, "seconds": 25.760, "zone": "5"},
            {"meters": 220, "seconds": 172.7, "zone": "1"},
            {"meters": 160, "seconds": 26.455, "zone": "5"},
            {"meters": 230, "seconds": 382.1, "zone": "1"},
            {"meters": 150, "seconds": 25.100, "zone": "5"},
            {"meters": 220, "seconds": 174.4, "zone": "1"},
            {"meters": 140, "seconds": 25.700, "zone": "5"},
        ]
        segment_200 = TrainingSegment(
            type="CORE", text="10x200m z4>z5 p59", distance_m=200,
            norm_distance_m=2000, reps=10,
        )
        segment_150 = TrainingSegment(
            type="CORE", text="4x150m z5 p243", distance_m=150,
            norm_distance_m=600, reps=4,
        )

        label_200 = _watch_actual_time_label(loads, segment_200)
        label_150 = _watch_actual_time_label(loads, segment_150)

        self.assertIn("3:46-->2:59 min/km", label_200)
        self.assertNotIn("27:41", label_200)
        self.assertNotIn("6:22", label_200)
        self.assertIn("3:04-->2:45 min/km", label_150)
        self.assertNotIn("3:22", label_150)


class FlexPlannerAltTotalsTests(TestCase):
    def test_individual_plans_remembers_weeks_per_trainer(self):
        users = get_user_model().objects
        trainer = users.create_user(username="remember-flex-weeks", is_staff=True)
        other = users.create_user(username="other-flex-weeks", is_staff=True)
        url = reverse("flex_planner")
        self.client.force_login(trainer)
        self.assertEqual(self.client.get(url).context["weeks"], 2)

        response = self.client.post(url, {"weeks": "5", "start": "2026-12-07", "group": "all"})
        self.assertRedirects(response, url + "?start=2026-12-07&group=all&weeks=5")
        self.assertEqual(self.client.get(url + "?weeks=3").context["weeks"], 3)
        self.assertEqual(self.client.post(url, {"weeks": "99"}).status_code, 400)
        self.assertEqual(self.client.get(url).context["weeks"], 5)

        self.client.force_login(other)
        self.assertEqual(self.client.get(url).context["weeks"], 2)

    def test_manual_races_have_delete_action_and_stay_deleted_in_flex(self):
        coach = get_user_model().objects.create_user(username="manualracecoach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Manual race athlete", birth_year=2000, gender="X")
        monday = date(2026, 10, 26)
        plan = TrainingPlan.objects.create(owner=coach, name="Manual race source")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        for index in (1, 2):
            slot = TrainingSlot.objects.create(plan=plan, date=monday, slot_index=index)
            slot.segments.create(type="CORE", text="Cross 3500m Race", special="RACE")
        self.client.force_login(coach)
        url = f"/flex-planner/?start={monday.isoformat()}&weeks=1&athletes={athlete.id}"
        page = self.client.get(url)
        row = page.context["week_rows"][0]["athlete_rows"][0]
        for index, key in ((1, "am_cells"), (2, "pm_cells")):
            self.assertTrue(row[key][0]["has_race"])
            self.assertFalse(row[key][0]["calendar_race_locked"])
            self.assertContains(page, f'data-flex-delete-url="/slot-modal/2026/10/26/{index}/')
            response = self.client.post(f"/slot-modal/2026/10/26/{index}/?plan={plan.id}&athlete={athlete.id}&source=flex", {"action": "delete", "plan": str(plan.id), "athlete": str(athlete.id), "source": "flex"})
            self.assertEqual(response.status_code, 200)
        page = self.client.get(url)
        row = page.context["week_rows"][0]["athlete_rows"][0]
        self.assertIsNone(row["am_cells"][0]["slot"])
        self.assertIsNone(row["pm_cells"][0]["slot"])

    def test_race_calendar_race_keeps_delete_protection_in_flex(self):
        coach = get_user_model().objects.create_user(username="linkedracecoach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Linked race athlete", birth_year=2000, gender="X")
        race = RaceEvent.objects.create(owner=coach, name="Calendar race", date="2026-10-26")
        distance = RaceEventDistance.objects.create(race=race, distance="1500")
        RaceEntry.objects.create(athlete=athlete, race_distance=distance, coach_selected=True)
        self.client.force_login(coach)
        page = self.client.get(f"/flex-planner/?start=2026-10-26&weeks=1&athletes={athlete.id}")
        row = page.context["week_rows"][0]["athlete_rows"][0]
        self.assertTrue(row["pm_cells"][0]["calendar_race_locked"])
        self.assertNotContains(page, 'data-flex-delete-url="/slot-modal/2026/10/26/2/')

    def test_flex_week_payload_accepts_display_slots_for_both_sessions(self):
        import json

        coach = get_user_model().objects.create_user(username="flexweekcoach", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Week Athlete", birth_year=2000, gender="X")
        monday = date(2026, 10, 26)
        plan = TrainingPlan.objects.create(owner=coach, name="Week source")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        for index in (1, 2):
            slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=monday, slot_index=index)
            slot.segments.create(type="CORE", text="2*1000m z2 + 2*1000m z3")
        self.client.force_login(coach)

        response = self.client.get(f"/flex-planner/?start={monday.isoformat()}&weeks=1&athletes={athlete.id}")

        self.assertEqual(response.status_code, 200)
        row = response.context["week_rows"][0]["athlete_rows"][0]
        payload = json.loads(row["flex_week_payload"])
        for index in ("1", "2"):
            segments = payload["days"][0][index]["segments"]
            self.assertEqual([seg["text"] for seg in segments], ["2*1000m z2", "2*1000m z3"])

    def test_timed_main_set_defaults_to_one_repetition_even_with_old_duration(self):
        from types import SimpleNamespace
        from core.parser import parse_segment_text
        from core.stats import _dur_s, _norm_m_athlete
        from core.views.calendar import _ayc_slot_loads_for_totals

        text = "(4'-5'-6'-7'-8'-10') z2 p60, p75, p90, p75"
        plain = parse_segment_text(text)
        explicit = parse_segment_text("1*" + text)
        self.assertEqual((plain.duration_s, plain.reps, plain.zone), (2400, 1, 2))
        self.assertEqual((plain.duration_s, plain.reps, plain.zone),
                         (explicit.duration_s, explicit.reps, explicit.zone))
        segment = SimpleNamespace(type="CORE", text=text, zone=2, duration_s=240, reps=1,
                                  distance_m=None, norm_distance_m=None, special=None, t_type="")
        self.assertEqual(_norm_m_athlete(segment, 5), 12000)
        self.assertEqual(_dur_s(segment, 12000, 5), 2400)
        slot = SimpleNamespace(source="planned", segments=SimpleNamespace(all=lambda: [segment]))
        athlete = SimpleNamespace(zone_speed_mps={"2": 5})
        loads = _ayc_slot_loads_for_totals(slot, athlete)
        self.assertEqual(sum(load["meters"] for load in loads if load["zone"] == "2"), 12000)

    def test_watch_main_display_notation_is_normalized_before_slot_parsing(self):
        from core.parser import parse_segment_text
        from core.training_text import normalize_watch_main_text

        display_text = "2×(1150 m Z2 (4:14) + 1000 m Z2 (4:08) + 800 m Z2 (4:11))"
        planner_text = normalize_watch_main_text(display_text)

        self.assertEqual(planner_text, "2×(1150 m Z2 - 1000 m Z2 - 800 m Z2)")
        parsed = parse_segment_text(planner_text)
        self.assertTrue(parsed.ok)
        self.assertEqual(parsed.distance_m, 5900)

    def test_main_segment_splitter_accepts_plus_and_keeps_inner_compound_separators(self):
        from core.training_text import split_main_segments

        self.assertEqual(
            split_main_segments("8*(400m z2-50m z1-150m z3) + 2*1000m z3 // 5*200m z4"),
            ["8*(400m z2-50m z1-150m z3)", "2*1000m z3", "5*200m z4"],
        )
        self.assertEqual(
            split_main_segments("3x2000m z2 p107 - 2x1000m z2 p40"),
            ["3x2000m z2 p107", "2x1000m z2 p40"],
        )

    def test_compound_set_accepts_progressive_zone_inside_parentheses(self):
        from core.parser import parse_segment_text
        from core.stats import athlete_week_stats

        text = "2*(300m z2-200m z3>z4)"
        parsed = parse_segment_text(text)
        self.assertTrue(parsed.ok, parsed.message)
        self.assertEqual(parsed.distance_m, 1000)
        self.assertEqual(parsed.rep_distance_m, 500)

        trainer = get_user_model().objects.create_user(username="compoundprogresscoach", is_staff=True)
        athlete = Athlete.objects.create(
            owner=trainer,
            name="Compound Progressive Athlete",
            birth_year=2000,
            gender="X",
            zone_speed_mps={"1": 3.0, "2": 3.5, "3": 4.0, "4": 4.5, "5": 5.0},
        )
        week_start = date(2026, 11, 30)
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Flex Planner Compound progressive plan",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        self.client.force_login(trainer)
        response = self.client.post(
            f"/slot-modal/{week_start.year}/{week_start.month}/{week_start.day}/1/",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "source": "flex",
                "core_text": text,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            TrainingSegment.objects.filter(slot__plan=plan, type="CORE").exists(),
            response.content.decode(),
        )
        segment = TrainingSegment.objects.get(
            slot__plan=plan,
            slot__athlete=athlete,
            slot__date=week_start,
            slot__slot_index=1,
            type="CORE",
        )
        self.assertEqual(segment.text, text)
        self.assertEqual(segment.norm_distance_m, 1000)

        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(stats["zones"]["2"]["distance_m"], 600)
        self.assertEqual(stats["zones"]["3"]["distance_m"], 200)
        self.assertEqual(stats["zones"]["4"]["distance_m"], 200)

    def test_sprint_saves_both_blocks_and_reopens_them(self):
        from core.stats import athlete_week_stats

        coach = get_user_model().objects.create_user(username="split-sprint", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Sprint Athlete", birth_year=2000, gender="X")
        day = date(2026, 10, 26)
        plan = TrainingPlan.objects.create(owner=coach, name="Flex Planner Sprint", start_date=day, end_date=day)
        self.client.force_login(coach)
        url = f"/slot-modal/{day.year}/{day.month}/{day.day}/1/"
        context = {"plan": plan.pk, "athlete": athlete.pk, "source": "flex"}
        first = "5x40m standing start"
        second = "2x (4x80m) p2 Z6 sp5 - tall running"
        for separator in (" + ", " // "):
            self.assertEqual(self.client.post(url, {**context, "sprint_text": first + separator + second}).status_code, 200)
            slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=day, slot_index=1)
            blocks = slot.segments.filter(type="SPR").order_by("order", "id")
            self.assertEqual(list(blocks.values_list("text", "zone", "norm_distance_m")),
                             [(first, "6", 200), (second, "6", 640)])
            self.assertEqual(athlete_week_stats(plan, athlete, day)["zones"]["6"]["distance_m"], 840)
            self.assertEqual(self.client.get(url, context).context["sprint_text"], first + " // " + second)
        self.client.post(url, {**context, "sprint_text": first})
        self.assertEqual(slot.segments.filter(type="SPR").count(), 1)

    def test_flex_plus_saves_main_as_two_segments_and_both_zones_count(self):
        from core.stats import athlete_week_stats

        trainer = get_user_model().objects.create_user(username="plusmaincoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Plus Main Athlete", birth_year=2000, gender="X")
        week_start = date(2026, 10, 26)
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Flex Planner Plus Main",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        self.client.force_login(trainer)

        response = self.client.post(
            f"/slot-modal/{week_start.year}/{week_start.month}/{week_start.day}/1/",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "source": "flex",
                "core_text": "2*1000m z2 + 2*1000m z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=week_start, slot_index=1)
        segments = list(slot.segments.filter(type="CORE").order_by("order", "id"))
        self.assertEqual([segment.text for segment in segments], ["2*1000m z2", "2*1000m z3"])

        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(stats["zones"]["2"]["distance_m"], 2000)
        self.assertEqual(stats["zones"]["3"]["distance_m"], 2000)

    def test_legacy_plus_main_counts_each_part_in_stats_and_ayc(self):
        from core.stats import athlete_week_stats, base_week_stats
        from core.views.calendar import _ayc_slot_loads_for_totals

        cache.clear()
        trainer = get_user_model().objects.create_user(username="legacypluscoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Legacy Plus Athlete", birth_year=2000, gender="X")
        week_start = date(2026, 10, 26)
        plan = TrainingPlan.objects.create(owner=trainer, name="Legacy plus plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=week_start, slot_index=1)
        slot.segments.create(
            type="CORE",
            text="2*1000m z2+2*1000m z3",
            zone="2",
            reps=2,
            distance_m=1000,
            norm_distance_m=2000,
        )
        base_slot = TrainingSlot.objects.create(plan=plan, date=week_start, slot_index=1)
        base_slot.segments.create(type="CORE", text="2*1000m z2+2*1000m z3", zone="2")

        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(stats["zones"]["2"]["distance_m"], 2000)
        self.assertEqual(stats["zones"]["3"]["distance_m"], 2000)
        base_stats = base_week_stats(plan, week_start)
        self.assertEqual(base_stats["zones"]["2"]["distance_m"], 2000)
        self.assertEqual(base_stats["zones"]["3"]["distance_m"], 2000)
        display_slot = _clone_slot_for_display(slot)
        self.assertEqual(
            [segment.text for segment in display_slot.segments.all()],
            ["2*1000m z2", "2*1000m z3"],
        )
        loads = _ayc_slot_loads_for_totals(slot, athlete)
        self.assertEqual(
            {(load["zone"], load["meters"]) for load in loads},
            {("2", 2000.0), ("3", 2000.0)},
        )

    def test_flex_totals_keep_alt_z1_to_z3_separate_from_running_distance(self):
        source = get_template("core/flex_planner.html").template.source

        self.assertIn('if (segType === "ALT")', source)
        self.assertIn('flexAlternativeLoads(text, fallbackZone', source)
        self.assertIn('if (load.kind === "alt")', source)
        self.assertIn('"ALT Z" + z', source)
        self.assertIn('partials/alternative_loads.js.html', source)

    def test_flex_slot_modal_uses_capture_click_opener(self):
        source = get_template("core/flex_planner.html").template.source

        self.assertIn("function openFlexSlotModal(url)", source)
        self.assertIn("window.htmx.process(container)", source)
        self.assertIn('event.stopImmediatePropagation();', source)
        self.assertIn('".flex-cell[hx-get]"', source)
        self.assertIn("}, true);", source)

    def test_flex_save_splits_alt_blocks_and_keeps_each_zone_out_of_kilometres(self):
        from core.stats import athlete_week_stats

        trainer = get_user_model().objects.create_user(username="altblockscoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Alt Blocks Athlete", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Flex Planner Alt blocks",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        self.client.force_login(trainer)

        response = self.client.post(
            f"/slot-modal/{week_start.year}/{week_start.month}/{week_start.day}/1/",
            {
                "plan": str(plan.id),
                "athlete": str(athlete.id),
                "source": "flex",
                "alt_text": "20' z1//10'z2//10'z3",
            },
        )

        self.assertEqual(response.status_code, 200)
        slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=week_start, slot_index=1)
        segments = list(slot.segments.filter(type="ALT").order_by("order", "id"))
        self.assertEqual(
            [(seg.text, seg.zone, seg.duration_s) for seg in segments],
            [("20' z1", "1", 1200), ("10'z2", "2", 600), ("10'z3", "3", 600)],
        )

        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(stats["alt_zones"]["1"]["duration_s"], 1200)
        self.assertEqual(stats["alt_zones"]["2"]["duration_s"], 600)
        self.assertEqual(stats["alt_zones"]["3"]["duration_s"], 600)
        self.assertTrue(all(zone["distance_m"] == 0 for zone in stats["zones"].values()))

    def test_plus_alternative_saves_separate_blocks_for_am_and_pm(self):
        from core.stats import athlete_week_stats
        trainer = get_user_model().objects.create_user(username="altpluscoach", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Alt Plus Athlete", birth_year=2000, gender="X")
        day = date.today()
        week_start = day - timedelta(days=day.weekday())
        plan = TrainingPlan.objects.create(owner=trainer, name="Flex Planner Alt plus",
                                          start_date=week_start, end_date=week_start+timedelta(days=6))
        self.client.force_login(trainer)
        for index in (1, 2):
            response = self.client.post(f"/slot-modal/{day.year}/{day.month}/{day.day}/{index}/", {
                "plan": str(plan.id), "athlete": str(athlete.id), "source": "flex",
                "alt_text": "25'z1 + 3*10' z2 + 25'z1 elliptical",
            })
            self.assertEqual(response.status_code, 200)
            slot = TrainingSlot.objects.get(plan=plan, athlete=athlete, date=day, slot_index=index)
            self.assertEqual(list(slot.segments.filter(type="ALT").order_by("order").values_list("text", flat=True)),
                             ["25'z1", "3*10' z2", "25'z1 elliptical"])
        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(stats["alt_zones"]["1"]["duration_s"], 6000)
        self.assertEqual(stats["alt_zones"]["2"]["duration_s"], 3600)
        self.assertTrue(all(zone["distance_m"] == 0 for zone in stats["zones"].values()))

    def test_base_planning_alt_blocks_are_split_too(self):
        slot = _virtual_slot_from_base_training("ALT=20' z1//10'z2//10'z3")

        self.assertEqual(
            _ayc_slot_loads_for_totals(slot),
            [
                {"kind": "alt", "zone": "1", "seconds": 1200.0},
                {"kind": "alt", "zone": "2", "seconds": 600.0},
                {"kind": "alt", "zone": "3", "seconds": 600.0},
            ],
        )

    def test_existing_combined_alt_segment_is_read_as_three_blocks(self):
        from core.stats import athlete_week_stats

        trainer = get_user_model().objects.create_user(username="legacyaltcoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Legacy Alt Athlete", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(owner=trainer, name="Legacy alt plan")
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        slot = TrainingSlot.objects.create(plan=plan, athlete=athlete, date=week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            type="ALT",
            text="20' z1//10'z2//10'z3",
            zone="1",
            duration_s=1200,
        )

        self.assertEqual(
            _ayc_slot_loads_for_totals(slot, athlete),
            [
                {"kind": "alt", "zone": "1", "seconds": 1200},
                {"kind": "alt", "zone": "2", "seconds": 600},
                {"kind": "alt", "zone": "3", "seconds": 600},
            ],
        )
        stats = athlete_week_stats(plan, athlete, week_start)
        self.assertEqual(
            {zone: values["duration_s"] for zone, values in stats["alt_zones"].items()},
            {"1": 1200, "2": 600, "3": 600, "4": 0, "5": 0, "6": 0, "7": 0},
        )

    def test_progressive_zone_range_includes_intermediate_zones(self):
        from core.stats import base_week_stats

        cache.clear()
        trainer = get_user_model().objects.create_user(username="rangezonecoach", password="secret", is_staff=True)
        plan = TrainingPlan.objects.create(owner=trainer, name="Range zone plan")
        week_start = date(2026, 9, 7)
        slot = TrainingSlot.objects.create(plan=plan, date=week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            type="CORE",
            text="6km z2>z4",
            zone="2",
            norm_distance_m=6000,
        )

        self.assertEqual(
            [(load["zone"], round(load["meters"])) for load in _ayc_slot_loads_for_totals(slot)],
            [("2", 2000), ("3", 2000), ("4", 2000)],
        )
        stats = base_week_stats(plan, week_start)
        self.assertEqual(
            {zone: values["distance_m"] for zone, values in stats["zones"].items() if values["distance_m"]},
            {"2": 2000, "3": 2000, "4": 2000},
        )

    def test_progressive_t_range_includes_intermediate_t_types(self):
        from core.stats import base_week_stats

        cache.clear()
        trainer = get_user_model().objects.create_user(username="rangetcoach", password="secret", is_staff=True)
        plan = TrainingPlan.objects.create(owner=trainer, name="Range t plan")
        week_start = date(2026, 9, 7)
        slot = TrainingSlot.objects.create(plan=plan, date=week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            type="CORE",
            text="3km t5>t15",
            zone="4",
            t_type="5000",
            norm_distance_m=3000,
        )

        self.assertEqual(
            [(load["zone"], load["t_key"], round(load["meters"])) for load in _ayc_slot_loads_for_totals(slot)],
            [("4", "5000", 1000), ("4", "3000", 1000), ("5", "1500", 1000)],
        )
        stats = base_week_stats(plan, week_start)
        self.assertEqual(
            {key: values["distance_m"] for key, values in stats["t_totals"].items() if values["distance_m"]},
            {"5000": 1000, "3000": 1000, "1500": 1000},
        )

    def test_progressive_t_range_includes_new_blue_t_types(self):
        from core.stats import base_week_stats

        cache.clear()
        trainer = get_user_model().objects.create_user(username="bluecoach", password="secret", is_staff=True)
        plan = TrainingPlan.objects.create(owner=trainer, name="Blue t plan")
        week_start = date(2026, 9, 7)
        slot = TrainingSlot.objects.create(plan=plan, date=week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=slot,
            type="CORE",
            text="5km t15>t4",
            zone="5",
            t_type="1500",
            norm_distance_m=5000,
        )

        self.assertEqual(
            [(load["zone"], load["t_key"], round(load["meters"])) for load in _ayc_slot_loads_for_totals(slot)],
            [
                ("5", "1500", 1000),
                ("5", "1000", 1000),
                ("5", "800", 1000),
                ("5", "600", 1000),
                ("5", "T4", 1000),
            ],
        )
        stats = base_week_stats(plan, week_start)
        self.assertEqual(
            {key: values["distance_m"] for key, values in stats["t_totals"].items() if values["distance_m"]},
            {"1500": 1000, "1000": 1000, "800": 1000, "600": 1000, "T4": 1000},
        )


class TrainerStatsTests(TestCase):
    def test_daily_vitals_chart_uses_six_month_baselines_and_inverts_heart_rate(self):
        coach = get_user_model().objects.create_user(username="vital-charts-coach", is_staff=True)
        athlete = Athlete.objects.create(
            owner=coach, name="Vital Chart Runner", birth_year=2000, gender="X", daily_vitals_enabled=True,
        )
        teammate = Athlete.objects.create(
            owner=coach, name="Vital Chart Teammate", birth_year=2000, gender="X", daily_vitals_enabled=True,
        )
        workload_only = Athlete.objects.create(
            owner=coach, name="Workload Only Runner", birth_year=2000, gender="X",
        )
        today = timezone.localdate()
        for days_ago, data in (
            (220, {"sleep_hours": 90}),
            (90, {"sleep_hours": 6}),
            (2, {"sleep_hours": 8, "morning_hr": 40, "hrv": 70}),
            (1, {"sleep_quality": 8}),
            (0, {"sleep_hours": 10, "morning_hr": 60, "hrv": 80}),
        ):
            AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=days_ago), **data)

        self.client.force_login(coach)
        path = f"/planning/stats/athlete/{athlete.pk}/"
        workload = self.client.get(path)
        self.assertContains(workload, f'href="{path}vitals/"')
        self.assertContains(workload, f'/planning/stats/athlete/{workload_only.pk}/?months=6&amp;period=0')
        self.assertContains(workload, 'class="btn btn-dark" aria-current="page">Workload</a>')
        response = self.client.get(f"{path}vitals/", {"weeks": 2})
        self.assertContains(response, f'/planning/stats/athlete/{teammate.pk}/vitals/?weeks=2')
        self.assertContains(response, '<summary class="d-block" id="stats-athlete-menu"')
        self.assertNotContains(response, 'data-bs-toggle="dropdown"')
        self.assertNotContains(response, workload_only.name)
        self.assertContains(response, 'class="btn btn-dark" aria-current="page">Vitals</a>')
        self.assertContains(response, 'class="vital-chart" viewBox=', count=1)
        self.assertContains(response, 'class="vital-band-very-high"', count=1)
        self.assertContains(response, 'value="10"')
        self.assertEqual(response.context["period_start"], today - timedelta(days=13))
        sleep, quality, heart_rate, hrv = response.context["chart"]["series"]
        self.assertEqual(sleep["sample_count"], 3)
        self.assertEqual(sleep["mean"], 8)
        self.assertAlmostEqual(sleep["deviation"], (8 / 3) ** .5)
        self.assertEqual(sleep["path"].count("M"), 1)
        self.assertEqual(sleep["path"].count("L"), 1)
        self.assertEqual([point["value"] for point in sleep["plots"][1]["points"]], [8, 9])
        self.assertContains(response, 'data-vital-window="3" hidden', count=4)
        self.assertContains(response, 'data-vital-toggle="hrv" checked')
        self.assertEqual([len(series["points"]) for series in (sleep, quality, heart_rate, hrv)], [2, 1, 2, 2])
        self.assertContains(response, "Avg 8.0")
        self.assertContains(response, "Avg 50 · SD 10")
        self.assertGreater(sleep["points"][0]["y"], sleep["points"][1]["y"])
        self.assertLess(heart_rate["points"][0]["y"], heart_rate["points"][1]["y"])
        self.assertEqual(heart_rate["axis_anchor"], "start")
        self.assertEqual(sleep["axis_anchor"], "end")
        self.assertEqual(heart_rate["points"][0]["y"], hrv["points"][1]["y"])
        self.assertEqual(heart_rate["points"][0]["y"], response.context["chart"]["grid"][1])
        self.assertEqual([tick["label"] for tick in heart_rate["ticks"]], [30, 40, 45, 50, 55, 60, 70])
        self.assertEqual(len(quality["ticks"]), 1)
        self.assertEqual(quality["points"][0]["y"], response.context["chart"]["grid"][3])
        red, light_red, _, light_green, green = response.context["chart"]["bands"]
        self.assertAlmostEqual(red["height"] / light_red["height"], 5 / 32, places=5)
        self.assertAlmostEqual(green["height"] / light_green["height"], 5 / 32, places=5)
        grid = response.context["chart"]["grid"]
        self.assertAlmostEqual(grid[1] - grid[0], 2 * (grid[2] - grid[1]), places=3)
        self.assertEqual(hrv["sample_count"], 2)
        self.assertEqual(self.client.get(f"{path}vitals/", {"weeks": "bad"}).context["weeks"], 4)
        for days_ago in range(10, 16):
            AthleteDailyVital.objects.create(athlete=athlete, date=today - timedelta(days=days_ago), hrv=70)
        AthleteDailyVital.objects.filter(athlete=athlete, date=today).update(hrv=300)
        outlier_chart = self.client.get(f"{path}vitals/", {"weeks": 2}).context["chart"]
        self.assertEqual(outlier_chart["bands"], response.context["chart"]["bands"])
        self.assertEqual(outlier_chart["grid"], response.context["chart"]["grid"])
        outlier = outlier_chart["series"][3]["points"][-1]
        self.assertEqual(outlier["value"], 300)
        self.assertEqual(outlier["y"], outlier_chart["top"])
        AthleteDailyVital.objects.filter(athlete=athlete, date=today).update(hrv=10)
        outlier_chart = self.client.get(f"{path}vitals/", {"weeks": 2}).context["chart"]
        outlier = outlier_chart["series"][3]["points"][-1]
        self.assertEqual(outlier["value"], 10)
        self.assertEqual(outlier["y"], outlier_chart["bottom"])

        other = get_user_model().objects.create_user(username="vital-charts-other", is_staff=True)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"{path}vitals/").status_code, 404)
        self.client.force_login(coach)
        athlete.daily_vitals_enabled = False
        athlete.save(update_fields=["daily_vitals_enabled"])
        self.assertNotContains(self.client.get(path), f'href="{path}vitals/"')
        self.assertEqual(self.client.get(f"{path}vitals/").status_code, 403)

    def test_own_stats_tile_and_page_are_available_with_pending_evaluations(self):
        user = get_user_model().objects.create_user(username="Self Stats")
        coach = get_user_model().objects.create_user(username="stats-owner", is_staff=True)
        athlete = Athlete.objects.create(owner=coach, name="Self Stats", birth_year=2000, gender="X")
        other = Athlete.objects.create(owner=coach, name="Other Stats", birth_year=2000, gender="X")
        plan = TrainingPlan.objects.create(owner=coach, name="Stats training")
        plan.athletes.add(athlete)
        yesterday = date.today() - timedelta(days=1)
        for offset in (0, 6, 7):
            slot = TrainingSlot.objects.create(plan=plan, date=yesterday-timedelta(days=offset), slot_index=1)
            TrainingSegment.objects.create(slot=slot, type="CORE", text="5000 m Z1", order=1)
        self.client.force_login(user)
        home = reverse("planning_overview")
        graph = reverse("trainer_athlete_stats", args=[athlete.pk])
        self.assertContains(self.client.get(home), graph)
        self.assertContains(self.client.get(graph), "Weekly totals and ACWR")
        self.assertEqual(self.client.get(reverse("trainer_athlete_stats", args=[other.pk])).status_code, 403)

    @patch("core.views.coach._effective_week_distance_m")
    def test_week_history_loads_the_full_period_in_one_pass(self, effective_totals):
        trainer = get_user_model().objects.create_user(username="stats-one-pass", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="One pass", birth_year=2000, gender="X")
        current_week = date.today() - timedelta(days=date.today().weekday())
        first_week = current_week - timedelta(weeks=4)
        effective_totals.return_value = {
            first_week + timedelta(weeks=offset): 0.0 for offset in range(5)
        }

        history = _athlete_week_distance_history(athlete, [], current_week, week_count=5)

        self.assertEqual(len(history), 5)
        effective_totals.assert_called_once()
        self.assertEqual(effective_totals.call_args.kwargs["day_count"], 35)

    def test_stats_discovers_personal_flex_plan_outside_filtered_plan_list(self):
        athlete_owner = get_user_model().objects.create_user(username="statsflexowner", is_staff=True)
        viewing_coach = get_user_model().objects.create_user(username="statsflexviewer", is_staff=True)
        athlete = Athlete.objects.create(owner=athlete_owner, name="Flex discovery", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        base_plan = TrainingPlan.objects.create(
            owner=viewing_coach,
            name="Visible base plan",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=base_plan, athlete=athlete)
        shared = TrainingSlot.objects.create(plan=base_plan, date=week_start, slot_index=1)
        shared.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        hidden_from_plan_list = TrainingPlan.objects.create(
            owner=athlete_owner,
            name=f"Flex Planner {athlete_owner.id}",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        personal = TrainingSlot.objects.create(
            plan=hidden_from_plan_list, athlete=athlete, date=week_start, slot_index=1,
        )
        personal.segments.create(type="CORE", text="34300m z2", zone="2", norm_distance_m=34300)
        personal.segments.create(type="ALT", text="2x30 min bike z1", zone="1", duration_s=3600)

        zones = {}
        totals = _effective_week_distance_m(
            athlete,
            [base_plan],
            week_start,
            zone_totals=zones,
            flex_owner_id=viewing_coach.id,
        )

        self.assertEqual(totals[week_start], 34300)
        self.assertEqual(zones[week_start], {"2": 34300})

    def test_personal_trainer_plan_slot_overrides_base_assigned_trainer_plan(self):
        trainer = get_user_model().objects.create_user(username="statstrainerpersonal", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Trainer personal", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        base_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="MID",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        base_shared = TrainingSlot.objects.create(plan=base_plan, date=week_start, slot_index=1)
        base_shared.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        edited_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Edited trainer week",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        personal = TrainingSlot.objects.create(
            plan=edited_plan, athlete=athlete, date=week_start, slot_index=1,
        )
        personal.segments.create(type="CORE", text="34300m z2", zone="2", norm_distance_m=34300)
        personal.segments.create(type="ALT", text="2x30 min bike z1", zone="1", duration_s=3600)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Year",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=week_start.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=base_plan,
        )

        zones = {}
        totals = _effective_week_distance_m(
            athlete,
            [base_plan, edited_plan],
            week_start,
            zone_totals=zones,
        )

        self.assertEqual(totals[week_start], 34300)
        self.assertEqual(zones[week_start], {"2": 34300})

    def test_stats_base_training_replaces_shared_plan_slot_per_daypart(self):
        trainer = get_user_model().objects.create_user(username="statsbasepriority", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Base priority", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Shared high volume",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        shared = TrainingSlot.objects.create(plan=plan, date=week_start, slot_index=1)
        shared.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Year",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=week_start.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINING,
            training_text="CORE=34300m z2\nALT=2x30 min bike z1",
        )

        zones = {}
        totals = _effective_week_distance_m(
            athlete,
            [plan],
            week_start,
            zone_totals=zones,
        )

        self.assertEqual(totals[week_start], 34300)
        self.assertEqual(zones[week_start], {"2": 34300})

    def test_stats_prioritizes_day_specific_override_across_overlapping_plans(self):
        trainer = get_user_model().objects.create_user(username="statsoverlap", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Overlap athlete", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        first_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="A shared plan",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        second_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="B personal plan",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=first_plan, athlete=athlete)
        PlanMembership.objects.create(plan=second_plan, athlete=athlete)
        shared = TrainingSlot.objects.create(plan=first_plan, date=week_start, slot_index=1)
        shared.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        personal = TrainingSlot.objects.create(
            plan=second_plan, athlete=athlete, date=week_start, slot_index=1,
        )
        personal.segments.create(type="CORE", text="34300m z2", zone="2", norm_distance_m=34300)
        personal.segments.create(type="ALT", text="2x30 min bike z1", zone="1", duration_s=3600)

        zones = {}
        totals = _effective_week_distance_m(
            athlete,
            [first_plan, second_plan],
            week_start,
            zone_totals=zones,
        )

        self.assertEqual(totals[week_start], 34300)
        self.assertEqual(zones[week_start], {"2": 34300})

    def test_stats_uses_flex_plan_of_active_coach_for_shared_athlete(self):
        athlete_owner = get_user_model().objects.create_user(username="statsathleteowner", is_staff=True)
        active_coach = get_user_model().objects.create_user(username="statsactivecoach", is_staff=True)
        athlete = Athlete.objects.create(
            owner=athlete_owner, name="Shared athlete", birth_year=2000, gender="X",
        )
        week_start = date.today() - timedelta(days=date.today().weekday())
        underlying = TrainingPlan.objects.create(
            owner=athlete_owner,
            name="Underlying plan",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=underlying, athlete=athlete)
        shared_slot = TrainingSlot.objects.create(plan=underlying, date=week_start, slot_index=1)
        shared_slot.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        flex = TrainingPlan.objects.create(
            owner=active_coach,
            name=f"Flex Planner {active_coach.id}",
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        flex_slot = TrainingSlot.objects.create(
            plan=flex, athlete=athlete, date=week_start, slot_index=1,
        )
        flex_slot.segments.create(type="CORE", text="34300m z2", zone="2", norm_distance_m=34300)
        flex_slot.segments.create(type="ALT", text="2x30 min bike z1", zone="1", duration_s=3600)

        totals = _effective_week_distance_m(
            athlete,
            [underlying, flex],
            week_start,
            flex_owner_id=active_coach.id,
        )

        self.assertEqual(totals[week_start], 34300)

    def test_chart_uses_personal_override_for_base_assigned_trainer_plan(self):
        trainer = get_user_model().objects.create_user(username="statspersonalbase", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Personal Base", birth_year=2000, gender="X")
        week_start = date.today() - timedelta(days=date.today().weekday())
        trainer_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Assigned trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
            start_date=week_start,
            end_date=week_start + timedelta(days=6),
        )
        shared = TrainingSlot.objects.create(plan=trainer_plan, date=week_start, slot_index=1)
        shared.segments.create(type="CORE", text="60500m z3", zone="3", norm_distance_m=60500)
        personal = TrainingSlot.objects.create(
            plan=trainer_plan, athlete=athlete, date=week_start, slot_index=1,
        )
        personal.segments.create(type="CORE", text="34300m z2", zone="2", norm_distance_m=34300)
        personal.segments.create(type="ALT", text="2x30 min bike z1", zone="1", duration_s=3600)
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Year",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=week_start.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        self.client.force_login(trainer)

        response = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=1&debug=1")
        week = response.context["weeks"][-1]

        self.assertEqual(week["km"], 34.3)
        self.assertEqual(week["zone_km"], {"2": 34.3})
        self.assertNotIn("3", week["zone_km"])
        self.assertContains(response, "Stats source diagnostics")
        self.assertContains(response, "Personal · Assigned trainer plan")
        self.assertContains(response, "Alternative</strong>: 2x30 min bike z1")
        self.assertContains(response, "All personal slots in the last two weeks")
        self.assertContains(response, "Assigned trainer plan (#")

    def test_chart_exposes_selectable_measured_zone_series_and_excludes_walking(self):
        trainer = get_user_model().objects.create_user(username="zonestats", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Zones", birth_year=2000, gender="X")
        day = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(owner=trainer, name="Zones", start_date=day, end_date=day + timedelta(days=6))
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1, source="watch_d", watch_loads=[
            {"segment":"CORE", "zone":"1", "meters":2000, "seconds":600},
            {"segment":"CORE", "zone":"2", "meters":3000, "seconds":800},
            {"segment":"CORE", "zone":"5", "meters":500, "seconds":100},
            {"segment":"CORE", "zone":"1", "meters":200, "seconds":200},
        ])
        TrainingSegment.objects.create(slot=slot, type="CORE", text="5*8' z2", zone="2", norm_distance_m=15000)
        TrainingSegment.objects.create(slot=slot, type="ALT", text="Bike 30' Z2", zone="2", duration_s=1800)
        self.client.force_login(trainer)
        response = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=1")
        week = response.context["weeks"][-1]
        self.assertEqual(week["zone_km"], {"1":2, "2":3, "5":.5})
        self.assertEqual(week["km"], 5.5)
        self.assertEqual(week["alt_zone_minutes"], {"2":30})
        series = {item["id"]:item for item in response.context["km_series"]}
        self.assertEqual(series["total-km"]["points"][-1]["value"], "5.50")
        self.assertEqual(series["z1"]["points"][-1]["value"], "2.00")
        self.assertEqual(series["z2"]["points"][-1]["value"], "3.00")
        self.assertEqual(series["z5"]["points"][-1]["value"], "0.50")
        self.assertEqual(series["total-km"]["bars"][-1]["value"], "5.50")
        self.assertEqual(series["total-km"]["kind"], "total")
        self.assertEqual(series["z1"]["kind"], "zone")
        self.assertContains(response, 'aria-label="Chart series"')
        self.assertContains(response, "stats-km-bar")
        self.assertContains(response, 'data-km-kind="total"')
        self.assertContains(response, 'data-km-kind="zone"', count=6)
        self.assertContains(response, 'data-km-value="5.50"')
        self.assertContains(response, "stackedHeight")
        self.assertContains(response, "layoutStatsBars")
        self.assertContains(response, "updateStatsKmTooltips")
        self.assertContains(response, "Selected zones total")
        self.assertEqual([tick["value"] for tick in response.context["alt_ticks"]], ["0", "10", "20", "30"])
        alt_series = {item["id"]:item for item in response.context["alt_series"]}
        self.assertEqual(alt_series["alt-total"]["bars"][-1]["value"], "30.00")
        self.assertEqual(alt_series["alt-z2"]["bars"][-1]["value"], "30.00")
        self.assertEqual(alt_series["alt-total"]["kind"], "total")
        self.assertEqual(alt_series["alt-z2"]["kind"], "zone")
        self.assertContains(response, 'data-stats-toggle="alt-total"')
        self.assertContains(response, 'data-stats-toggle="alt-z1"')
        self.assertContains(response, 'data-alt-kind="total"')
        self.assertContains(response, 'data-alt-kind="zone"', count=7)
        self.assertContains(response, 'data-stats-series="alt-z7"')
        self.assertContains(response, 'data-axis-topic="alt"')
        self.assertContains(response, "updateStatsAxes")
        self.assertContains(response, "ALT total")
        self.assertContains(response, "Selected ALT zones total")
        self.assertContains(response, 'data-stats-toggle="total-km" checked')
        self.assertContains(response, 'data-stats-toggle="z1"')
        self.assertEqual([tick["value"] for tick in response.context["y_ticks"]], ["0", "5", "10", "15"])
        self.assertContains(response, 'data-grid-topic="km"')
        self.assertContains(response, 'data-grid-topic="alt"')
        self.assertContains(response, 'class="stats-km-grid-line"', count=8)

    def test_athlete_name_links_to_six_month_weekly_distance_chart(self):
        trainer = get_user_model().objects.create_user(username="chartcoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Chart Athlete", birth_year=2000, gender="X")
        current_week = date.today() - timedelta(days=date.today().weekday())
        first_week = current_week - timedelta(weeks=25)
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Chart plan",
            start_date=first_week,
            end_date=current_week + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        for day, meters in ((first_week, 5000), (current_week, 12000)):
            slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
            TrainingSegment.objects.create(
                slot=slot, type="CORE", text=f"{meters}m z2", zone="2",
                distance_m=meters, norm_distance_m=meters,
            )
        self.client.force_login(trainer)

        overview = self.client.get("/planning/stats/?ok=1")
        detail = self.client.get(f"/planning/stats/athlete/{athlete.id}/")

        self.assertContains(overview, f'/planning/stats/athlete/{athlete.id}/')
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Weekly totals and ACWR")
        self.assertContains(detail, "ACWR is the current week divided by the average of the four preceding weeks")
        self.assertEqual(len(detail.context["weeks"]), 26)
        self.assertEqual(detail.context["weeks"][0]["km_label"], "5")
        self.assertEqual(detail.context["weeks"][-1]["km_label"], "12")

    def test_acwr_uses_current_week_over_previous_four_week_average(self):
        trainer = get_user_model().objects.create_user(username="acwrcoach", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="ACWR Athlete", birth_year=2000, gender="X")
        current_week = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="ACWR plan",
            start_date=current_week - timedelta(weeks=4),
            end_date=current_week + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        aerobic_values = [8000, 16000, 24000, 32000, 40000]
        anaerobic_values = [2000, 4000, 6000, 8000, 10000]
        for offset, (aerobic_m, anaerobic_m) in enumerate(zip(aerobic_values, anaerobic_values), start=-4):
            slot = TrainingSlot.objects.create(
                plan=plan,
                date=current_week + timedelta(weeks=offset),
                slot_index=1,
            )
            slot.segments.create(type="CORE", text=f"{aerobic_m}m z2", zone="2", norm_distance_m=aerobic_m)
            slot.segments.create(type="CORE", text=f"{anaerobic_m}m z5", zone="5", norm_distance_m=anaerobic_m)
        self.client.force_login(trainer)

        response = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=2")
        current = response.context["weeks"][-1]

        self.assertEqual(current["aerobic_km"], 40)
        self.assertEqual(current["anaerobic_km"], 10)
        self.assertEqual(current["acwr_total"], 2)
        self.assertEqual(current["acwr_aerobic"], 2)
        self.assertEqual(current["acwr_anaerobic"], 2)
        self.assertContains(response, 'data-stats-toggle="acwr-total" checked')
        self.assertContains(response, 'data-stats-toggle="acwr-aerobic"')
        self.assertContains(response, 'data-stats-toggle="acwr-anaerobic"')
        self.assertContains(response, "current week is excluded from that average")
        self.assertEqual(
            [tick["value"] for tick in response.context["acwr_ticks"]],
            [f"{value / 10:.1f}" for value in range(2, 23, 2)],
        )
        acwr_total = next(item for item in response.context["acwr_series"] if item["id"] == "acwr-total")
        acwr_aerobic = next(item for item in response.context["acwr_series"] if item["id"] == "acwr-aerobic")
        acwr_anaerobic = next(item for item in response.context["acwr_series"] if item["id"] == "acwr-anaerobic")
        self.assertEqual(acwr_total["points"][-1]["value"], "2.00")
        self.assertEqual(acwr_aerobic["color"], "#dc3545")
        self.assertEqual(acwr_anaerobic["color"], "#198754")
        self.assertContains(response, "The ACWR axis runs from 0.2 to 2.2")
        self.assertNotContains(response, 'class="grid-line"')
        self.assertContains(response, "ACWR 0.8")
        self.assertContains(response, "ACWR 1.3")
        self.assertContains(response, "data-acwr-bands")
        self.assertContains(response, "updateStatsAcwrGuides")

    def test_athlete_chart_period_selector_updates_weeks_and_summary(self):
        trainer = get_user_model().objects.create_user(username="periodcoach", password="secret", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Period Athlete", birth_year=2000, gender="X")
        current_week = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Period plan",
            start_date=current_week - timedelta(weeks=4),
            end_date=current_week + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        for offset, meters in ((-4, 5000), (0, 15000)):
            slot = TrainingSlot.objects.create(
                plan=plan,
                date=current_week + timedelta(weeks=offset),
                slot_index=1,
            )
            TrainingSegment.objects.create(
                slot=slot, type="CORE", text=f"{meters}m z2", zone="2",
                distance_m=meters, norm_distance_m=meters,
            )
        self.client.force_login(trainer)

        response = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_months"], 1)
        self.assertEqual(len(response.context["weeks"]), 4)
        self.assertEqual(response.context["average_km"], "4")
        self.assertEqual(response.context["minimum_km"], "0")
        self.assertEqual(response.context["maximum_km"], "15")
        self.assertContains(response, "Weekly average")
        self.assertContains(response, "Highest week")
        self.assertContains(response, "Lowest week")

        custom_period = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=17")
        self.assertEqual(custom_period.context["selected_months"], 17)
        self.assertEqual(len(custom_period.context["weeks"]), 74)
        self.assertContains(custom_period, 'value="17"', html=False)

        previous_period = self.client.get(f"/planning/stats/athlete/{athlete.id}/?months=1&period=1")
        self.assertEqual(previous_period.context["period_index"], 1)
        self.assertEqual(
            previous_period.context["period_end"] + timedelta(days=1),
            response.context["period_start"],
        )
        self.assertContains(previous_period, "Previous period")
        self.assertContains(previous_period, "Next period")
        self.assertIn("period=0", previous_period.context["next_period_url"])
        self.assertEqual(response.context["next_period_url"], "")

    def test_athlete_chart_is_trainer_only_and_respects_ownership(self):
        owner = get_user_model().objects.create_user(username="chartowner", password="secret", is_staff=True)
        other_trainer = get_user_model().objects.create_user(username="chartother", password="secret", is_staff=True)
        athlete_user = get_user_model().objects.create_user(username="chartathlete", password="secret")
        athlete = Athlete.objects.create(owner=owner, name="Private Chart Athlete", birth_year=2000, gender="X")

        self.client.force_login(other_trainer)
        self.assertEqual(self.client.get(f"/planning/stats/athlete/{athlete.id}/").status_code, 404)

        self.client.force_login(athlete_user)
        self.assertEqual(self.client.get(f"/planning/stats/athlete/{athlete.id}/").status_code, 403)

    def test_stats_ignores_legacy_athlete_selection_and_shows_all_accessible_athletes(self):
        trainer = get_user_model().objects.create_user(username="selectorcoach", password="secret", is_staff=True)
        selected = Athlete.objects.create(owner=trainer, name="Selected Athlete", birth_year=2000, gender="X")
        Athlete.objects.create(owner=trainer, name="Hidden Athlete", birth_year=2001, gender="X")
        other = get_user_model().objects.create_user(username="stats-other-coach", is_staff=True)
        Athlete.objects.create(owner=other, name="Inaccessible Athlete", birth_year=2000, gender="X")
        self.client.force_login(trainer)

        response = self.client.get(
            f"/planning/stats/?selection=selection&athletes={selected.id}&ok=1"
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "statsSelectionForm")
        self.assertContains(response, "Selected Athlete")
        self.assertContains(response, "Hidden Athlete")
        self.assertNotContains(response, "Inaccessible Athlete")

    def test_stats_is_independent_of_dco_saved_selection(self):
        trainer = get_user_model().objects.create_user(username="sharedselectioncoach", password="secret", is_staff=True)
        selected = Athlete.objects.create(owner=trainer, name="Shared Selected", birth_year=2000, gender="X")
        Athlete.objects.create(owner=trainer, name="Shared Hidden", birth_year=2001, gender="X")
        CoachSettings.objects.create(
            user=trainer,
            dco_saved_selections=[{"id": "squad-a", "name": "Squad A", "athlete_ids": [selected.id]}],
            dco_standard_selection_id="squad-a",
        )
        self.client.force_login(trainer)

        selector = self.client.get("/planning/stats/")
        response = self.client.get("/planning/stats/?selection=selection&saved_selection=squad-a&ok=1")

        self.assertNotContains(selector, "Squad A")
        self.assertContains(selector, "Shared Selected")
        self.assertContains(selector, "Shared Hidden")
        self.assertContains(response, "Shared Selected")
        self.assertContains(response, "Shared Hidden")
        self.assertEqual(self.client.post("/planning/stats/", {
            "action": "save_dco_selection", "selection_name": "Unwanted selection",
        }).status_code, 302)
        self.assertEqual(CoachSettings.objects.get(user=trainer).dco_standard_selection_id, "squad-a")

    def test_dco_saved_selection_save_as_keeps_existing_selection(self):
        trainer = get_user_model().objects.create_user(
            username="dco-multiple-selections", password="secret", is_staff=True
        )
        first = Athlete.objects.create(owner=trainer, name="DCO First", birth_year=2000, gender="X")
        second = Athlete.objects.create(owner=trainer, name="DCO Second", birth_year=2001, gender="X")
        self.client.force_login(trainer)

        first_response = self.client.post(
            "/coach/daily-overview/",
            {
                "action": "save_dco_selection",
                "date": date.today().isoformat(),
                "slots": "both",
                "selection_name": "First group",
                "athletes": [str(first.id)],
            },
        )
        self.assertEqual(first_response.status_code, 302)
        first_saved = CoachSettings.objects.get(user=trainer).dco_saved_selections
        self.assertEqual(len(first_saved), 1)

        second_response = self.client.post(
            "/coach/daily-overview/",
            {
                "action": "save_dco_selection",
                "date": date.today().isoformat(),
                "slots": "both",
                "saved_selection": first_saved[0]["id"],
                "selection_name": "Second group",
                "athletes": [str(second.id)],
            },
        )
        self.assertEqual(second_response.status_code, 302)
        saved = CoachSettings.objects.get(user=trainer).dco_saved_selections
        self.assertEqual({item["name"] for item in saved}, {"First group", "Second group"})
        self.assertEqual(next(item for item in saved if item["name"] == "First group")["athlete_ids"], [first.id])
        self.assertEqual(next(item for item in saved if item["name"] == "Second group")["athlete_ids"], [second.id])

    def test_dco_saved_selections_belong_to_active_coach(self):
        logged_in = get_user_model().objects.create_user(
            username="dco-selection-grantee", password="secret", is_staff=True
        )
        active_owner = get_user_model().objects.create_user(
            username="dco-selection-owner", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(owner=active_owner, name="Owner athlete", birth_year=2000, gender="X")
        CoachAccess.objects.create(owner=active_owner, grantee=logged_in, can_edit=True)
        CoachSettings.objects.create(
            user=logged_in,
            dco_saved_selections=[{"id": "wrong-owner", "name": "Logged-in selection", "athlete_ids": []}],
        )
        CoachSettings.objects.create(
            user=active_owner,
            dco_saved_selections=[{"id": "active-owner", "name": "Active selection", "athlete_ids": [athlete.id]}],
        )
        self.client.force_login(logged_in)
        session = self.client.session
        session["active_coach_owner_id"] = active_owner.id
        session.save()

        response = self.client.get("/coach/daily-overview/?selection=selection")
        self.assertContains(response, "Active selection")
        self.assertNotContains(response, "Logged-in selection")

        self.client.post(
            "/coach/daily-overview/",
            {
                "action": "save_dco_selection",
                "date": date.today().isoformat(),
                "slots": "both",
                "selection_name": "New active selection",
                "athletes": [str(athlete.id)],
            },
        )
        self.assertTrue(
            CoachSettings.objects.get(user=active_owner).dco_saved_selections
        )
        self.assertIn(
            "New active selection",
            {item["name"] for item in CoachSettings.objects.get(user=active_owner).dco_saved_selections},
        )
        self.assertEqual(
            CoachSettings.objects.get(user=logged_in).dco_saved_selections[0]["name"],
            "Logged-in selection",
        )

    def test_stats_landing_page_shows_results_directly(self):
        trainer = get_user_model().objects.create_user(username="statslanding", password="secret", is_staff=True)
        Athlete.objects.create(owner=trainer, name="Landing Athlete", birth_year=2000, gender="X")
        self.client.force_login(trainer)

        response = self.client.get("/planning/stats/")

        self.assertNotContains(response, 'id="statsSelectionMode"', html=False)
        self.assertNotContains(response, "under development")
        self.assertContains(response, "Total km previous week")
        self.assertContains(response, "Landing Athlete")

    def test_tile_and_page_are_trainer_only(self):
        User = get_user_model()
        trainer = User.objects.create_user(username="statstrainer", password="secret", is_staff=True)
        athlete_user = User.objects.create_user(username="statsathlete", password="secret")
        Athlete.objects.create(
            owner=trainer,
            name="statsathlete",
            birth_year=2000,
            gender="X",
        )

        self.client.force_login(trainer)
        trainer_overview = self.client.get("/planning/")
        self.assertContains(trainer_overview, 'href="/planning/stats/"')
        self.assertNotContains(trainer_overview, "Stats (under development)")
        self.assertEqual(self.client.get("/planning/stats/").status_code, 200)

        self.client.force_login(athlete_user)
        athlete_overview = self.client.get("/planning/")
        self.assertNotContains(athlete_overview, 'href="/planning/stats/"')
        self.assertEqual(self.client.get("/planning/stats/").status_code, 403)

    def test_page_shows_previous_and_current_week_distance(self):
        trainer = get_user_model().objects.create_user(
            username="distancecoach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=trainer,
            name="Distance Athlete",
            birth_year=2000,
            gender="X",
        )
        this_week_start = date.today() - timedelta(days=date.today().weekday())
        previous_week_start = this_week_start - timedelta(days=7)
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Stats distance plan",
            start_date=previous_week_start,
            end_date=this_week_start + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        previous_slot = TrainingSlot.objects.create(plan=plan, date=previous_week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=previous_slot,
            type="CORE",
            text="5km z2",
            zone="2",
            distance_m=5000,
            norm_distance_m=5000,
        )
        current_slot = TrainingSlot.objects.create(plan=plan, date=this_week_start, slot_index=1)
        TrainingSegment.objects.create(
            slot=current_slot,
            type="CORE",
            text="10km z2",
            zone="2",
            distance_m=10000,
            norm_distance_m=10000,
        )

        self.client.force_login(trainer)
        response = self.client.get("/planning/stats/?ok=1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Distance Athlete")
        self.assertContains(response, "5 km")
        self.assertContains(response, "10 km")

    def test_page_includes_trainer_plan_selected_via_base_planning(self):
        trainer = get_user_model().objects.create_user(
            username="basestatscoach",
            password="secret",
            is_staff=True,
        )
        athlete = Athlete.objects.create(
            owner=trainer,
            name="Base Stats Athlete",
            birth_year=2000,
            gender="X",
        )
        trainer_plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Stats trainer plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        block = AthleteBasePlanningBlock.objects.create(
            athlete=athlete,
            planning_kind=AthleteBasePlanningBlock.KIND_BASE,
            label="Full year stats",
            start_month=1,
            start_day=1,
            end_month=12,
            end_day=31,
        )
        this_week_start = date.today() - timedelta(days=date.today().weekday())
        AthleteBasePlanningSlot.objects.create(
            block=block,
            weekday=this_week_start.weekday(),
            slot_index=1,
            mode=AthleteBasePlanningSlot.MODE_TRAINER,
            trainer_plan=trainer_plan,
        )
        slot = TrainingSlot.objects.create(
            plan=trainer_plan,
            date=this_week_start,
            slot_index=1,
        )
        TrainingSegment.objects.create(
            slot=slot,
            type="CORE",
            text="7km z2",
            zone="2",
            distance_m=7000,
            norm_distance_m=7000,
        )

        self.client.force_login(trainer)
        response = self.client.get("/planning/stats/?ok=1")

        self.assertContains(response, "Base Stats Athlete")
        self.assertContains(response, "7 km")

    def test_stats_columns_sort_name_ascending_and_distances_descending(self):
        trainer = get_user_model().objects.create_user(username="statssort", password="secret", is_staff=True)
        alpha = Athlete.objects.create(owner=trainer, name="Alpha", birth_year=2000, gender="X")
        bravo = Athlete.objects.create(owner=trainer, name="Bravo", birth_year=2000, gender="X")
        this_week = date.today() - timedelta(days=date.today().weekday())
        previous_week = this_week - timedelta(days=7)

        for athlete, previous_m, current_m in ((alpha, 8000, 2000), (bravo, 1000, 10000)):
            plan = TrainingPlan.objects.create(
                owner=trainer,
                name=f"{athlete.name} sort plan",
                start_date=previous_week,
                end_date=this_week + timedelta(days=6),
            )
            PlanMembership.objects.create(plan=plan, athlete=athlete)
            for day, meters in ((previous_week, previous_m), (this_week, current_m)):
                slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
                TrainingSegment.objects.create(
                    slot=slot, type="CORE", text=f"{meters}m z2", zone="2",
                    distance_m=meters, norm_distance_m=meters,
                )
        self.client.force_login(trainer)

        by_name = self.client.get("/planning/stats/?ok=1")
        by_previous = self.client.get("/planning/stats/?ok=1&sort=previous_km")
        by_this = self.client.get("/planning/stats/?ok=1&sort=current_km")

        self.assertEqual([row["athlete"].name for row in by_name.context["rows"]], ["Alpha", "Bravo"])
        self.assertEqual([row["athlete"].name for row in by_previous.context["rows"]], ["Alpha", "Bravo"])
        self.assertEqual([row["athlete"].name for row in by_this.context["rows"]], ["Bravo", "Alpha"])

    def test_stats_remembers_up_to_four_metric_columns_per_logged_in_trainer(self):
        owner = get_user_model().objects.create_user(username="statscolumnowner", is_staff=True)
        viewer = get_user_model().objects.create_user(username="statscolumnviewer", is_staff=True)
        Athlete.objects.create(owner=owner, name="Column athlete", birth_year=2000, gender="X")
        CoachAccess.objects.create(owner=owner, grantee=viewer, can_edit=False)
        self.client.force_login(viewer)
        session = self.client.session
        session["active_coach_owner_id"] = owner.id
        session.save()

        response = self.client.post("/planning/stats/", {
            "columns": [
                "current_alt_min", "last_4_weeks_z2_km", "acwr", "current_alt_min",
                "previous_km",
            ],
        })

        self.assertRedirects(response, "/planning/stats/")
        self.assertEqual(
            CoachSettings.objects.get(user=viewer).stats_overview_columns,
            ["current_alt_min", "last_4_weeks_z2_km", "acwr", "previous_km"],
        )
        self.assertEqual(CoachSettings.objects.get(user=viewer).stats_overview_sort, "name")
        self.assertEqual(CoachSettings.objects.get(user=owner).stats_overview_columns, [])
        page = self.client.get("/planning/stats/")
        self.assertEqual(page.context["column_slots"], [
            "current_alt_min", "last_4_weeks_z2_km", "acwr", "previous_km",
        ])

        sorted_response = self.client.post("/planning/stats/", {
            "columns": ["current_alt_min", "last_4_weeks_z2_km", "acwr", "previous_km"],
            "sort": "acwr",
        })
        self.assertRedirects(sorted_response, "/planning/stats/")
        self.assertEqual(CoachSettings.objects.get(user=viewer).stats_overview_sort, "acwr")
        reopened = self.client.get("/planning/stats/")
        self.assertEqual(reopened.context["sort_mode"], "acwr")

    def test_stats_overview_metrics_include_alt_zones_four_weeks_and_detail_acwr_definition(self):
        trainer = get_user_model().objects.create_user(username="statsmetriccoach", is_staff=True)
        athlete = Athlete.objects.create(owner=trainer, name="Metric athlete", birth_year=2000, gender="X")
        current_week = date.today() - timedelta(days=date.today().weekday())
        plan = TrainingPlan.objects.create(
            owner=trainer,
            name="Metric plan",
            start_date=current_week - timedelta(weeks=4),
            end_date=current_week + timedelta(days=6),
        )
        PlanMembership.objects.create(plan=plan, athlete=athlete)
        for weeks_ago, km in enumerate((50, 40, 30, 20, 10)):
            day = current_week - timedelta(weeks=4 - weeks_ago)
            slot = TrainingSlot.objects.create(plan=plan, date=day, slot_index=1)
            TrainingSegment.objects.create(
                slot=slot, type="CORE", text=f"{km}km z2", zone="2",
                distance_m=km * 1000, norm_distance_m=km * 1000,
            )
            TrainingSegment.objects.create(
                slot=slot, type="ALT", text=f"{weeks_ago + 1} min bike z1", zone="1",
                duration_s=(weeks_ago + 1) * 60,
            )
        CoachSettings.objects.create(
            user=trainer,
            stats_overview_columns=["current_alt_min", "last_4_weeks_km", "last_4_weeks_z2_km", "acwr"],
        )
        self.client.force_login(trainer)

        response = self.client.get("/planning/stats/")
        values = response.context["rows"][0]["values"]

        self.assertEqual(values["current_alt_min"], 5)
        self.assertEqual(values["last_4_weeks_km"], 100)
        self.assertEqual(values["last_4_weeks_z2_km"], 100)
        self.assertAlmostEqual(values["acwr"], 10 / 35)
        self.assertContains(response, "0.29")


class HomeScreenIconTests(TestCase):
    def test_login_page_publishes_mila_app_icon(self):
        response = self.client.get("/login/")

        self.assertContains(response, 'rel="apple-touch-icon"', html=False)
        self.assertContains(response, '/static/core/brand/app/mila-app-180x180.png', html=False)

    def test_authenticated_pages_publish_mila_app_icons_and_manifest(self):
        user = get_user_model().objects.create_user(username="appiconcoach", password="secret", is_staff=True)
        self.client.force_login(user)

        response = self.client.get("/")

        self.assertContains(response, 'rel="apple-touch-icon"', html=False)
        self.assertContains(response, '/static/core/brand/app/mila-app-180x180.png', html=False)
        self.assertContains(response, 'rel="manifest"', html=False)
        self.assertContains(response, '/static/core/brand/app/site.webmanifest', html=False)

    def test_manifest_contains_android_home_screen_icons(self):
        manifest_path = Path(__file__).parent / "static" / "core" / "brand" / "app" / "site.webmanifest"
        manifest = manifest_path.read_text(encoding="utf-8")

        self.assertIn('"short_name": "MiLa"', manifest)
        self.assertIn("mila-app-192x192.png", manifest)
        self.assertIn("mila-app-512x512.png", manifest)


class AthleteZoneHeartRateTests(TestCase):
    def test_zone_heart_rates_are_saved_and_shown_for_zones_one_to_three(self):
        coach = get_user_model().objects.create_user(
            username="zone-hr-coach", password="secret", is_staff=True
        )
        athlete = Athlete.objects.create(
            owner=coach, name="Zone HR Athlete", birth_year=2000, gender="X"
        )
        self.client.force_login(coach)

        response = self.client.post(
            f"/coach/athletes/{athlete.id}/edit/",
            {
                "active_tab": "zones",
                "name": athlete.name,
                "birth_year": "2000",
                "gender": "X",
                "zone_method": "manual",
                "z1_pace": "5:30",
                "z2_pace": "5:00",
                "z3_pace": "4:30",
                "z4_pace": "4:00",
                "z5_pace": "3:30",
                "z1_hr": "130",
                "z2_hr": "145",
                "z3_hr": "160",
                "z4_hr": "160-170",
                "z5_hr": "max 170",
                "lactate_lt1": "2.0 mmol/L",
                "lactate_lt2": "4.0 mmol/L",
            },
        )

        self.assertRedirects(
            response,
            f"/coach/athletes/{athlete.id}/edit/?tab=zones&saved=1",
        )
        athlete.refresh_from_db()
        self.assertEqual(
            athlete.zone_hr_bpm,
            {"0": "120", "1": "130", "2": "145", "3": "160", "4": "160-170", "5": "max 170"},
        )
        self.assertEqual(athlete.lactate_lt1, "2.0 mmol/L")
        self.assertEqual(athlete.lactate_lt2, "4.0 mmol/L")

        page = self.client.get(f"/coach/athletes/{athlete.id}/edit/?tab=zones")
        self.assertContains(page, 'name="z1_hr"', html=False)
        self.assertContains(page, 'value="130"', html=False)
        self.assertContains(page, 'value="145"', html=False)
        self.assertContains(page, 'value="160"', html=False)
        self.assertContains(page, 'value="160-170"', html=False)
        self.assertContains(page, 'value="max 170"', html=False)
        self.assertContains(page, 'name="lactate_lt1"', html=False)
        self.assertContains(page, 'placeholder="LT1"', html=False)
        self.assertContains(page, 'value="2.0 mmol/L"', html=False)
        self.assertContains(page, 'name="lactate_lt2"', html=False)
        self.assertContains(page, 'placeholder="LT2"', html=False)
        self.assertContains(page, 'value="4.0 mmol/L"', html=False)


class SecurityAccessRegressionTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(
            username="security-coach", password="secret", is_staff=True
        )
        self.alice_user = get_user_model().objects.create_user(
            username="alice", password="secret"
        )
        self.bob_user = get_user_model().objects.create_user(
            username="bob", password="secret"
        )
        self.alice = Athlete.objects.create(
            owner=self.coach, name="Alice", birth_year=2000, gender="X"
        )
        self.bob = Athlete.objects.create(
            owner=self.coach, name="Bob", birth_year=2001, gender="X"
        )

    def test_athlete_cannot_switch_to_another_athlete_in_personal_views(self):
        self.client.force_login(self.alice_user)

        settings_response = self.client.get("/athlete/settings/")
        year_response = self.client.get(
            f"/athlete/year/?year=2026&athlete={self.bob.id}"
        )

        self.assertEqual(settings_response.status_code, 200)
        self.assertContains(settings_response, "Alice")
        self.assertNotContains(settings_response, "Bob")
        self.assertEqual(year_response.status_code, 200)
        self.assertContains(year_response, "Alice")
        self.assertNotContains(year_response, "Bob")

    def test_athlete_with_personal_training_plan_still_sees_own_ayc(self):
        TrainingPlan.objects.create(
            owner=self.alice_user,
            name="Personal plan",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        coach_plan = TrainingPlan.objects.create(
            owner=self.coach,
            name="Coach schedule",
            plan_kind=TrainingPlan.PLAN_KIND_TRAINER,
        )
        PlanMembership.objects.create(plan=coach_plan, athlete=self.alice)
        self.client.force_login(self.alice_user)

        settings_response = self.client.get("/athlete/settings/")
        year_response = self.client.get(f"/athlete/year/?year=2026&athlete={self.bob.id}")

        self.assertContains(settings_response, "Alice")
        self.assertEqual(year_response.status_code, 200)
        self.assertContains(year_response, "Alice")
        self.assertNotContains(year_response, "Bob")

        # A personal plan must not give an athlete coach-level future edit rights.
        future_response = self.client.post(
            f"/slot-modal/2026/12/28/1/?plan={coach_plan.id}&athlete={self.alice.id}&source=athlete_year",
            {"main": "Easy run"},
        )
        self.assertEqual(future_response.status_code, 403)
        self.assertIn(b"Future training can only be edited by a coach.", future_response.content)


class MeetingRequestTests(TestCase):
    def setUp(self):
        self.coach = get_user_model().objects.create_user(username="meeting-coach", password="secret")
        self.athlete_user = get_user_model().objects.create_user(username="meeting-athlete", password="secret")
        self.other_user = get_user_model().objects.create_user(username="other-athlete", password="secret")
        self.athlete = Athlete.objects.create(owner=self.coach, name="Meeting Athlete", birth_year=2000, gender="X")
        self.other_athlete = Athlete.objects.create(owner=self.coach, name="Other Athlete", birth_year=2001, gender="X")

    def test_athlete_can_request_and_cancel_meeting_from_settings(self):
        self.athlete_user.username = "meetingathlete"
        self.athlete_user.save(update_fields=["username"])
        self.client.force_login(self.athlete_user)

        page = self.client.get("/athlete/settings/")
        self.assertContains(page, "Request meeting")
        response = self.client.post("/athlete/settings/", {"meeting_action": "request"})
        self.assertEqual(response.status_code, 302)
        self.athlete.refresh_from_db()
        self.assertIsNotNone(self.athlete.meeting_requested_at)
        page = self.client.get("/athlete/settings/")
        self.assertContains(page, "Meeting requested on")
        self.assertContains(page, 'value="cancel"')

        response = self.client.post("/athlete/settings/", {"meeting_action": "cancel"})
        self.assertEqual(response.status_code, 302)
        self.athlete.refresh_from_db()
        self.assertIsNone(self.athlete.meeting_requested_at)

    def test_main_coach_sees_new_request_and_age_badge_until_dismissed(self):
        self.athlete.meeting_requested_at = timezone.now() - timedelta(days=3)
        self.athlete.save(update_fields=["meeting_requested_at"])
        self.client.force_login(self.coach)

        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Meeting Athlete requested a meeting.")
        self.assertContains(response, "Meeting requested · 3d")
        self.assertContains(response, "btn-warning")

        response = self.client.post("/coach/meeting-requests/dismiss/")
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        self.assertNotContains(response, "Meeting Athlete requested a meeting.")
        self.assertContains(response, "Meeting requested · 3d")

    def test_meeting_request_button_color_thresholds(self):
        today = timezone.localdate()
        athletes = [self.athlete, self.other_athlete]
        for name in ("Age Five", "Age Six", "Age Two"):
            athletes.append(Athlete.objects.create(owner=self.coach, name=name, birth_year=2000, gender="X"))
        for athlete, age in zip(athletes, (0, 3, 5, 6, 2)):
            athlete.meeting_requested_at = timezone.make_aware(
                datetime.combine(today - timedelta(days=age), time.min)
            )
            athlete.save(update_fields=["meeting_requested_at"])

        self.client.force_login(self.coach)
        response = self.client.get("/coach/daily-overview-other/", {"view": "information_quality", "show_na": "1"})
        self.assertContains(response, "Meeting requested · 0d")
        self.assertContains(response, "Meeting requested · 2d")
        self.assertContains(response, "Meeting requested · 3d")
        self.assertContains(response, "Meeting requested · 5d")
        self.assertContains(response, "Meeting requested · 6d")
        self.assertContains(response, "btn-success")
        self.assertContains(response, "btn-warning")
        self.assertContains(response, "btn-danger")

    def test_athlete_cannot_clear_another_athletes_request(self):
        self.athlete.meeting_requested_at = timezone.now()
        self.athlete.save(update_fields=["meeting_requested_at"])
        self.other_user.username = "otherathlete"
        self.other_user.save(update_fields=["username"])
        self.client.force_login(self.other_user)

        self.client.post("/athlete/settings/", {"meeting_action": "cancel"})
        self.athlete.refresh_from_db()
        self.assertIsNotNone(self.athlete.meeting_requested_at)

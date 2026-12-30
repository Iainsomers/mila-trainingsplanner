import uuid
from datetime import date

from django.db import models
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.conf import settings


DEFAULT_ZONE_SPEED_MPS = {
    "1": 2.8,
    "2": 3.1,
    "3": 3.4,
    "4": 3.8,
    "5": 4.2,
    "6": 4.6,
}


def default_zone_speed_mps():
    # callable default for JSONField
    return dict(DEFAULT_ZONE_SPEED_MPS)


class Team(models.Model):
    name = models.CharField(max_length=80, unique=True)
    color_1 = models.CharField(max_length=7, blank=True, default="")
    color_2 = models.CharField(max_length=7, blank=True, default="")

    class Meta:
        ordering = ["name"]

    @property
    def is_loopland(self):
        return self.name.strip().casefold() in {"llg", "team llg", "loopland gelderland", "team loopland gelderland"}

    def __str__(self):
        return self.name


class CoachSettings(models.Model):
    """
    Persistente coach-voorkeuren (per ingelogde User).
    """
    zone_adjustments_enabled = models.BooleanField(default=False)
    PAUSE_MODE_ALWAYS_STATIC = "always_static"
    PAUSE_MODE_ACTIVE_UNLESS_PP = "active_unless_pp"
    PAUSE_MODE_CHOICES = [
        (PAUSE_MODE_ALWAYS_STATIC, 'Static unless "ap"'),
        (PAUSE_MODE_ACTIVE_UNLESS_PP, 'Active unless "pp"'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="coach_settings",
    )
    team = models.ForeignKey(
        Team,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="coach_settings",
    )

    # Calendar
    show_all_zones = models.BooleanField(default=True)
    highlight_current_week = models.BooleanField(default=True)
    calendar_show_only_core = models.BooleanField(default=True)

    # Weekcolors Y/N (when No: show only the word, no color)
    weekcolors_enabled = models.BooleanField(default=True)

    # Coach Console
    zone_input_unit = models.CharField(max_length=10, default="pace")
    # Keep stored values from the retired calculator.
    riegel_zones = models.JSONField(default=dict, blank=True)
    riegel_enabled = models.BooleanField(default=False)
    riegel_distance_m = models.PositiveIntegerField(null=True, blank=True)

    # Optional long-term planning modules.
    evaluations_enabled = models.BooleanField(default=True)
    under_dev_enabled = models.BooleanField(default=False)
    training_evaluation_pain_enabled = models.BooleanField(default=True)
    focus_points_enabled = models.BooleanField(default=False)
    evaluation_sharing_enabled = models.BooleanField(default=False)
    detailed_camps_enabled = models.BooleanField(default=False)
    live_sharing_training_schedules = models.BooleanField(default=False)
    year_planner_shared_whereabouts_enabled = models.BooleanField(default=False)
    meeting_requests_seen_at = models.DateTimeField(null=True, blank=True)
    see_session_km = models.BooleanField(default=True)
    pause_mode = models.CharField(
        max_length=24,
        choices=PAUSE_MODE_CHOICES,
        default=PAUSE_MODE_ALWAYS_STATIC,
    )

    # Trainingsbuilder (Core + Alternative zijn altijd zichtbaar)
    tb_show_wu = models.BooleanField(default=True)
    tb_show_mob = models.BooleanField(default=True)
    tb_show_sprint = models.BooleanField(default=True)
    tb_show_core2 = models.BooleanField(default=True)
    tb_show_cd = models.BooleanField(default=True)

    # Default WU/CD settings for newly created athletes.
    auto_wucd_enabled = models.BooleanField(default=False)
    auto_wu_m = models.PositiveIntegerField(default=0)
    auto_cd_m = models.PositiveIntegerField(default=0)

    # Daily Coach Overview: saved quick-selection of athletes.
    dco_train_athlete_ids = models.JSONField(default=list, blank=True)
    dco_saved_selections = models.JSONField(default=list, blank=True)
    dco_standard_selection_id = models.CharField(max_length=40, blank=True, default="")

    # Stats overview: up to four metric columns, remembered per logged-in coach.
    stats_overview_columns = models.JSONField(default=list, blank=True)
    team_vital_metrics = models.JSONField(null=True, blank=True)
    race_calendar_hide_past = models.BooleanField(default=False)
    individual_plans_day_cards = models.BooleanField(default=False)
    split_z0_z1 = models.BooleanField(default=False)
    individual_plans_first_names_only = models.BooleanField(default=False)
    loopland_style_enabled = models.BooleanField(default=False)
    loopland_papendal = models.BooleanField(default=False)
    individual_plans_weeks = models.PositiveSmallIntegerField(default=2)
    MISSING_SCHEDULE_CHOICES = [(1, "One whole day"), (3, "3 whole days"), (7, "One whole week")]
    missing_schedule_days = models.PositiveSmallIntegerField(choices=MISSING_SCHEDULE_CHOICES, default=1)
    stats_overview_sort = models.CharField(max_length=40, blank=True, default="name")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"CoachSettings({self.user_id})"

    def save(self, *args, **kwargs):
        previous_team_id = None
        if self.pk:
            previous_team_id = type(self).objects.filter(pk=self.pk).values_list("team_id", flat=True).first()
        super().save(*args, **kwargs)
        if previous_team_id != self.team_id:
            Athlete.objects.filter(owner_id=self.user_id).update(team_id=self.team_id)


class MatchOverview(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="match_overviews",
    )
    name = models.CharField(max_length=160)
    schedule_text = models.TextField(blank=True, default="")
    participants_text = models.TextField(blank=True, default="")
    rows = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]

    def __str__(self) -> str:
        return self.name


class MatchAthleteRecord(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="match_athlete_records",
    )
    athlete_name = models.CharField(max_length=160)
    atletiek_nu_id = models.CharField(max_length=32, blank=True, default="")
    records = models.JSONField(default=dict, blank=True)
    raw_text = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["athlete_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "athlete_name"],
                name="unique_match_athlete_record_per_owner",
            )
        ]

    def __str__(self) -> str:
        return self.athlete_name


class EvaluationQuestionnaire(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="evaluation_questionnaires",
    )
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)
    available_to_all = models.BooleanField(default=True)
    available_to_athletes = models.ManyToManyField(
        "Athlete",
        related_name="available_evaluation_questionnaires",
        blank=True,
    )
    available_to_groups = models.ManyToManyField(
        "Group",
        related_name="available_evaluation_questionnaires",
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]

    def __str__(self) -> str:
        return self.title


class EvaluationQuestion(models.Model):
    TYPE_TEXT = "text"
    TYPE_MATRIX = "matrix"
    TYPE_CHOICES = [
        (TYPE_TEXT, "Text"),
        (TYPE_MATRIX, "Matrix"),
    ]

    questionnaire = models.ForeignKey(
        EvaluationQuestionnaire,
        on_delete=models.CASCADE,
        related_name="questions",
    )
    text = models.CharField(max_length=240)
    order = models.PositiveIntegerField(default=0)
    required = models.BooleanField(default=False)
    question_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default=TYPE_TEXT)
    matrix_columns = models.JSONField(default=list, blank=True)
    matrix_rows = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.text


class EvaluationResponse(models.Model):
    questionnaire = models.ForeignKey(
        EvaluationQuestionnaire,
        on_delete=models.CASCADE,
        related_name="responses",
    )
    athlete = models.ForeignKey(
        "Athlete",
        on_delete=models.CASCADE,
        related_name="evaluation_responses",
    )
    answers = models.JSONField(default=dict, blank=True)
    coach_feedback = models.JSONField(default=dict, blank=True)
    submitted_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-submitted_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["questionnaire", "athlete"],
                name="unique_evaluation_response_per_athlete",
            )
        ]

    def __str__(self) -> str:
        return f"{self.questionnaire} - {self.athlete}"


class FocusPointComment(models.Model):
    athlete = models.ForeignKey(
        "Athlete",
        on_delete=models.CASCADE,
        related_name="focus_point_comments",
    )
    coach = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="focus_point_comments",
    )
    point_key = models.CharField(max_length=64)
    comment = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["coach__id"]
        constraints = [
            models.UniqueConstraint(
                fields=["athlete", "point_key", "coach"],
                name="unique_focus_point_comment_per_coach",
            )
        ]

    def __str__(self) -> str:
        return f"{self.athlete} - {self.point_key} - {self.coach}"


class InjuryIssueComment(models.Model):
    athlete = models.ForeignKey("Athlete", on_delete=models.CASCADE, related_name="injury_issue_comments")
    coach = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="injury_issue_comments")
    comment = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["coach__id"]
        constraints = [models.UniqueConstraint(fields=["athlete", "coach"], name="unique_injury_issue_comment_per_coach")]


class AthleteFocusPoint(models.Model):
    athlete = models.ForeignKey(
        "Athlete",
        on_delete=models.CASCADE,
        related_name="focus_point_settings",
    )
    point_key = models.CharField(max_length=64)
    priority = models.PositiveSmallIntegerField(null=True, blank=True)
    custom_label = models.CharField(max_length=120, blank=True, default="")
    athlete_comment = models.TextField(blank=True, default="")
    plan_text = models.TextField(blank=True, default="")
    progress_text = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["athlete", "point_key"],
                name="unique_athlete_focus_point_setting",
            ),
            models.UniqueConstraint(
                fields=["athlete", "priority"],
                condition=Q(priority__isnull=False),
                name="unique_nonnull_focus_priority_per_athlete",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.athlete} - {self.point_key}"


class NewFeature(models.Model):
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.title


class UserWish(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_PLANNED = "planned"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_PLANNED, "Used for a plan"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="submitted_wishes",
    )
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.title


class WishLike(models.Model):
    wish = models.ForeignKey(UserWish, on_delete=models.CASCADE, related_name="likes")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wish_likes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["wish", "user"], name="unique_wish_like_per_user"),
        ]

    def __str__(self) -> str:
        return f"{self.user} likes {self.wish}"


class PlannedChange(models.Model):
    URGENCY_NONE = ""
    URGENCY_GOLD = "gold"
    URGENCY_SILVER = "silver"
    URGENCY_BRONZE = "bronze"
    URGENCY_CHOICES = [
        (URGENCY_NONE, "No medal"),
        (URGENCY_GOLD, "Gold"),
        (URGENCY_SILVER, "Silver"),
        (URGENCY_BRONZE, "Bronze"),
    ]

    title = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    urgency = models.CharField(max_length=16, choices=URGENCY_CHOICES, blank=True, default=URGENCY_NONE)
    source_wish = models.OneToOneField(
        UserWish,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resulting_plan",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.title


class PlanLike(models.Model):
    plan = models.ForeignKey(PlannedChange, on_delete=models.CASCADE, related_name="likes")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="plan_likes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "user"], name="unique_plan_like_per_user"),
        ]

    def __str__(self) -> str:
        return f"{self.user} likes {self.plan}"


class Athlete(models.Model):
    """
    Minimal Athlete model for coach-only phase.
    Later we can link Athlete <-> User for athlete login.
    """
    GENDER_CHOICES = [
        ("M", "Male"),
        ("V", "Female"),
        ("X", "Other"),
    ]

    ZONE_METHOD_CHOICES = [
        ("manual", "Manual"),
        ("pb", "PB"),
        ("hr", "HR"),
        ("lactate", "Lactate"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="owned_athletes",
    )

    team = models.ForeignKey(
        Team,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="athletes",
    )

    is_private = models.BooleanField(default=False)

    name = models.CharField(max_length=120, unique=True)
    birth_year = models.PositiveIntegerField()
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES)
    vdot = models.FloatField(null=True, blank=True)

    zone_method = models.CharField(
        max_length=20,
        choices=ZONE_METHOD_CHOICES,
        default="manual",
    )

    view_weeks_ahead = models.IntegerField(default=2)

    training_reports_enabled = models.BooleanField(default=True)
    always_stats = models.BooleanField(default=False)
    start_on_ayc = models.BooleanField(default=False)
    mobile_diary_week_view = models.BooleanField(default=False)
    see_session_km = models.BooleanField(default=True)
    see_session_zones = models.BooleanField(default=True)
    see_whole_training_in_week = models.BooleanField(default=False)
    # Coach-only opt-in for the athlete's own Desired Improvements view.
    see_desired_improvement_points = models.BooleanField(default=False)
    # Coach-controlled visibility of the Plan column in that view.
    show_plan_to_athlete = models.BooleanField(default=False)
    # Coach-only opt-in for the Garmin FIT upload preview.
    garmin_fit_upload_enabled = models.BooleanField(default=False)
    # Coach-only permission for the athlete to connect an Oura account.
    oura_connection_enabled = models.BooleanField(default=False)
    oura_auto_import_enabled = models.BooleanField(default=False)
    device_time_zone = models.CharField(max_length=64, blank=True, default="")
    oura_next_check_at = models.DateTimeField(null=True, blank=True)
    oura_last_check_at = models.DateTimeField(null=True, blank=True)
    # Legacy column retained for compatibility during deployments.
    garmin_model_f_enabled = models.BooleanField(default=False)
    garmin_model_f_auto_match = models.BooleanField(default=False)
    garmin_connection_enabled = models.BooleanField(default=False)
    last_active_at = models.DateTimeField(null=True, blank=True)
    garmin_ai_consent_at = models.DateTimeField(null=True, blank=True)
    garmin_ai_withdrawn_at = models.DateTimeField(null=True, blank=True)
    garmin_ai_consent_version = models.CharField(max_length=40, blank=True, default="")
    fit_ai_consent_at = models.DateTimeField(null=True, blank=True)
    fit_ai_withdrawn_at = models.DateTimeField(null=True, blank=True)
    fit_ai_consent_version = models.CharField(max_length=40, blank=True, default="")
    # Coach-only permission for the athlete to access Polar features.
    polar_enabled = models.BooleanField(default=False)
    coros_connection_enabled = models.BooleanField(default=False)
    mysasy_connection_enabled = models.BooleanField(default=False)
    # Blank means: follow the owning coach's pause mode.
    pause_mode = models.CharField(
        max_length=24,
        choices=CoachSettings.PAUSE_MODE_CHOICES,
        null=True,
        blank=True,
        default=None,
    )
    week_report_enabled = models.BooleanField(default=False)
    daily_vitals_enabled = models.BooleanField(default=False)
    year_planner_training_enabled = models.BooleanField(default=False)
    year_planner_whereabouts_enabled = models.BooleanField(default=False)
    diary_segment_reordering_enabled = models.BooleanField(default=False)
    extended_edit_rights = models.BooleanField(default=False)
    can_change_base_planning = models.BooleanField(default=False)
    meeting_requested_at = models.DateTimeField(null=True, blank=True)

    auto_wucd_enabled = models.BooleanField(default=False)
    auto_wu_m = models.PositiveIntegerField(default=0)
    auto_cd_m = models.PositiveIntegerField(default=0)
    cycling_ftp = models.PositiveSmallIntegerField(null=True, blank=True)
    alternative_hr_correction = models.PositiveIntegerField(default=10)

    split_z0_z1 = models.BooleanField(default=False)
    zone_speed_mps = models.JSONField(
        default=default_zone_speed_mps,
        blank=True,
    )
    zone_hr_bpm = models.JSONField(
        default=dict,
        blank=True,
    )
    temporary_zone_adjustment = models.JSONField(default=dict, blank=True)
    lactate_lt1 = models.CharField(max_length=80, blank=True, default="")
    lactate_lt2 = models.CharField(max_length=80, blank=True, default="")

    pr_800_s = models.FloatField(null=True, blank=True)
    pr_1000_s = models.FloatField(null=True, blank=True)
    pr_1500_s = models.FloatField(null=True, blank=True)
    pr_3000_s = models.FloatField(null=True, blank=True)
    pr_5000_s = models.FloatField(null=True, blank=True)
    pr_10000_s = models.FloatField(null=True, blank=True)
    pr_tm_s = models.FloatField(null=True, blank=True)
    pr_thm_s = models.FloatField(null=True, blank=True)
    pr_600_s = models.FloatField(null=True, blank=True)
    pr_400_s = models.FloatField(null=True, blank=True)
    target_pr_800_s = models.FloatField(null=True, blank=True)
    target_pr_1000_s = models.FloatField(null=True, blank=True)
    target_pr_1500_s = models.FloatField(null=True, blank=True)
    target_pr_3000_s = models.FloatField(null=True, blank=True)
    target_pr_5000_s = models.FloatField(null=True, blank=True)
    target_pr_10000_s = models.FloatField(null=True, blank=True)
    target_pr_tm_s = models.FloatField(null=True, blank=True)
    target_pr_thm_s = models.FloatField(null=True, blank=True)
    target_pr_600_s = models.FloatField(null=True, blank=True)
    target_pr_400_s = models.FloatField(null=True, blank=True)

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if self.owner_id:
            coach_settings = CoachSettings.objects.filter(user_id=self.owner_id).first()
            if coach_settings is not None:
                self.team_id = coach_settings.team_id
        super().save(*args, **kwargs)

    def get_zone_speed_mps(self) -> dict:
        data = self.zone_speed_mps if isinstance(self.zone_speed_mps, dict) else {}
        out = {}
        for z, dv in DEFAULT_ZONE_SPEED_MPS.items():
            v = data.get(z, dv)
            try:
                out[z] = float(v)
            except (TypeError, ValueError):
                out[z] = float(dv)
        from core.zones import z0_speed
        try:
            out["0"] = float(data.get("0", z0_speed(out["1"])))
        except (TypeError, ValueError, ZeroDivisionError):
            out["0"] = z0_speed(out["1"])
        return out


class GarminActivity(models.Model):
    """A manually uploaded Garmin FIT activity kept for later Watch C use."""

    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="garmin_activities",
    )
    activity_start = models.DateTimeField(null=True, blank=True, db_index=True)
    original_filename = models.CharField(max_length=255)
    file_hash = models.CharField(max_length=64, db_index=True)
    raw_file = models.BinaryField()
    parsed_data = models.JSONField(default=dict, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-activity_start", "-uploaded_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["athlete", "file_hash"],
                name="unique_garmin_activity_file_per_athlete",
            )
        ]

    def __str__(self):
        return f"{self.athlete} · {self.activity_start or self.original_filename}"


class Group(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="owned_groups",
    )

    name = models.CharField(max_length=120, unique=True)
    athletes = models.ManyToManyField(Athlete, related_name="groups", blank=True)

    auto_wucd_enabled = models.BooleanField(default=False)
    auto_wu_m = models.PositiveIntegerField(default=0)
    auto_cd_m = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return self.name


class TrainingPlan(models.Model):
    PLAN_KIND_LEGACY = "legacy"
    PLAN_KIND_TRAINER = "trainer"
    PLAN_KIND_YEAR_BASIS = "year_basis"
    PLAN_KIND_CHOICES = [
        (PLAN_KIND_LEGACY, "Legacy plan"),
        (PLAN_KIND_TRAINER, "Trainer planning"),
        (PLAN_KIND_YEAR_BASIS, "Year Planner Basis All"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="owned_training_plans",
    )

    is_private = models.BooleanField(default=False)

    name = models.CharField(max_length=120, unique=True)

    plan_kind = models.CharField(
        max_length=20,
        choices=PLAN_KIND_CHOICES,
        default=PLAN_KIND_LEGACY,
        db_index=True,
    )

    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    athletes = models.ManyToManyField(
        Athlete,
        through="PlanMembership",
        related_name="plans",
        blank=True,
    )

    groups = models.ManyToManyField(
        Group,
        related_name="plans",
        blank=True,
    )

    auto_wucd_enabled = models.BooleanField(default=False)
    auto_wu_m = models.PositiveIntegerField(default=0)
    auto_cd_m = models.PositiveIntegerField(default=0)

    week_phases_enabled = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def targeted_athlete_ids(self) -> set[int]:
        ids = set(self.athletes.values_list("id", flat=True))
        ids |= set(self.groups.values_list("athletes__id", flat=True))
        ids.discard(None)
        return ids


class PlanWeekPhase(models.Model):
    PHASE_CHOICES = [
        ("", "—"),
        ("recovery", "Recovery"),
        ("aerobe", "Aerobe"),
        ("specific", "Specific"),
        ("intense", "Intense"),
        ("taper", "Taper"),
    ]

    plan = models.ForeignKey(
        TrainingPlan,
        on_delete=models.CASCADE,
        related_name="week_phases",
    )
    week_start = models.DateField()
    phase = models.CharField(max_length=20, choices=PHASE_CHOICES, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "week_start"],
                name="unique_week_phase_per_plan_and_week_start",
            )
        ]
        ordering = ["plan__name", "week_start"]

    def __str__(self) -> str:
        p = self.phase or ""
        return f"{self.plan} · {self.week_start} · {p or '—'}"


class AthleteWeekPhaseOverride(models.Model):
    PHASE_CHOICES = PlanWeekPhase.PHASE_CHOICES

    plan = models.ForeignKey(
        TrainingPlan,
        on_delete=models.CASCADE,
        related_name="athlete_week_phase_overrides",
    )
    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="week_phase_overrides",
    )
    week_start = models.DateField()
    phase = models.CharField(max_length=20, choices=PHASE_CHOICES, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "athlete", "week_start"],
                name="unique_week_phase_override_per_plan_athlete_week",
            )
        ]
        ordering = ["plan__name", "athlete__name", "week_start"]

    def __str__(self) -> str:
        p = self.phase or ""
        return f"{self.plan} · {self.athlete} · {self.week_start} · {p or '—'}"


class YearPlannerEntry(models.Model):
    TRAINING_CHOICES = PlanWeekPhase.PHASE_CHOICES + [("racing", "Racing")]
    WHEREABOUTS_CHOICES = [
        ("", "—"),
        ("camp", "Camp"),
        ("travel", "Travel"),
        ("test", "Test"),
        ("championship", "Championship"),
        ("diamond_l", "Diamond L"),
        ("race_gold", "Race Gold"),
        ("race_silver", "Race Silver"),
        ("race_bronze", "Race Bronze"),
        ("race_other", "Race Other"),
        ("expermeetings", "Expermeetings"),
        ("medical", "Medical"),
        ("brinec", "Brinec"),
        ("other", "Other"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="year_planner_entries",
    )
    athlete = models.ForeignKey(
        Athlete,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="year_planner_entries",
    )
    basis_plan = models.ForeignKey(
        TrainingPlan,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="year_planner_basis_entries",
    )
    date = models.DateField()
    training_type = models.CharField(max_length=20, choices=TRAINING_CHOICES, blank=True, default="")
    whereabouts_type = models.CharField(max_length=20, choices=WHEREABOUTS_CHOICES, blank=True, default="")
    note = models.CharField(max_length=120, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "athlete", "date"],
                name="unique_year_planner_entry_per_owner_athlete_date",
            ),
            models.UniqueConstraint(
                fields=["owner", "basis_plan", "date"],
                condition=Q(athlete__isnull=True, basis_plan__isnull=False),
                name="unique_year_planner_base_entry_per_plan_date",
            ),
        ]
        ordering = ["owner_id", "athlete__name", "date"]

    def __str__(self) -> str:
        label = self.athlete.name if self.athlete_id else f"Basis - {self.basis_plan or 'legacy'}"
        return f"{label} · {self.date}"


class YearPlannerWhereabout(models.Model):
    WHEREABOUTS_CHOICES = YearPlannerEntry.WHEREABOUTS_CHOICES

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="year_planner_whereabouts",
    )
    athlete = models.ForeignKey(
        Athlete,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="year_planner_whereabouts",
    )
    basis_plan = models.ForeignKey(
        TrainingPlan,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="year_planner_basis_whereabouts",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    whereabouts_type = models.CharField(max_length=20, choices=WHEREABOUTS_CHOICES)
    note = models.CharField(max_length=120, blank=True, default="")
    arrival_flight_number = models.CharField(max_length=40, blank=True, default="")
    arrival_flight_time = models.TimeField(null=True, blank=True)
    departure_flight_number = models.CharField(max_length=40, blank=True, default="")
    departure_flight_time = models.TimeField(null=True, blank=True)
    transport_airport_to_camp = models.CharField(max_length=160, blank=True, default="")
    transport_camp_to_airport = models.CharField(max_length=160, blank=True, default="")
    accommodation = models.CharField(max_length=160, blank=True, default="")
    camp_comments = models.TextField(max_length=2000, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["owner_id", "athlete__name", "start_date", "end_date"]
        indexes = [
            models.Index(fields=["owner", "athlete", "start_date", "end_date"], name="core_yearpl_owner_i_fca5c0_idx"),
            models.Index(fields=["owner", "start_date", "end_date"], name="core_yearpl_owner_i_586df5_idx"),
        ]

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError("End date cannot be before start date.")

    def __str__(self) -> str:
        label = self.athlete.name if self.athlete_id else f"Basis - {self.basis_plan or 'legacy'}"
        return f"{label} · {self.whereabouts_type} · {self.start_date} - {self.end_date}"


def get_default_plan_id() -> int | None:
    try:
        plan = TrainingPlan.objects.filter(name="Default").only("id").first()
        return plan.id if plan else None
    except Exception:
        return None


class PlanMembership(models.Model):
    plan = models.ForeignKey(
        TrainingPlan,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="plan_memberships",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "athlete"],
                name="unique_membership_per_plan_and_athlete",
            )
        ]
        ordering = ["plan__name", "athlete__name"]

    def __str__(self) -> str:
        return f"{self.plan} – {self.athlete}"


class AthleteBasePlanningBlock(models.Model):
    KIND_BASE = "base"
    KIND_IDEAL = "ideal"
    KIND_CHOICES = [
        (KIND_BASE, "Base planning"),
        (KIND_IDEAL, "Ideal week"),
    ]

    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="base_planning_blocks",
    )

    planning_kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_BASE, db_index=True)
    label = models.CharField(max_length=120, blank=True, default="")
    start_month = models.PositiveSmallIntegerField()
    start_day = models.PositiveSmallIntegerField()
    end_month = models.PositiveSmallIntegerField()
    end_day = models.PositiveSmallIntegerField()
    # A block is a recurring rule. Keep old rules available so changing the
    # base planning does not rewrite already elapsed calendar days.
    effective_from = models.DateField(default=date(1900, 1, 1), db_index=True)
    sort_order = models.PositiveIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["athlete__name", "sort_order", "start_month", "start_day", "id"]

    def __str__(self) -> str:
        label = self.label or f"{self.start_day:02d}-{self.start_month:02d} t/m {self.end_day:02d}-{self.end_month:02d}"
        return f"{self.athlete} - {label}"

    @property
    def start_md(self) -> str:
        return f"{self.start_day:02d}-{self.start_month:02d}"

    @property
    def end_md(self) -> str:
        return f"{self.end_day:02d}-{self.end_month:02d}"


class AthleteBasePlanningSlot(models.Model):
    MODE_REST = "rest"
    MODE_TRAINING = "training"
    MODE_TRAINER = "trainer"
    MODE_CHOICES = [
        (MODE_REST, "Rest"),
        (MODE_TRAINING, "Training"),
        (MODE_TRAINER, "Group"),
    ]

    WEEKDAY_CHOICES = [
        (0, "Monday"),
        (1, "Tuesday"),
        (2, "Wednesday"),
        (3, "Thursday"),
        (4, "Friday"),
        (5, "Saturday"),
        (6, "Sunday"),
    ]

    block = models.ForeignKey(
        AthleteBasePlanningBlock,
        on_delete=models.CASCADE,
        related_name="slots",
    )
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    slot_index = models.PositiveSmallIntegerField(choices=[(1, "AM"), (2, "PM")])
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default=MODE_REST)
    trainer_plan = models.ForeignKey(
        TrainingPlan,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="base_planning_slots",
    )
    training_text = models.TextField(blank=True, default="")
    running_zero_zone = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["block", "weekday", "slot_index"],
                name="unique_base_planning_slot_per_block_weekday_slot",
            )
        ]
        ordering = ["block__sort_order", "weekday", "slot_index"]

    def __str__(self) -> str:
        return f"{self.block} - {self.weekday}/{self.slot_index}: {self.mode}"


class TrainingSlot(models.Model):
    SLOT_CHOICES = [(1, "Slot 1"), (2, "Slot 2")]
    SOURCE_CHOICES = [
        ("planned", "Planned"),
        ("watch_a", "Polar A"),
        ("watch_b", "Polar B"),
        ("watch_c", "Garmin C"),
        ("watch_d", "Garmin D"),
        ("watch_e", "Garmin E"),
        ("watch_f", "Garmin F"),
    ]

    date = models.DateField()
    slot_index = models.PositiveSmallIntegerField(choices=SLOT_CHOICES)

    plan = models.ForeignKey(
        TrainingPlan,
        on_delete=models.CASCADE,
        related_name="slots",
        default=get_default_plan_id,
    )

    athlete = models.ForeignKey(
        Athlete,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="personal_slots",
    )

    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default="planned")
    running_zero_zone = models.BooleanField(default=True)
    watch_loads = models.JSONField(default=list, blank=True)
    watch_main_reps = models.JSONField(default=list, blank=True)
    watch_plan_snapshot = models.JSONField(null=True, blank=True, default=None)
    watch_training_snapshot = models.JSONField(null=True, blank=True, default=None)
    segment_order = models.JSONField(default=list, blank=True)
    main_pace_adjustments = models.JSONField(default=dict, blank=True)

    athletes = models.ManyToManyField(Athlete, blank=True, related_name="training_slots")
    groups = models.ManyToManyField(Group, blank=True, related_name="training_slots")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "date", "slot_index"],
                condition=Q(athlete__isnull=True),
                name="unique_base_slot_per_plan_day_and_slot",
            ),
            models.UniqueConstraint(
                fields=["plan", "athlete", "date", "slot_index"],
                condition=Q(athlete__isnull=False),
                name="unique_override_slot_per_plan_athlete_day_and_slot",
            ),
        ]
        ordering = ["-date", "slot_index"]

    def __str__(self) -> str:
        if self.athlete_id:
            return f"{self.plan} · {self.athlete} · {self.date} – slot {self.slot_index}"
        return f"{self.plan} · {self.date} – slot {self.slot_index}"

    @property
    def display_segments(self):
        from core.segment_order import ordered_training_segments
        return ordered_training_segments(self.segments.all(), self.segment_order)

    def core_text(self) -> str:
        cores = self.segments.filter(type="CORE").order_by("order", "id")
        parts = [seg.text.strip() for seg in cores if seg.text and seg.text.strip()]
        return " // ".join(parts)

    def targeted_athlete_ids(self) -> set[int]:
        if self.athlete_id:
            return {int(self.athlete_id)}
        return self.plan.targeted_athlete_ids()


class TrainingSegment(models.Model):
    TYPE_CHOICES = [
        ("WU", "WU"),
        ("CORE", "Main"),
        ("CORE2", "Strength"),
        ("ALT", "Alternative"),
        ("MOB", "Mob/Tech"),
        ("SPR", "Sprint"),
        ("CD", "CD"),
    ]

    ZONE_CHOICES = [
        ("0", "Zone 0"),
        ("1", "Zone 1"),
        ("2", "Zone 2"),
        ("3", "Zone 3"),
        ("4", "Zone 4"),
        ("5", "Zone 5"),
        ("6", "Zone 6"),
    ]

    SPECIAL_CHOICES = [
        ("", "—"),
        ("STRENGTH", "Strength"),
        ("RACE", "Race"),
        ("IMPORTANT_RACE", "Important Race"),
        ("RACE_PENDING", "Race awaiting agreement"),
        ("RACE_TARGET_PENDING", "Target race awaiting agreement"),
    ]

    T_TYPE_CHOICES = [
        ("", "—"),
        ("600", "T6"),
        ("800", "T800"),
        ("1000", "T1"),
        ("1500", "T1500"),
        ("3000", "T3000"),
        ("5000", "T5000"),
        ("10000", "T10000"),
    ]


    slot = models.ForeignKey(
        TrainingSlot, on_delete=models.CASCADE, related_name="segments"
    )

    order = models.PositiveIntegerField(default=1)

    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    zone = models.CharField(max_length=1, choices=ZONE_CHOICES, default="1")

    special = models.CharField(
        max_length=20, choices=SPECIAL_CHOICES, blank=True, default=""
    )

    t_type = models.CharField(
        max_length=10, choices=T_TYPE_CHOICES, blank=True, default=""
    )

    reps = models.PositiveIntegerField(default=1)
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    duration_s = models.PositiveIntegerField(null=True, blank=True)

    norm_distance_m = models.PositiveIntegerField(null=True, blank=True)

    text = models.TextField(blank=True)
    photo_ids = models.JSONField(default=list, blank=True)
    watch_alternative_data = models.JSONField(default=dict, blank=True)

    @property
    def photo_items(self):
        from django.urls import reverse
        return [{"id": key, "url": reverse("training_slot_photo", args=[self.slot_id, key])}
                for key in self.photo_ids] if self.pk else []


    standard_strength_program = models.ForeignKey(
        "StandardStrengthProgram",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="segments",
    )

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.standard_strength_program_id:
            StandardStrengthProgram.objects.filter(
                pk=self.standard_strength_program_id,
                has_been_used=False,
            ).update(has_been_used=True)

    parse_ok = models.BooleanField(default=False)
    parse_message = models.CharField(max_length=300, blank=True, default="")
    parsed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self) -> str:
        extras = []
        if self.t_type:
            extras.append(f"T{self.t_type}")
        if self.special:
            extras.append(self.special)
        extra = f", {', '.join(extras)}" if extras else ""
        return f"{self.slot} – {self.get_type_display()} (Z{self.zone}{extra})"

    @property
    def total_distance_m(self) -> int:
        if not self.distance_m:
            return 0
        return int(self.reps) * int(self.distance_m)

    def clean(self):
        super().clean()
        if self.type in ("CORE", "CORE2", "ALT") and not (self.text or "").strip() and not (self.type == "CORE2" and self.photo_ids):
            raise ValidationError("This segment must have text, for example '6×1000m' or an alternative.")


class MissingScheduleAcknowledgement(models.Model):
    coach = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE)
    suppressed_until = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["coach", "athlete"], name="unique_schedule_acknowledgement")]


class PlannerPasteUndo(models.Model):
    """The latest successful paste in each planner for one coach."""

    GENERAL = "general"
    INDIVIDUAL = "individual"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    scope = models.CharField(max_length=16, choices=[(GENERAL, "General Plans"), (INDIVIDUAL, "Individual Plans")])
    plan = models.ForeignKey(TrainingPlan, on_delete=models.CASCADE)
    athlete = models.ForeignKey(Athlete, null=True, blank=True, on_delete=models.CASCADE)
    token = models.UUIDField(default=uuid.uuid4, unique=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "scope"], name="unique_planner_paste_undo_scope")]

    @property
    def target_label(self):
        keys = sorted(self.before)
        if not keys:
            return ""
        target = self.athlete.name if self.athlete_id else self.plan.name
        first, index = keys[0].split("/")
        if len(keys) == 1:
            return f"{target} · {first} {'AM' if index == '1' else 'PM'}"
        last = keys[-1].split("/")[0]
        return f"{target} · {first} – {last}"


class TrainingLog(models.Model):
    slot = models.ForeignKey(TrainingSlot, on_delete=models.CASCADE, related_name="logs")
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="logs")

    completed = models.BooleanField(default=False)
    rpe = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["slot", "athlete"],
                name="unique_log_per_slot_and_athlete",
            )
        ]
        ordering = ["-slot__date", "slot__slot_index", "athlete__name"]

    def __str__(self) -> str:
        return f"Log: {self.athlete} – {self.slot}"

    def clean(self):
        super().clean()

        if not self.slot_id or not self.athlete_id:
            returns

        targeted = self.slot.targeted_athlete_ids()
        if targeted and self.athlete_id not in targeted:
            raise ValidationError("This athlete is not part of the target group for this training slot.")


class SavedTrainingTemplate(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="saved_training_templates",
    )

    name = models.CharField(max_length=120)
    text = models.TextField()
    sort_order = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name", "id"]

    def __str__(self) -> str:
        return self.name


class StandardStrengthProgram(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="standard_strength_programs",
    )
    name = models.CharField(max_length=160)
    sort_order = models.PositiveIntegerField(default=0)
    has_been_used = models.BooleanField(default=False)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name", "id"]

    def __str__(self) -> str:
        return self.name

    @property
    def is_archived(self):
        return self.archived_at is not None


class StandardStrengthExercise(models.Model):
    program = models.ForeignKey(
        StandardStrengthProgram,
        on_delete=models.CASCADE,
        related_name="exercises",
    )
    order = models.PositiveIntegerField(default=1)
    exercise = models.TextField()
    sets = models.CharField(max_length=40, blank=True, default="")
    reps = models.CharField(max_length=80, blank=True, default="")

    class Meta:
        ordering = ["order", "id"]

    def __str__(self) -> str:
        return self.exercise


class RaceEvent(models.Model):
    RACE_TYPE_CHOICES = [
        ("championship", "Championship"),
        ("race_other", "Race Other"),
        ("diamond_l", "Diamond League"),
        ("race_gold", "Race Gold"),
        ("race_silver", "Race Zilver"),
        ("race_bronze", "Race Bronze"),
    ]
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="race_events",
    )

    name = models.CharField(max_length=160)
    date = models.DateField()
    race_type = models.CharField(max_length=20, choices=RACE_TYPE_CHOICES, default="race_other")
    end_date = models.DateField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "name", "id"]

    def __str__(self) -> str:
        return f"{self.name} · {self.date}"

    @property
    def last_date(self):
        return self.end_date or self.date


class RaceEventDistance(models.Model):
    class Category(models.TextChoices):
        EVERYONE = "", "Everyone"
        MEN = "M", "Men"
        WOMEN = "V", "Women"

    DISTANCE_CHOICES = [
        ("300", "300m"),
        ("400", "400m"),
        ("600", "600m"),
        ("800", "800m"),
        ("1000", "1000m"),
        ("1500", "1500m"),
        ("1609", "1609m"),
        ("3000", "3000m"),
        ("5000", "5000m"),
        ("10000", "10000m"),
        ("1000S", "1000m S"),
        ("1500S", "1500m S"),
        ("2000S", "2000m S"),
        ("3000S", "3000m S"),
        ("custom", "x meter"),
    ]

    race = models.ForeignKey(
        RaceEvent,
        on_delete=models.CASCADE,
        related_name="distances",
    )
    distance = models.CharField(max_length=20, choices=DISTANCE_CHOICES)
    custom_distance_m = models.PositiveIntegerField(null=True, blank=True)
    category = models.CharField(max_length=1, choices=Category.choices, default=Category.EVERYONE, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["race__date", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["race", "distance", "custom_distance_m", "category"],
                name="unique_race_distance_category",
            )
        ]

    @property
    def display_distance(self) -> str:
        if self.distance == "custom" and self.custom_distance_m:
            return f"{self.custom_distance_m}m"
        return dict(self.DISTANCE_CHOICES).get(self.distance, self.distance)

    def __str__(self) -> str:
        return f"{self.race} · {self.display_distance}"

    @property
    def display_category_distance(self):
        return f"{self.display_distance} · {self.get_category_display()}" if self.category else self.display_distance

    def allows_athlete(self, athlete):
        return not self.category or self.category == athlete.gender

class RaceAttendance(models.Model):
    """Attendance without a selected distance; displayed as a race without kilometres."""
    race = models.ForeignKey(RaceEvent, on_delete=models.CASCADE, related_name="attendances")
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="race_attendances")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["race", "athlete"], name="unique_race_attendance")]


class RaceEntry(models.Model):
    race_distance = models.ForeignKey(
        RaceEventDistance,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="race_entries",
    )

    coach_selected = models.BooleanField(default=False)
    athlete_selected = models.BooleanField(default=False)
    target_selected = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["race_distance__race__date", "race_distance__id", "athlete__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["race_distance", "athlete"],
                name="unique_race_entry_per_distance_athlete",
            )
        ]

    def __str__(self) -> str:
        flags = []
        if self.coach_selected:
            flags.append("coach")
        if self.athlete_selected:
            flags.append("athlete")
        if self.target_selected:
            flags.append("target")
        suffix = ", ".join(flags) if flags else "—"
        return f"{self.race_distance} · {self.athlete} · {suffix}"


# =============================
# NEW: Coach access (trainer sharing)
# =============================
class CoachAccess(models.Model):
    """
    Defines that 'grantee' (trainer) has access to all data owned by 'owner'.
    Example:
        owner = trainer B
        grantee = trainer A

    => Trainer A can see data of trainer B
    """

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="shared_with_others",
    )

    grantee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="access_to_other_coaches",
    )

    can_edit = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "grantee"],
                name="unique_coach_access",
            )
        ]

    def __str__(self):
        mode = "edit" if self.can_edit else "view"
        return f"{self.grantee} can {mode} {self.owner}"


class CoachEvaluationSharing(models.Model):
    """Per-evaluation-type visibility granted by one coach to another."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="evaluation_shares_given",
    )
    grantee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="evaluation_shares_received",
    )
    training = models.BooleanField(default=False)
    week = models.BooleanField(default=False)
    vitals = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "grantee"],
                name="unique_coach_evaluation_sharing",
            )
        ]

    def __str__(self):
        return f"Evaluation sharing from {self.owner} to {self.grantee}"

class AthleteWeekReport(models.Model):
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="week_reports")
    week_start = models.DateField()

    comm_athlete = models.TextField(blank=True, default="")
    comm_trainer = models.TextField(blank=True, default="")
    trainer_comment_notice = models.UUIDField(null=True, blank=True, editable=False)
    match_report = models.TextField(blank=True, default="")
    injuries = models.TextField(blank=True, default="")

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_week_reports",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["athlete", "week_start"],
                name="unique_week_report_per_athlete_week",
            )
        ]
        ordering = ["-week_start", "athlete__name"]

    def __str__(self):
        return f"{self.athlete} - week {self.week_start}"


class AthleteDailyVital(models.Model):
    date = models.DateField()
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="daily_vitals")

    sleep_hours = models.FloatField(null=True, blank=True)
    sleep_quality = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    morning_hr = models.PositiveSmallIntegerField(null=True, blank=True)
    hrv = models.PositiveSmallIntegerField(null=True, blank=True)
    oura_fields = models.JSONField(default=list, blank=True)

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="updated_daily_vitals",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["date", "athlete"],
                name="unique_daily_vitals_per_day_athlete",
            )
        ]
        ordering = ["-date", "athlete__name"]

    def __str__(self):
        return f"{self.athlete} - vitals {self.date}"


class AthleteActivityEvent(models.Model):
    """Append-only event used by the staff update log."""

    CATEGORY_TRAINING = "training"
    CATEGORY_EVALUATION = "evaluation"
    CATEGORY_VITALS = "vitals"
    CATEGORY_WEEK_REPORT = "week_report"
    CATEGORY_WATCH = "watch"
    CATEGORY_RACE = "race"
    CATEGORY_WHEREABOUTS = "whereabouts"
    CATEGORY_COMMENT = "comment"
    CATEGORY_CHOICES = [
        (CATEGORY_TRAINING, "Training"),
        (CATEGORY_EVALUATION, "Evaluation"),
        (CATEGORY_VITALS, "Vitals"),
        (CATEGORY_WEEK_REPORT, "Week report"),
        (CATEGORY_WATCH, "Watch"),
        (CATEGORY_RACE, "Race"),
        (CATEGORY_WHEREABOUTS, "Whereabouts"),
        (CATEGORY_COMMENT, "Comment"),
    ]

    athlete = models.ForeignKey(
        Athlete,
        on_delete=models.CASCADE,
        related_name="activity_events",
    )
    category = models.CharField(max_length=24, choices=CATEGORY_CHOICES)
    title = models.CharField(max_length=160)
    detail = models.TextField(blank=True, default="")
    source = models.CharField(max_length=40, blank=True, default="MiLa")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="athlete_activity_events",
    )
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(fields=["athlete", "occurred_at"], name="core_actevt_ath_occ_idx"),
        ]

    def __str__(self):
        return f"{self.athlete} · {self.title}"


class GarminConnection(models.Model):
    athlete = models.OneToOneField(Athlete, on_delete=models.CASCADE, related_name="garmin_connection")
    garmin_user_id = models.CharField(max_length=128, null=True, blank=True, unique=True)
    access_token = models.TextField()
    refresh_token = models.TextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    connected_at = models.DateTimeField(auto_now_add=True)
    data_consent_at = models.DateTimeField()


class GarminAuthorizationAttempt(models.Model):
    athlete = models.OneToOneField(Athlete, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    state = models.CharField(max_length=64, unique=True)
    verifier = models.CharField(max_length=128)
    code = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField(db_index=True)
    withdrawn_at = models.DateTimeField(null=True)
    ai_consent = models.BooleanField(default=False)


class GarminActivitySummary(models.Model):
    """Minimal activity summary received through Garmin Push; no raw tokens/GPS."""
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="garmin_activity_summaries")
    activity_id = models.CharField(max_length=128)
    activity_start = models.DateTimeField(db_index=True)
    activity_date = models.DateField(db_index=True)
    distance_m = models.FloatField(null=True, blank=True)
    duration_s = models.FloatField(null=True, blank=True)
    analysis_data = models.JSONField(default=dict, blank=True)
    device_name = models.CharField(max_length=128, blank=True, default="")
    received_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-activity_start", "-id"]
        constraints = [models.UniqueConstraint(fields=["athlete", "activity_id"], name="unique_garmin_summary_per_athlete")]


class GarminEConversation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    athlete = models.ForeignKey(Athlete,on_delete=models.CASCADE)
    activity_key = models.CharField(max_length=64)
    state = models.JSONField(default=dict)
    busy_until = models.DateTimeField(null=True,blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user","athlete","activity_key"],name="unique_garmin_e_conversation")]


class GarminFPreview(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE)
    recording_key = models.CharField(max_length=64)
    measurement_digest = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "athlete", "recording_key"],
                                               name="unique_garmin_f_preview")]


class CorosMCPConnection(models.Model):
    athlete = models.OneToOneField(Athlete, on_delete=models.CASCADE, related_name="coros_mcp_connection")
    client_id = models.TextField()
    access_token = models.TextField()
    refresh_token = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    consented_at = models.DateTimeField()
    next_sync_at = models.DateTimeField(null=True, blank=True)
    sync_claim = models.CharField(max_length=64, blank=True, default="")
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_import_at = models.DateTimeField(null=True, blank=True)
    sync_error = models.CharField(max_length=200, blank=True, default="")
    download_window_at = models.DateTimeField(null=True, blank=True)
    download_requests = models.PositiveIntegerField(default=0)


class MySasyConnection(models.Model):
    athlete = models.OneToOneField(Athlete, on_delete=models.CASCADE, related_name="mysasy_connection")
    auth_token = models.TextField()
    consented_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    consented_at = models.DateTimeField()
    measurements = models.JSONField(default=list)
    last_checked_at = models.DateTimeField()
    diagnostic_payload = models.JSONField(null=True, blank=True)
    diagnostic_checked_at = models.DateTimeField(null=True, blank=True)


class MySasyLinkAttempt(models.Model):
    # The unpredictable ID stays in the server-side session, never in the external URL.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    callback_received = models.BooleanField(default=False)
    auth_token = models.TextField(blank=True)
    measurements = models.JSONField(default=dict)


class MySasyMonthlyUsage(models.Model):
    month = models.CharField(max_length=7, primary_key=True)
    requests = models.PositiveIntegerField(default=0)


class OuraConnection(models.Model):
    """An athlete-authorized Oura OAuth connection."""

    athlete = models.OneToOneField(
        Athlete,
        on_delete=models.CASCADE,
        related_name="oura_connection",
    )
    access_token = models.TextField()
    refresh_token = models.TextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    scope = models.CharField(max_length=255, blank=True, default="")
    connected_at = models.DateTimeField(auto_now_add=True)
    health_data_consent_at = models.DateTimeField()
    consented_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="oura_consents",
    )
    adult_or_guardian_permission_confirmed = models.BooleanField(default=False)

    def __str__(self):
        return f"OuraConnection({self.athlete_id})"


class AthleteDayComment(models.Model):
    date = models.DateField()
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="day_comments")
    text = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="created_comments",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["date", "athlete"],
                name="unique_comment_per_day_athlete",
            )
        ]

    def __str__(self):
        return f"{self.athlete} - {self.date}"


class EvaluationLactateLog(models.Model):
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE)
    date = models.DateField()
    slot_index = models.PositiveSmallIntegerField()
    rows = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["athlete", "date", "slot_index"],
                                                name="unique_lactate_log_per_daypart")]


class EvaluationReaction(models.Model):
    evaluation = models.ForeignKey("AthleteDayCheck", on_delete=models.CASCADE, related_name="reactions")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    initials = models.CharField(max_length=2)
    text = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    @staticmethod
    def author_initials(user):
        first = user.first_name.split()
        last = user.last_name.split()
        username = user.get_username().strip()
        # The legacy Iain Somers account can have only a username or first name.
        if not last and username.casefold() in {"iain", "iains", "iain_somers", "iain.somers", "iain somers"}:
            return "IS"
        if not last and len(first) > 1:
            last = first[-1:]
        return ((first[0] if first else username)[:1] + (last[-1][:1] if last else "")).upper()[:2]

    @property
    def display_initials(self):
        if len(self.initials) < 2 and self.author_id:
            return self.author_initials(self.author) or self.initials
        return self.initials


class AthleteDayCheck(models.Model):
    PAIN_NONE = "no_pain"
    PAIN_SOME = "some_pain"
    PAIN_SERIOUS = "serious_pain"
    PAIN_CHOICES = [
        (PAIN_NONE, "No Pain"),
        (PAIN_SOME, "Some pain"),
        (PAIN_SERIOUS, "Serious pain"),
    ]

    STATUS_NONE = ""
    STATUS_DONE_AS_PLANNED = "done_as_planned"
    STATUS_TOO_HARD_FAST = "too_hard_fast"
    STATUS_ADJUSTED_OK = "adjusted_ok"
    STATUS_LIGHTER_SLOWER = "lighter_slower"
    STATUS_NOT_DONE = "not_done"

    STATUS_CHOICES = [
        (STATUS_NONE, "—"),
        (STATUS_DONE_AS_PLANNED, "✓ Training done as planned"),
        (STATUS_TOO_HARD_FAST, "↑ Too much / too fast"),
        (STATUS_ADJUSTED_OK, "✓ Adjusted, not harder or easier"),
        (STATUS_LIGHTER_SLOWER, "↓ Lighter / slower"),
        (STATUS_NOT_DONE, "✕ Training not done"),
    ]

    date = models.DateField()
    slot_index = models.PositiveSmallIntegerField(default=1)
    athlete = models.ForeignKey(Athlete, on_delete=models.CASCADE, related_name="day_checks")
    checked = models.BooleanField(default=False)
    rpe = models.PositiveSmallIntegerField(null=True, blank=True)
    pain = models.CharField(max_length=20, choices=PAIN_CHOICES, blank=True, default="")
    comment = models.TextField(blank=True, default="")
    watch_activity_id = models.CharField(max_length=120, blank=True, default="")
    watch_activity_summary = models.TextField(blank=True, default="")
    watch_activity_payload = models.JSONField(default=dict, blank=True)

    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        blank=True,
        default=STATUS_NONE,
    )

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="updated_checks",
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["date", "athlete", "slot_index"],
                name="unique_check_per_day_athlete_slot",
            )
        ]

    @property
    def effective_status(self):
        if self.status:
            return self.status
        if self.checked:
            return self.STATUS_DONE_AS_PLANNED
        return self.STATUS_NONE

    @property
    def has_evaluation(self):
        """Whether this slot has any saved evaluation content."""
        return bool(
            self.effective_status
            or self.rpe is not None
            or bool(self.pain)
            or (self.comment or "").strip()
        )

    def __str__(self):
        return f"{self.athlete} - {self.date} ({self.effective_status or '-'})"


class PolarConnection(models.Model):
    STATUS_CONNECTED = "connected"
    STATUS_ERROR = "error"
    STATUS_CHOICES = [
        (STATUS_CONNECTED, "Connected"),
        (STATUS_ERROR, "Error"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="polar_connection",
    )
    member_id = models.CharField(max_length=120, unique=True)
    polar_user_id = models.CharField(max_length=64, blank=True, default="")
    access_token = models.TextField(blank=True, default="")
    token_type = models.CharField(max_length=30, blank=True, default="")
    expires_in = models.PositiveIntegerField(null=True, blank=True)
    scope = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_CONNECTED)
    last_error = models.TextField(blank=True, default="")
    raw_token_response = models.JSONField(default=dict, blank=True)
    raw_user_response = models.JSONField(default=dict, blank=True)
    v4_access_token = models.TextField(blank=True, default="")
    v4_refresh_token = models.TextField(blank=True, default="")
    v4_token_type = models.CharField(max_length=30, blank=True, default="")
    v4_expires_in = models.PositiveIntegerField(null=True, blank=True)
    v4_scope = models.CharField(max_length=255, blank=True, default="")
    raw_v4_token_response = models.JSONField(default=dict, blank=True)
    v4_connected_at = models.DateTimeField(null=True, blank=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"PolarConnection({self.user_id}, {self.polar_user_id or 'pending'})"

    def legacy_athlete_day_check_label(self):
        return ""
        return f"{self.athlete} - {self.date} ({self.effective_status or '—'})"


class CorosWorkoutPush(models.Model):
    """Raw, authenticated COROS push awaiting athlete/OAuth processing."""

    payload_hash = models.CharField(max_length=64, unique=True)
    payload = models.JSONField(default=dict)
    processed = models.BooleanField(default=False)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at", "-id"]

    def __str__(self):
        return f"COROS push {self.payload_hash[:12]}"


class PolarAnalysisSettings(models.Model):
    """Explicit HR analysis limits, separate from athlete-facing zone labels."""
    athlete = models.OneToOneField(Athlete, on_delete=models.CASCADE, related_name="polar_analysis_settings")
    hr_upper_bpm = models.JSONField(default=list)
    estimated = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)


class TrainingPhoto(models.Model):
    """Private, normalized JPEG; references survive training copies."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    image = models.BinaryField()
    thumbnail = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)

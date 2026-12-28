from core.views.athlete_data import athlete_data, coach_athlete_delete_view
from core.views.missing_schedule import missing_schedule_view
from core.views.garmin_f import garmin_type_f_ayc_view
from core.views.training_photos import training_photo, training_slot_photo
from core.views.polar_raw import polar_raw_view
from core.views.garmin_e import garmin_type_e_ayc_view
from django.urls import path
from django.contrib.auth import views as auth_views
from django.views.generic import TemplateView
from core.auth import AthleteAwareLoginView, ThrottledAuthenticationForm

# Import views explicitly to avoid any name collisions via views/__init__.py
from core.views.coach import (
    daily_overview_view,
    daily_overview_other_view,
    dashboard_view,
    garmin_uploads_view,
    garmin_upload_download_view,
    new_plans_wishes_view,
    settings_view,
    detailed_camps_view,
    detailed_camp_detail_view,
    track_timer_view,
    coach_tools_view,
    evaluations_view,
    evaluation_fill_view,
    evaluation_feedback_save_view,
    match_overview_view,
    match_overview_create_view,
    match_overview_delete_view,
    match_overview_detail_view,
    pr_database_view,
    pr_database_import_view,
    pr_database_detail_view,
    polar_integration_view,
    polar_connect_view,
    polar_v4_connect_view,
    polar_callback_view,
    polar_sync_test_view,
    polar_steps_view,
    polar_splits_view,
    polar_v4_laps_test_view,
    polar_activity_suggestions_view,
    polar_type_a_ayc_view,
    garmin_type_c_ayc_view,
    garmin_type_d_ayc_view,
    coach_console_view,
    planning_overview_view,
    focus_points_view,
    year_planner_view,
    year_planner_entry_save_view,
    year_planner_training_resize_view,
    year_planner_training_batch_view,
    year_planner_whereabout_save_view,
    trainer_stats_view,
    trainer_athlete_stats_view,
    athlete_base_planning_view,
    trainer_planning_view,
    trainer_planning_detail_view,
    trainer_planning_delete_view,
    coach_wucd_settings_view,
    races_overview_view,
    coach_plans_view,
    coach_plan_create_view,
    coach_plan_edit_view,
    coach_plan_delete_view,
    coach_athletes_view,
    coach_athlete_create_view,
    coach_athlete_edit_view,
    athlete_settings_view,
    dismiss_meeting_requests_view,
    coach_athlete_target_prs_view,
    coach_groups_view,
    coach_group_create_view,
    coach_group_edit_view,
    coach_group_delete_view,
    coach_assignments_view,
    coach_assignment_edit_view,
    coach_saved_trainings_view,
    coach_saved_training_delete_view,
    coach_saved_training_move_view,
    standard_strength_list_view,
    standard_strength_form_view,
    standard_strength_delete_view,
    standard_strength_archive_view,
    standard_strength_detail_view,
    race_calendar_view,
    race_calendar_type_save_view,
    race_calendar_delete_view,
    race_calendar_distance_add_view,
    race_calendar_distance_delete_view,
    race_calendar_entries_save_view,
    race_select_view,
)

from core.views.calendar import (
    calendar_view,
    flex_planner_view,
    calendar_test,
    week_phase_set,
    athlete_week_phase_set,
    athlete_year_calendar_view,
)

from core.views.legacy_targets import (
    plan_targets_view,
    plan_targets_modal,
)

from core.views.slots import (
    slot_open,
    slot_detail,
    slot_modal,
    slot_copy,
    slot_paste,
    slot_reset_override,
    slot_clipboard_clear,
    week_copy,
    week_paste,
    week_clipboard_clear,
    flex_week_copy,
    flex_week_paste,
    planner_paste_undo,
)

from core.views.stats_debug import stats_debug_view
from core.views.coros import coros_status_view, coros_workout_push_view
from core.views.mysasy import mysasy_view, mysasy_connect, mysasy_callback, mysasy_confirm, mysasy_finish, mysasy_refresh, mysasy_disconnect, mysasy_coach_view
from core.views.coros_mcp import coros_mcp_view, coros_mcp_connect, coros_mcp_callback, coros_mcp_disconnect, coros_mcp_preview, coros_mcp_import, coros_mcp_ai_permission
from core.views.garmin import garmin_connect_view, garmin_callback_view, garmin_withdraw_view, garmin_connections_view, garmin_athlete_activities_view, garmin_activity_push_view, garmin_health_push_view
from core.views.oura import oura_connect_view, oura_callback_view, oura_disconnect_view, oura_test_view, oura_vitals_import_view, oura_device_timezone_view
from core.views.oura import oura_daily_data_view


urlpatterns = [
    path("training-photos/slot/<int:slot_id>/<uuid:photo_id>/", training_slot_photo, name="training_slot_photo"),
    path("training-photos/<int:segment_id>/<uuid:photo_id>/", training_photo, name="training_photo"),
    path("coach/garmin/<int:athlete_id>/activities/", garmin_athlete_activities_view, name="garmin_athlete_activities"),
    path("integrations/garmin/activities/<str:key>/", garmin_activity_push_view, name="garmin_activity_push"),
    path("integrations/garmin/health/<str:key>/", garmin_health_push_view, name="garmin_health_push"),
    path("coach/garmin/", garmin_connections_view, name="garmin_connections"),
    path("integrations/garmin/connect/", garmin_connect_view, name="garmin_connect"),
    path("integrations/garmin/callback/", garmin_callback_view, name="garmin_callback"),
    path("integrations/garmin/withdraw-ai/", garmin_withdraw_view, name="garmin_withdraw"),
    path("integrations/oura/connect/", oura_connect_view, name="oura_connect"),
    path("integrations/oura/callback/", oura_callback_view, name="oura_callback"),
    path("integrations/oura/disconnect/", oura_disconnect_view, name="oura_disconnect"),
    path("integrations/oura/test/", oura_test_view, name="oura_test"),
    path("coach/hardware/oura/", oura_daily_data_view, name="oura_daily_data"),
    path("integrations/oura/vitals-import/", oura_vitals_import_view, name="oura_vitals_import"),
    path("integrations/oura/device-timezone/", oura_device_timezone_view, name="oura_device_timezone"),
    path(
        "privacy/",
        TemplateView.as_view(template_name="core/privacy_policy.html"),
        name="privacy_policy",
    ),
    path(
        "terms/",
        TemplateView.as_view(template_name="core/terms_of_service.html"),
        name="terms_of_service",
    ),
    path("integrations/polar/raw-data/", polar_raw_view, name="polar_raw"),
    # Login / Logout
    path(
        "login/",
        AthleteAwareLoginView.as_view(
            template_name="core/login.html",
            authentication_form=ThrottledAuthenticationForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(next_page="/login/"), name="logout"),
    path(
        "password-change/",
        auth_views.PasswordChangeView.as_view(template_name="core/password_change_form.html"),
        name="password_change",
    ),
    path(
        "password-change/done/",
        auth_views.PasswordChangeDoneView.as_view(template_name="core/password_change_done.html"),
        name="password_change_done",
    ),

    # Dashboard / settings
    path("", dashboard_view, name="dashboard"),
    path("integrations/garmin/uploads/<int:activity_id>/download/", garmin_upload_download_view, name="garmin_upload_download"),
    path("integrations/garmin/uploads/", garmin_uploads_view, name="garmin_uploads"),
    path("new-plans-wishes/", new_plans_wishes_view, name="new_plans_wishes"),
    path("settings/", settings_view, name="settings"),
    path("missing-schedule/", missing_schedule_view, name="missing_schedule"),
    path("timer/", track_timer_view, name="track_timer"),
    path("coach-tools/", coach_tools_view, name="coach_tools"),
    path("evaluations/", evaluations_view, name="evaluations"),
    path("evaluations/response/<int:response_id>/feedback/", evaluation_feedback_save_view, name="evaluation_feedback_save"),
    path("evaluations/<int:questionnaire_id>/", evaluation_fill_view, name="evaluation_fill"),
    path("coach-tools/match-overview/", match_overview_view, name="match_overview"),
    path("coach-tools/match-overview/new/", match_overview_create_view, name="match_overview_create"),
    path("coach-tools/match-overview/<int:match_id>/delete/", match_overview_delete_view, name="match_overview_delete"),
    path("coach-tools/match-overview/<int:match_id>/", match_overview_detail_view, name="match_overview_detail"),
    path("coach-tools/pr-database/", pr_database_view, name="pr_database"),
    path("coach-tools/pr-database/add-pbs/", pr_database_import_view, name="pr_database_import"),
    path("coach-tools/pr-database/<int:record_id>/", pr_database_detail_view, name="pr_database_detail"),
    path("integrations/polar/", polar_integration_view, name="polar_integration"),
    path("integrations/polar/connect/", polar_connect_view, name="polar_connect"),
    path("integrations/polar/connect-v4/", polar_v4_connect_view, name="polar_v4_connect"),
    path("integrations/polar/callback/", polar_callback_view, name="polar_callback"),
    path("integrations/polar/sync-test/", polar_sync_test_view, name="polar_sync_test"),
    path("integrations/polar/steps/", polar_steps_view, name="polar_steps"),
    path("integrations/polar/splits/", polar_splits_view, name="polar_splits"),
    path("integrations/polar/v4-laps-test/", polar_v4_laps_test_view, name="polar_v4_laps_test"),
    path("integrations/polar/activity-suggestions/", polar_activity_suggestions_view, name="polar_activity_suggestions"),
    path("integrations/polar/type-a-ayc/", polar_type_a_ayc_view, name="polar_type_a_ayc"),
    path("integrations/garmin/type-c-ayc/", garmin_type_c_ayc_view, name="garmin_type_c_ayc"),
    path("integrations/garmin/type-d-ayc/", garmin_type_d_ayc_view, name="garmin_type_d_ayc"),
    path("integrations/garmin/type-f-ayc/", garmin_type_f_ayc_view, name="garmin_type_f_ayc"),
    path("integrations/garmin/type-e-ayc/", garmin_type_e_ayc_view, name="garmin_type_e_ayc"),
    path("integrations/coros/status/", coros_status_view, name="coros_status"),
    path("integrations/mysasy/", mysasy_view, name="mysasy"),
    path("coach/athletes/<int:athlete_id>/mysasy/", mysasy_coach_view, name="mysasy_coach"),
    path("integrations/mysasy/connect/", mysasy_connect, name="mysasy_connect"),
    path("integrations/mysasy/callback/", mysasy_callback, name="mysasy_callback"),
    path("integrations/mysasy/confirm/", mysasy_confirm, name="mysasy_confirm"),
    path("integrations/mysasy/finish/", mysasy_finish, name="mysasy_finish"),
    path("integrations/mysasy/refresh/", mysasy_refresh, name="mysasy_refresh"),
    path("integrations/mysasy/disconnect/", mysasy_disconnect, name="mysasy_disconnect"),
    path("integrations/coros/mcp/", coros_mcp_view, name="coros_mcp"),
    path("integrations/coros/mcp/ai-permission/", coros_mcp_ai_permission, name="coros_mcp_ai_permission"),
    path("integrations/coros/mcp/connect/", coros_mcp_connect, name="coros_mcp_connect"),
    path("integrations/coros/mcp/callback/", coros_mcp_callback, name="coros_mcp_callback"),
    path("integrations/coros/mcp/disconnect/", coros_mcp_disconnect, name="coros_mcp_disconnect"),
    path("integrations/coros/mcp/preview/", coros_mcp_preview, name="coros_mcp_preview"),
    path("integrations/coros/mcp/import/", coros_mcp_import, name="coros_mcp_import"),
    path("integrations/coros/workouts/", coros_workout_push_view, name="coros_workout_push"),

    # Coach console
    path("coach/", coach_console_view, name="coach_console"),
    path("planning/", planning_overview_view, name="planning_overview"),
    path("planning/detailed-camps/", detailed_camps_view, name="detailed_camps"),
    path("planning/detailed-camps/camp/", detailed_camp_detail_view, name="detailed_camp_detail"),
    path("planning/year/", year_planner_view, name="year_planner"),
    path("planning/year/entry/", year_planner_entry_save_view, name="year_planner_entry_save"),
    path("planning/year/training/resize/", year_planner_training_resize_view, name="year_planner_training_resize"),
    path("planning/year/training/batch/", year_planner_training_batch_view, name="year_planner_training_batch"),
    path("planning/year/whereabout/", year_planner_whereabout_save_view, name="year_planner_whereabout_save"),
    path("planning/focus-points/", focus_points_view, name="focus_points"),
    path("planning/stats/", trainer_stats_view, name="trainer_stats"),
    path("planning/stats/athlete/<int:athlete_id>/", trainer_athlete_stats_view, name="trainer_athlete_stats"),
    path("planning/stats/athlete/<int:athlete_id>/vitals/", trainer_athlete_stats_view, {"vitals": True}, name="trainer_athlete_vitals"),
    path("planning/base/", athlete_base_planning_view, name="athlete_base_planning"),
    path("planning/trainer/", trainer_planning_view, name="trainer_planning"),
    path("planning/trainer/<int:plan_id>/", trainer_planning_detail_view, name="trainer_planning_detail"),
    path("planning/trainer/<int:plan_id>/delete/", trainer_planning_delete_view, name="trainer_planning_delete"),
    path("coach/wu-settings/", coach_wucd_settings_view, name="coach_wucd_settings"),
    path("races/", races_overview_view, name="races_overview"),

    # Coach: Plans CRUD
    path("coach/plans/", coach_plans_view, name="coach_plans"),
    path("coach/plans/new/", coach_plan_create_view, name="coach_plan_create"),
    path("coach/plans/<int:plan_id>/edit/", coach_plan_edit_view, name="coach_plan_edit"),
    path("coach/plans/<int:plan_id>/delete/", coach_plan_delete_view, name="coach_plan_delete"),

    # Coach: Athletes CRUD
    path("coach/athletes/", coach_athletes_view, name="coach_athletes"),
    path("coach/athletes/new/", coach_athlete_create_view, name="coach_athlete_create"),
    path("coach/athletes/<int:athlete_id>/edit/", coach_athlete_edit_view, name="coach_athlete_edit"),
    path("athlete/settings/", athlete_settings_view, name="athlete_settings"),
    path("coach/meeting-requests/dismiss/", dismiss_meeting_requests_view, name="dismiss_meeting_requests"),
    path("coach/athletes/<int:athlete_id>/target-prs/", coach_athlete_target_prs_view, name="coach_athlete_target_prs"),
    path("coach/athletes/<int:athlete_id>/data/", athlete_data, name="athlete_data"),
    path("coach/athletes/<int:athlete_id>/delete/", coach_athlete_delete_view, name="coach_athlete_delete"),

    # Coach: Groups CRUD
    path("coach/groups/", coach_groups_view, name="coach_groups"),
    path("coach/groups/new/", coach_group_create_view, name="coach_group_create"),
    path("coach/groups/<int:group_id>/edit/", coach_group_edit_view, name="coach_group_edit"),
    path("coach/groups/<int:group_id>/delete/", coach_group_delete_view, name="coach_group_delete"),

    # Coach: Assignments (editable)
    path("coach/assignments/", coach_assignments_view, name="coach_assignments"),
    path("coach/assignments/<int:plan_id>/edit/", coach_assignment_edit_view, name="coach_assignment_edit"),

    # Coach: Saved training templates
    path("coach/saved-trainings/", coach_saved_trainings_view, name="coach_saved_trainings"),
    path("coach/saved-trainings/<int:template_id>/delete/", coach_saved_training_delete_view, name="coach_saved_training_delete"),
    path("coach/saved-trainings/<int:template_id>/move/<str:direction>/", coach_saved_training_move_view, name="coach_saved_training_move"),

    # Coach: Standard strength programs
    path("planning/standard-strength/", standard_strength_list_view, name="standard_strength_list"),
    path("planning/standard-strength/new/", standard_strength_form_view, name="standard_strength_create"),
    path("planning/standard-strength/<int:program_id>/edit/", standard_strength_form_view, name="standard_strength_edit"),
    path("planning/standard-strength/<int:program_id>/delete/", standard_strength_delete_view, name="standard_strength_delete"),
    path("planning/standard-strength/<int:program_id>/archive/", standard_strength_archive_view, name="standard_strength_archive"),
    path("planning/standard-strength/<int:program_id>/", standard_strength_detail_view, name="standard_strength_detail"),

    # Race calendar
    path("race-calendar/", race_calendar_view, name="race_calendar"),
    path("race-calendar/<int:race_id>/type/", race_calendar_type_save_view, name="race_calendar_type_save"),
    path("race-calendar/<int:race_id>/delete/", race_calendar_delete_view, name="race_calendar_delete"),
    path("race-calendar/<int:race_id>/distances/add/", race_calendar_distance_add_view, name="race_calendar_distance_add"),
    path("race-calendar/<int:race_id>/distances/<int:distance_id>/delete/", race_calendar_distance_delete_view, name="race_calendar_distance_delete"),
    path("race-calendar/<int:race_id>/entries/save/", race_calendar_entries_save_view, name="race_calendar_entries_save"),
    path("race-select/", race_select_view, name="race_select"),

    # Calendar
    path("calendar/", calendar_view, name="calendar"),
    path("flex-planner/", flex_planner_view, name="flex_planner"),
    path("calendar-test/", calendar_test, name="calendar_test"),

    # Athlete console
    path("athlete/year/", athlete_year_calendar_view, name="athlete_year_calendar"),

    # Week phase
    path("week-phase/<int:y>/<int:m>/<int:d>/", week_phase_set, name="week_phase_set"),
    path("athlete-week-phase/<int:y>/<int:m>/<int:d>/", athlete_week_phase_set, name="athlete_week_phase_set"),

    # Plan targets
    path("plans/<int:plan_id>/targets/", plan_targets_view, name="plan_targets"),
    path("plans/<int:plan_id>/targets-modal/", plan_targets_modal, name="plan_targets_modal"),

    # Slot endpoints
    path("slot-open/<int:y>/<int:m>/<int:d>/<int:slot_index>/", slot_open, name="slot_open"),
    path("slot/<int:slot_id>/", slot_detail, name="slot_detail"),
    path("slot-modal/<int:yyyy>/<int:mm>/<int:dd>/<int:slot_index>/", slot_modal, name="slot_modal"),
    path("slot-copy/<int:yyyy>/<int:mm>/<int:dd>/<int:slot_index>/", slot_copy, name="slot_copy"),
    path("slot-paste/<int:yyyy>/<int:mm>/<int:dd>/<int:slot_index>/", slot_paste, name="slot_paste"),
    path("slot-reset-override/<int:yyyy>/<int:mm>/<int:dd>/<int:slot_index>/", slot_reset_override, name="slot_reset_override"),
    path("slot-clipboard-clear/", slot_clipboard_clear, name="slot_clipboard_clear"),

    # Week copy/paste
    path("week-copy/<int:yyyy>/<int:mm>/<int:dd>/", week_copy, name="week_copy"),
    path("week-paste/<int:yyyy>/<int:mm>/<int:dd>/", week_paste, name="week_paste"),
    path("week-clipboard-clear/", week_clipboard_clear, name="week_clipboard_clear"),
    path("flex-week-copy/", flex_week_copy, name="flex_week_copy"),
    path("flex-week-paste/", flex_week_paste, name="flex_week_paste"),
    path("planner-paste-undo/<uuid:token>/", planner_paste_undo, name="planner_paste_undo"),

    # Stats debug
    path("stats-debug/", stats_debug_view, name="stats_debug"),
    path("coach/daily-overview/", daily_overview_view, name="daily_overview"),
    path("coach/daily-overview-other/", daily_overview_other_view, name="daily_overview_other"),
]

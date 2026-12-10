"""URL routing for the Local Tabulation app."""
from django.urls import path

from tabapp import views

app_name = "tabapp"

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", views.StaffOrJudgeLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("settings/", views.user_settings, name="user_settings"),
    path("brand/", views.brand_json, name="brand_json"),
    path("connect/", views.connect_page, name="connect"),
    path("board/", views.board_view, name="board"),
    path("board/data/", views.board_data, name="board_data"),
    path("board/advance-finalists/", views.advance_finalists, name="advance_finalists"),
    path("results/", views.final_results, name="final_results"),
    path("score/home/", views.score_home, name="score_home"),
    path("score/round/<int:round_id>/", views.round_scores, name="score_round"),
    path("score/submit/", views.score_submit, name="score_submit"),
    path("round/<int:round_id>/finalize/", views.finalize_round, name="finalize_round"),
    # Admin routes (under manage/; Django's own admin owns /admin/)
    path("manage/dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("manage/judges/", views.admin_judges, name="admin_judges"),
    path("manage/rounds/", views.admin_rounds, name="admin_rounds"),
    path("manage/candidates/", views.admin_candidates, name="admin_candidates"),
    path("manage/settings/", views.admin_settings, name="admin_settings"),
    path("manage/progress/", views.admin_progress, name="admin_progress"),
    path("manage/activity/", views.admin_activity, name="admin_activity"),
    # Password recovery: staff resets a judge's (forgotten) login password
    path("manage/judges/<int:judge_id>/reset-password/", views.reset_judge_password, name="reset_judge_password"),
    # Delete routes
    path("manage/judges/delete/<int:judge_id>/", views.delete_judge, name="delete_judge"),
    path("manage/candidates/delete/<int:candidate_id>/", views.delete_candidate, name="delete_candidate"),
    path("manage/rounds/delete/<int:round_id>/", views.delete_round, name="delete_round"),
    # Settings JSON endpoints (theme + board background)
    path("manage/theme/save/", views.save_theme, name="save_theme"),
    path("manage/background/upload/", views.upload_background, name="upload_background"),
    # Export/Reset
    path("export/", views.export_scores, name="export_scores"),
    path("reset/scores/", views.reset_scores, name="reset_scores"),
]
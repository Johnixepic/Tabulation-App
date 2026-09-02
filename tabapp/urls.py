"""URL routing for the Local Tabulation app."""
from django.urls import path

from tabapp import views

app_name = "tabapp"

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", views.StaffOrJudgeLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("brand/", views.brand_json, name="brand-json"),
    path("board/", views.board_view, name="board"),
    path("score/home/", views.score_home, name="score-home"),
    path("score/round/<int:round_id>/", views.round_scores, name="score-round"),
    path("score/submit/", views.score_submit, name="score-submit"),
    path("round/<int:round_id>/finalize/", views.finalize_round, name="finalize-round"),
]

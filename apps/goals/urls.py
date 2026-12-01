from django.urls import path

from .views import GoalDetailView, GoalInvestmentPlanView, GoalListCreateView

app_name = "goals"

urlpatterns = [
    path("", GoalListCreateView.as_view(), name="list-create"),
    path("<uuid:goal_id>/investment-plan/", GoalInvestmentPlanView.as_view(), name="plan"),
    path("<uuid:goal_id>/", GoalDetailView.as_view(), name="detail"),
]

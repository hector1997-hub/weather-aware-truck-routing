from django.urls import path

from routing.views import HealthView, HeatmapView, PlanAssessView, PlanPrepareView, PlanView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("plan/", PlanView.as_view(), name="plan"),
    path("plan/prepare/", PlanPrepareView.as_view(), name="plan-prepare"),
    path("plan/assess/", PlanAssessView.as_view(), name="plan-assess"),
    path("heatmap/", HeatmapView.as_view(), name="heatmap"),
]

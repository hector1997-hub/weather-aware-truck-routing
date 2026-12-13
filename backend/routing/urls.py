from django.urls import path

from routing.views import HeatmapView, PlanView

urlpatterns = [
    path("plan/", PlanView.as_view(), name="plan"),
    path("heatmap/", HeatmapView.as_view(), name="heatmap"),
]

from django.urls import path

from routing.views import PlanView

urlpatterns = [
    path("plan/", PlanView.as_view(), name="plan"),
]

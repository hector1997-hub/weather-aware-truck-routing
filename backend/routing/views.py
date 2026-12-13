from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.heatmap import build_heatmap, load_corridor
from routing.planner import PlanRequest, plan_trip
from routing.serializers import HeatmapRequestSerializer, PlanRequestSerializer
from routing.services.routing_provider import GeocodingError, RoutingError, get_provider
from routing.services.weather import WeatherError, get_weather_client


class HealthView(APIView):
    """GET /api/health/ — cheap liveness check (Render health check, frontend wake-up ping)."""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})


class PlanView(APIView):
    """POST /api/plan/ — rank route options by weather risk at each checkpoint's ETA."""

    def post(self, request: Request) -> Response:
        serializer = PlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        plan_request = PlanRequest(
            origin=data["origin"],
            destination=data["destination"],
            departure=data["departure_time"],
            load_lb=data["load_weight_lb"],
            interval_miles=data["interval_miles"],
        )
        try:
            plan = plan_trip(plan_request, get_provider(), get_weather_client())
        except GeocodingError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except (RoutingError, WeatherError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(plan)


class HeatmapView(APIView):
    """POST /api/heatmap/ — hourly weather (0-48 h) on a grid around a plan's routes."""

    def post(self, request: Request) -> Response:
        serializer = HeatmapRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan_id = serializer.validated_data["plan_id"]
        corridor = load_corridor(plan_id)
        if corridor is None:
            return Response(
                {"detail": "This plan has expired. Plan the trip again."},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            return Response(build_heatmap(plan_id, corridor, get_weather_client()))
        except WeatherError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

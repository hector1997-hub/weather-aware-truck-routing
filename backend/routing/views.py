from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.heatmap import build_heatmap, load_corridor
from routing.planner import (
    PlanRequest,
    assess_relayed,
    load_prepared,
    plan_trip,
    prepare_for_browser,
)
from routing.serializers import (
    AssessRequestSerializer,
    HeatmapRequestSerializer,
    PlanRequestSerializer,
)
from routing.services.routing_provider import GeocodingError, RoutingError, get_provider
from routing.services.weather import RelayedWeatherError, WeatherError, get_weather_client

EXPIRED_PLAN = {"detail": "This plan has expired. Plan the trip again."}


def _plan_request(request: Request) -> PlanRequest:
    serializer = PlanRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    return PlanRequest(
        origin=data["origin"],
        destination=data["destination"],
        departure=data["departure_time"],
        load_lb=data["load_weight_lb"],
        interval_miles=data["interval_miles"],
    )


def _upstream_error(exc: Exception) -> Response:
    """Map service errors: bad relayed data or unknown place -> 400, upstream failure -> 502."""
    if isinstance(exc, RelayedWeatherError | GeocodingError):
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


class HealthView(APIView):
    """GET /api/health/ — cheap liveness check (Render health check, frontend wake-up ping)."""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})


class PlanView(APIView):
    """POST /api/plan/ — rank route options by weather risk at each checkpoint's ETA.

    Server mode: the backend fetches the weather itself.
    """

    def post(self, request: Request) -> Response:
        plan_request = _plan_request(request)
        try:
            return Response(plan_trip(plan_request, get_provider(), get_weather_client()))
        except (RoutingError, WeatherError) as exc:
            return _upstream_error(exc)


class PlanPrepareView(APIView):
    """POST /api/plan/prepare/ — browser mode, step 1: routes + Open-Meteo URLs to download."""

    def post(self, request: Request) -> Response:
        plan_request = _plan_request(request)
        try:
            return Response(prepare_for_browser(plan_request, get_provider()))
        except RoutingError as exc:
            return _upstream_error(exc)


class PlanAssessView(APIView):
    """POST /api/plan/assess/ — browser mode, step 2: the plan, from relayed forecasts."""

    def post(self, request: Request) -> Response:
        serializer = AssessRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan_id = serializer.validated_data["plan_id"]
        trip = load_prepared(plan_id)
        if trip is None:
            return Response(EXPIRED_PLAN, status=status.HTTP_404_NOT_FOUND)
        try:
            return Response(assess_relayed(plan_id, trip, serializer.validated_data["forecasts"]))
        except WeatherError as exc:
            return _upstream_error(exc)


class HeatmapView(APIView):
    """POST /api/heatmap/ — hourly weather (0-48 h) on a grid around a plan's routes.

    With `forecasts` (downloaded by the browser from `heatmap_weather`) nothing is fetched
    server-side; without them the server fetches the weather.
    """

    def post(self, request: Request) -> Response:
        serializer = HeatmapRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan_id = serializer.validated_data["plan_id"]
        corridor = load_corridor(plan_id)
        if corridor is None:
            return Response(EXPIRED_PLAN, status=status.HTTP_404_NOT_FOUND)
        forecasts = serializer.validated_data.get("forecasts")
        try:
            if forecasts is not None:
                return Response(build_heatmap(plan_id, corridor, forecasts=forecasts))
            return Response(build_heatmap(plan_id, corridor, get_weather_client()))
        except WeatherError as exc:
            return _upstream_error(exc)

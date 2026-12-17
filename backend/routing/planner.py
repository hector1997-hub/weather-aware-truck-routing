"""Orchestrates a trip plan: geocode -> routes -> checkpoints -> weather -> risk -> ranking.

Two ways to get the weather, with the same result:
- server: `plan_trip` (POST /api/plan/) fetches it from Open-Meteo itself;
- browser: `prepare_for_browser` (POST /api/plan/prepare/) stores the prepared trip and returns
  Open-Meteo URLs; the browser downloads them and `assess_relayed` (POST /api/plan/assess/)
  finishes the plan. This avoids Open-Meteo's per-IP limit on shared hosting IPs.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.core.cache import cache

from routing.checkpoints import Checkpoint, build_checkpoints
from routing.corridor import corridor_grid
from routing.geo import METERS_PER_MILE
from routing.heatmap import PLAN_CACHE_SECONDS, Corridor, heatmap_weather, save_corridor
from routing.recommend import (
    RouteSummary,
    rank_routes,
    recommendation_reason,
    recommended_route_id,
    summarize_route,
)
from routing.risk import CheckpointRisk, assess_checkpoint
from routing.services.routing_provider import (
    Location,
    ProviderRoute,
    RoutingProvider,
    get_route_options,
)
from routing.services.weather import (
    WeatherClient,
    WeatherQuery,
    WeatherSample,
    checkpoint_request_urls,
    samples_from_relayed,
)


@dataclass(frozen=True)
class PlanRequest:
    origin: str
    destination: str
    departure: datetime
    load_lb: float
    interval_miles: int


@dataclass(frozen=True)
class AssessedCheckpoint:
    checkpoint: Checkpoint
    weather: WeatherSample
    risk: CheckpointRisk


@dataclass(frozen=True)
class PreparedTrip:
    """Everything a plan needs except the weather."""

    request: PlanRequest
    provider_name: str
    origin: Location
    destination: Location
    routes: dict[str, ProviderRoute]  # route id -> route, in provider order
    checkpoints: dict[str, list[Checkpoint]]
    corridor: Corridor


def prepare_trip(
    request: PlanRequest, provider: RoutingProvider, now: datetime | None = None
) -> PreparedTrip:
    origin = provider.resolve(request.origin)
    destination = provider.resolve(request.destination)
    found = get_route_options(provider, origin, destination)
    routes = {f"route-{i}": route for i, route in enumerate(found, start=1)}
    checkpoints = {
        rid: build_checkpoints(
            r.coordinates, request.interval_miles, request.departure, r.duration_s, r.vertex_times_s
        )
        for rid, r in routes.items()
    }
    grid, spacing_km = corridor_grid([r.coordinates for r in routes.values()])
    corridor = Corridor(
        points=grid,
        spacing_km=spacing_km,
        load_lb=request.load_lb,
        start=(now or datetime.now(UTC)).astimezone(UTC),
    )
    return PreparedTrip(request, provider.name, origin, destination, routes, checkpoints, corridor)


def weather_queries(trip: PreparedTrip) -> list[WeatherQuery]:
    """One query per checkpoint, route by route (the order `finish_trip` expects)."""
    return [WeatherQuery(cp.lat, cp.lon, cp.eta) for cps in trip.checkpoints.values() for cp in cps]


def finish_trip(
    plan_id: str, trip: PreparedTrip, samples: Sequence[WeatherSample]
) -> dict[str, Any]:
    """Risk, ranking and the response JSON, given one weather sample per checkpoint."""
    assessed = _assess(trip.checkpoints, samples, trip.request.load_lb)
    summaries = [
        summarize_route(
            rid,
            ((a.checkpoint.segment_miles, a.risk.level) for a in assessed[rid]),
            route.duration_s,
        )
        for rid, route in trip.routes.items()
    ]
    ranked = rank_routes(summaries)
    best = recommended_route_id(ranked)
    request = trip.request
    return {
        "plan_id": plan_id,
        "origin": _location_json(trip.origin),
        "destination": _location_json(trip.destination),
        "departure_time": request.departure.isoformat(),
        "load_weight_lb": request.load_lb,
        "interval_miles": request.interval_miles,
        "provider": trip.provider_name,
        "recommended_route_id": best,
        "recommendation_reason": recommendation_reason(ranked),
        "routes": [
            _route_json(s, rank, best, trip.routes[s.route_id], assessed[s.route_id], request)
            for rank, s in enumerate(ranked, start=1)
        ],
        # The heatmap is fetched separately (POST /api/heatmap/) so this response stays fast.
        "heatmap_weather": heatmap_weather(trip.corridor),
    }


def plan_trip(
    request: PlanRequest, provider: RoutingProvider, weather: WeatherClient
) -> dict[str, Any]:
    """Server mode: the backend fetches the weather itself."""
    trip = prepare_trip(request, provider)
    plan_id = save_corridor(trip.corridor)
    return finish_trip(plan_id, trip, weather.samples(weather_queries(trip)))


def prepare_for_browser(
    request: PlanRequest, provider: RoutingProvider, now: datetime | None = None
) -> dict[str, Any]:
    """Browser mode, step 1: store the trip and return the Open-Meteo URLs to download."""
    trip = prepare_trip(request, provider, now)
    plan_id = save_corridor(trip.corridor)
    cache.set(_trip_key(plan_id), trip, PLAN_CACHE_SECONDS)
    return {
        "plan_id": plan_id,
        "weather_requests": checkpoint_request_urls(
            weather_queries(trip), trip.corridor.start or datetime.now(UTC)
        ),
    }


def load_prepared(plan_id: str) -> PreparedTrip | None:
    return cache.get(_trip_key(plan_id))


def assess_relayed(plan_id: str, trip: PreparedTrip, forecasts: Sequence[Any]) -> dict[str, Any]:
    """Browser mode, step 2: finish the plan with the forecasts the browser downloaded."""
    return finish_trip(plan_id, trip, samples_from_relayed(weather_queries(trip), forecasts))


def _trip_key(plan_id: str) -> str:
    return f"trip:{plan_id}"


def _assess(
    checkpoints: dict[str, list[Checkpoint]], samples: Sequence[WeatherSample], load_lb: float
) -> dict[str, list[AssessedCheckpoint]]:
    flat = [(rid, cp) for rid, cps in checkpoints.items() for cp in cps]
    assessed: dict[str, list[AssessedCheckpoint]] = {rid: [] for rid in checkpoints}
    for (rid, cp), sample in zip(flat, samples, strict=True):
        risk = assess_checkpoint(
            sample.wind_mph, sample.rain_in_per_hr, sample.snow_in_per_hr, load_lb
        )
        assessed[rid].append(AssessedCheckpoint(cp, sample, risk))
    return assessed


def _location_json(location: Location) -> dict[str, Any]:
    return {"label": location.label, "lat": location.lat, "lon": location.lon}


def _route_json(
    summary: RouteSummary,
    rank: int,
    best: str | None,
    route: ProviderRoute,
    assessed: list[AssessedCheckpoint],
    request: PlanRequest,
) -> dict[str, Any]:
    return {
        "id": summary.route_id,
        "rank": rank,
        "recommended": summary.route_id == best,
        "not_recommended": summary.has_no_travel,
        "status": _route_status(summary, best),
        "source": route.source,
        "summary": route.summary,
        "distance_miles": round(route.distance_m / METERS_PER_MILE, 1),
        "duration_s": round(route.duration_s),
        "arrival_time": (
            request.departure + timedelta(seconds=round(route.duration_s))
        ).isoformat(),
        "max_risk_level": summary.max_level.label,
        "average_risk": round(summary.average_risk, 3),
        "miles_by_level": {
            level.label: round(miles, 1) for level, miles in summary.miles_by_level.items()
        },
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in route.coordinates]},
        "checkpoints": [_checkpoint_json(a) for a in assessed],
    }


def _route_status(summary: RouteSummary, best: str | None) -> str:
    if summary.has_no_travel:
        return "Not recommended"
    return "Recommended" if summary.route_id == best else "Alternative"


def _checkpoint_json(item: AssessedCheckpoint) -> dict[str, Any]:
    cp, wx, risk = item.checkpoint, item.weather, item.risk
    return {
        "index": cp.index,
        "lat": round(cp.lat, 5),
        "lon": round(cp.lon, 5),
        "mile": round(cp.mile, 1),
        "segment_miles": round(cp.segment_miles, 2),
        "eta": cp.eta.isoformat(),
        "forecast_time": wx.forecast_time.isoformat(),
        "timezone": wx.timezone,
        "wind_mph": round(wx.wind_mph, 1),
        "rain_in_per_hr": round(wx.rain_in_per_hr, 3),
        "snow_in_per_hr": round(wx.snow_in_per_hr, 3),
        "risk_level": risk.level.label,
        "risk_score": int(risk.level),
        "causes": list(risk.causes),
        "load_rule_applied": risk.load_rule_applied,
    }

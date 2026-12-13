"""Orchestrates a trip plan: geocode -> routes -> checkpoints -> weather -> risk -> ranking."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from routing.checkpoints import Checkpoint, build_checkpoints
from routing.corridor import corridor_grid
from routing.geo import METERS_PER_MILE
from routing.heatmap import Corridor, save_corridor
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
from routing.services.weather import WeatherClient, WeatherQuery, WeatherSample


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


def plan_trip(
    request: PlanRequest, provider: RoutingProvider, weather: WeatherClient
) -> dict[str, Any]:
    origin = provider.resolve(request.origin)
    destination = provider.resolve(request.destination)
    routes = get_route_options(provider, origin, destination)
    route_ids = [f"route-{i}" for i in range(1, len(routes) + 1)]

    checkpoints = {
        rid: build_checkpoints(
            r.coordinates, request.interval_miles, request.departure, r.duration_s, r.vertex_times_s
        )
        for rid, r in zip(route_ids, routes, strict=True)
    }
    assessed = _assess(checkpoints, request.load_lb, weather)

    summaries = [
        summarize_route(
            rid,
            ((a.checkpoint.segment_miles, a.risk.level) for a in assessed[rid]),
            route.duration_s,
        )
        for rid, route in zip(route_ids, routes, strict=True)
    ]
    ranked = rank_routes(summaries)
    best = recommended_route_id(ranked)
    routes_by_id = dict(zip(route_ids, routes, strict=True))

    # The heatmap is fetched separately (POST /api/heatmap/) so this response stays fast.
    grid, spacing_km = corridor_grid([r.coordinates for r in routes])
    plan_id = save_corridor(Corridor(points=grid, spacing_km=spacing_km, load_lb=request.load_lb))

    return {
        "plan_id": plan_id,
        "origin": _location_json(origin),
        "destination": _location_json(destination),
        "departure_time": request.departure.isoformat(),
        "load_weight_lb": request.load_lb,
        "interval_miles": request.interval_miles,
        "provider": provider.name,
        "recommended_route_id": best,
        "recommendation_reason": recommendation_reason(ranked),
        "routes": [
            _route_json(s, rank, best, routes_by_id[s.route_id], assessed[s.route_id], request)
            for rank, s in enumerate(ranked, start=1)
        ],
    }


def _assess(
    checkpoints: dict[str, list[Checkpoint]], load_lb: float, weather: WeatherClient
) -> dict[str, list[AssessedCheckpoint]]:
    """Fetch weather for every checkpoint of every route in one batched call."""
    flat = [(rid, cp) for rid, cps in checkpoints.items() for cp in cps]
    samples = weather.samples([WeatherQuery(cp.lat, cp.lon, cp.eta) for _, cp in flat])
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

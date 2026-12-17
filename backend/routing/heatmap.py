"""Hourly weather heatmap (hours 0-48 from now) for the corridor around a plan's routes.

`/api/plan/` stores the corridor grid under a `plan_id`; `/api/heatmap/` turns it into compact
arrays: points [[lat, lon], ...] and values[hour][point] for wind, rain, snow and risk.

Risk uses the same rules as the checkpoints *including the user's cargo weight*, so a red cell
means the same thing as a red checkpoint: "this truck would face Severe conditions here then".

The forecasts come either from the server (`WeatherClient.hourly_series`, cached) or from the
browser, which downloads the URLs in `heatmap_weather` and relays them (never cached).
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.cache import cache

from routing.corridor import CORRIDOR_RADIUS_KM
from routing.geo import LonLat
from routing.risk import assess_checkpoint
from routing.services.weather import (
    WeatherClient,
    WeatherSample,
    series_from_relayed,
    series_request_urls,
)

HEATMAP_HOURS = 49  # hour 0 (now) through hour 48
PLAN_CACHE_SECONDS = 3600


@dataclass(frozen=True)
class Corridor:
    points: list[LonLat]  # (lon, lat), rounded to 2 decimals
    spacing_km: float
    load_lb: float
    start: datetime | None = None  # hour 0, fixed when the plan is made; None = "now"

    @property
    def locations(self) -> list[tuple[float, float]]:
        """(lat, lon) pairs, the order Open-Meteo expects."""
        return [(lat, lon) for lon, lat in self.points]


def save_corridor(corridor: Corridor) -> str:
    plan_id = uuid.uuid4().hex
    cache.set(f"plan:{plan_id}", corridor, PLAN_CACHE_SECONDS)
    return plan_id


def load_corridor(plan_id: str) -> Corridor | None:
    return cache.get(f"plan:{plan_id}")


def _start_hour(corridor: Corridor, now: datetime | None) -> datetime:
    moment = corridor.start or now or datetime.now(UTC)
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def heatmap_weather(corridor: Corridor) -> dict[str, Any]:
    """Where the browser downloads the heatmap forecasts: hour 0 and the Open-Meteo URLs."""
    start = _start_hour(corridor, None)
    return {
        "start_time": start.isoformat(),
        "requests": series_request_urls(corridor.locations, start, HEATMAP_HOURS),
    }


def _columns(series: list[list[WeatherSample]]) -> dict[str, list[list[float]]]:
    """[point][hour] samples -> wind/rain/snow as [hour][point]."""
    return {
        name: [[getattr(point[h], attr) for point in series] for h in range(HEATMAP_HOURS)]
        for name, attr in (
            ("wind", "wind_mph"),
            ("rain", "rain_in_per_hr"),
            ("snow", "snow_in_per_hr"),
        )
    }


def _corridor_key(points: list[LonLat], start: datetime) -> str:
    digest = hashlib.sha1(json.dumps(points).encode()).hexdigest()
    return f"heatmap:{digest}:{int(start.timestamp())}"


def _raw_series(
    corridor: Corridor, weather: WeatherClient, start: datetime
) -> dict[str, list[list[float]]]:
    """Unrounded wind/rain/snow as [hour][point], cached per corridor and start hour."""
    key = _corridor_key(corridor.points, start)
    raw = cache.get(key)
    if raw is None:
        raw = _columns(weather.hourly_series(corridor.locations, start, HEATMAP_HOURS))
        cache.set(key, raw, settings.WEATHER_CACHE_SECONDS)
    return raw


def build_heatmap(
    plan_id: str,
    corridor: Corridor,
    weather: WeatherClient | None = None,
    now: datetime | None = None,
    forecasts: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Heatmap arrays from browser-relayed `forecasts`, or else from the server's `weather`."""
    start = _start_hour(corridor, now)
    if forecasts is not None:
        raw = _columns(series_from_relayed(corridor.locations, start, HEATMAP_HOURS, forecasts))
    elif weather is not None:
        raw = _raw_series(corridor, weather, start)
    else:
        raise ValueError("build_heatmap needs relayed forecasts or a weather client.")
    # Risk from unrounded values so rounding for transport never changes a level.
    risk = [
        [
            int(assess_checkpoint(w, r, s, corridor.load_lb).level)
            for w, r, s in zip(*hour, strict=True)
        ]
        for hour in zip(raw["wind"], raw["rain"], raw["snow"], strict=True)
    ]
    return {
        "plan_id": plan_id,
        "start_time": start.isoformat(),
        "hours": HEATMAP_HOURS,
        "spacing_km": round(corridor.spacing_km, 1),
        "radius_km": CORRIDOR_RADIUS_KM,
        "load_weight_lb": corridor.load_lb,
        "points": [[lat, lon] for lon, lat in corridor.points],
        "wind": [[round(v, 1) for v in hour] for hour in raw["wind"]],
        "rain": [[round(v, 2) for v in hour] for hour in raw["rain"]],
        "snow": [[round(v, 2) for v in hour] for hour in raw["snow"]],
        "risk": risk,
    }

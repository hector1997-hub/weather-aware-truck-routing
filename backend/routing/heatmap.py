"""Hourly weather heatmap (hours 0-48 from now) for the corridor around a plan's routes.

`/api/plan/` stores the corridor grid under a `plan_id`; `/api/heatmap/` turns it into compact
arrays: points [[lat, lon], ...] and values[hour][point] for wind, rain, snow and risk.

Risk uses the same rules as the checkpoints *including the user's cargo weight*, so a red cell
means the same thing as a red checkpoint: "this truck would face Severe conditions here then".
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.cache import cache

from routing.corridor import CORRIDOR_RADIUS_KM
from routing.geo import LonLat
from routing.risk import assess_checkpoint
from routing.services.weather import WeatherClient

HEATMAP_HOURS = 49  # hour 0 (now) through hour 48
PLAN_CACHE_SECONDS = 3600


@dataclass(frozen=True)
class Corridor:
    points: list[LonLat]  # (lon, lat), rounded to 2 decimals
    spacing_km: float
    load_lb: float


def save_corridor(corridor: Corridor) -> str:
    plan_id = uuid.uuid4().hex
    cache.set(f"plan:{plan_id}", corridor, PLAN_CACHE_SECONDS)
    return plan_id


def load_corridor(plan_id: str) -> Corridor | None:
    return cache.get(f"plan:{plan_id}")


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
        series = weather.hourly_series(
            [(lat, lon) for lon, lat in corridor.points], start, HEATMAP_HOURS
        )
        raw = {
            name: [[getattr(point[h], attr) for point in series] for h in range(HEATMAP_HOURS)]
            for name, attr in (
                ("wind", "wind_mph"),
                ("rain", "rain_in_per_hr"),
                ("snow", "snow_in_per_hr"),
            )
        }
        cache.set(key, raw, settings.WEATHER_CACHE_SECONDS)
    return raw


def build_heatmap(
    plan_id: str, corridor: Corridor, weather: WeatherClient, now: datetime | None = None
) -> dict[str, Any]:
    start = (now or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    raw = _raw_series(corridor, weather, start)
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

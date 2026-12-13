"""Open-Meteo forecast client with a per-location, per-hour cache.

- One HTTP request per batch of locations (comma-separated latitude/longitude lists).
- Cache key = coordinates rounded to 2 decimals (~1 km) + the forecast hour (UTC).
  A fetch stores every hour returned for a location, so later ETAs are cache hits.
- Liquid rain = `rain` + `showers` (Open-Meteo reports convective showers separately).
- Snowfall's native unit is cm. Checked against the live API (2026-12-13): with
  `precipitation_unit=inch` it comes back as "inch". We still read `hourly_units` and convert
  (cm/mm -> in), so a change on Open-Meteo's side can't silently skew the snow risk.
- `timezone=auto` gives each location's IANA timezone (times stay unix/UTC), so the UI can
  show checkpoint ETAs in local time when a trip crosses timezones.
- Each checkpoint uses the forecast hour nearest to its ETA. Precipitation values are the
  sum over the preceding hour, i.e. an hourly rate.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from django.conf import settings
from django.core.cache import BaseCache, cache as default_cache

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = ("wind_speed_10m", "rain", "showers", "snowfall")
FORECAST_DAYS = 7  # covers a departure up to 48 h out plus multi-day trips
LOCATIONS_PER_REQUEST = 50  # keeps the URL comfortably short

_TO_INCHES = {"inch": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}
_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 0.621371, "m/s": 2.236936, "kn": 1.150779}


class WeatherError(Exception):
    """Open-Meteo failed or has no forecast for a requested time."""


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    rain_in_per_hr: float
    snow_in_per_hr: float
    forecast_time: datetime  # the forecast hour (UTC) that was used
    timezone: str = "UTC"  # IANA timezone of the location, e.g. "America/Denver"


@dataclass(frozen=True)
class WeatherQuery:
    lat: float
    lon: float
    at: datetime  # timezone-aware ETA


def nearest_hour(moment: datetime) -> datetime:
    moment = moment.astimezone(UTC)
    return (moment + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)


def _location_key(lat: float, lon: float) -> tuple[float, float]:
    return (round(lat, 2), round(lon, 2))


def _cache_key(location: tuple[float, float], hour: datetime) -> str:
    return f"wx:{location[0]:.2f}:{location[1]:.2f}:{int(hour.timestamp())}"


def _convert(value: float | None, unit: str, table: dict[str, float], name: str) -> float:
    if unit not in table:
        raise WeatherError(f"Unexpected unit '{unit}' for {name}.")
    return (value or 0.0) * table[unit]


class WeatherClient:
    def __init__(
        self, session: requests.Session | None = None, cache: BaseCache | None = None
    ) -> None:
        self.session = session or requests.Session()
        self.cache = cache or default_cache
        self.timeout = settings.HTTP_TIMEOUT_SECONDS
        self.cache_seconds = settings.WEATHER_CACHE_SECONDS

    def samples(self, queries: Sequence[WeatherQuery]) -> list[WeatherSample]:
        """One sample per query, in the same order."""
        keys = [_cache_key(_location_key(q.lat, q.lon), nearest_hour(q.at)) for q in queries]
        found = self.cache.get_many(keys)
        missing = {_location_key(q.lat, q.lon) for q, k in zip(queries, keys) if k not in found}
        if missing:
            found.update(self._fetch_and_cache(sorted(missing)))

        samples = []
        for query, key in zip(queries, keys):
            if key not in found:
                raise WeatherError(
                    f"No forecast available for {query.at.isoformat()} "
                    f"at ({query.lat:.2f}, {query.lon:.2f})."
                )
            samples.append(found[key])
        return samples

    def _fetch_and_cache(self, locations: Sequence[tuple[float, float]]) -> dict[str, WeatherSample]:
        entries: dict[str, WeatherSample] = {}
        for start in range(0, len(locations), LOCATIONS_PER_REQUEST):
            chunk = locations[start : start + LOCATIONS_PER_REQUEST]
            for location, forecast in zip(chunk, self._request(chunk)):
                entries.update(self._parse_forecast(location, forecast))
        self.cache.set_many(entries, timeout=self.cache_seconds)
        return entries

    def _request(self, locations: Sequence[tuple[float, float]]) -> list[dict[str, Any]]:
        params = {
            "latitude": ",".join(f"{lat:.2f}" for lat, _ in locations),
            "longitude": ",".join(f"{lon:.2f}" for _, lon in locations),
            "hourly": ",".join(HOURLY_VARIABLES),
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "auto",
            "timeformat": "unixtime",
            "forecast_days": FORECAST_DAYS,
        }
        try:
            response = self.session.request(
                "GET", FORECAST_URL, params=params, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise WeatherError(f"Open-Meteo request failed: {exc}") from exc
        if not response.ok:
            raise WeatherError(f"Open-Meteo returned HTTP {response.status_code}: {response.text[:300]}")
        data = response.json()
        forecasts = data if isinstance(data, list) else [data]  # single location -> object
        if len(forecasts) != len(locations):
            raise WeatherError("Open-Meteo returned a different number of locations than requested.")
        return forecasts

    @staticmethod
    def _parse_forecast(
        location: tuple[float, float], forecast: dict[str, Any]
    ) -> dict[str, WeatherSample]:
        hourly, units = forecast["hourly"], forecast["hourly_units"]
        timezone = forecast.get("timezone") or "UTC"
        entries = {}
        for i, timestamp in enumerate(hourly["time"]):
            hour = datetime.fromtimestamp(timestamp, tz=UTC)
            rain = _convert(hourly["rain"][i], units["rain"], _TO_INCHES, "rain")
            showers = _convert(hourly["showers"][i], units["showers"], _TO_INCHES, "showers")
            entries[_cache_key(location, hour)] = WeatherSample(
                wind_mph=_convert(hourly["wind_speed_10m"][i], units["wind_speed_10m"], _TO_MPH, "wind"),
                rain_in_per_hr=rain + showers,
                snow_in_per_hr=_convert(hourly["snowfall"][i], units["snowfall"], _TO_INCHES, "snowfall"),
                forecast_time=hour,
                timezone=timezone,
            )
        return entries


def get_weather_client() -> WeatherClient:
    return WeatherClient()

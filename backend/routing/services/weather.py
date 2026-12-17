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

Browser relay: Open-Meteo's free quota is per IP, and free hosting shares outbound IPs, so the
deployed frontend downloads the forecasts itself. The backend builds the exact request URLs
(`checkpoint_request_urls`, `series_request_urls`) and parses what the browser sends back
(`samples_from_relayed`, `series_from_relayed`) with the same unit checks. Relayed data is
validated against the requested locations and never written to the shared cache.
"""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from django.conf import settings
from django.core.cache import BaseCache
from django.core.cache import cache as default_cache

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = ("wind_speed_10m", "rain", "showers", "snowfall")
FORECAST_DAYS = 7  # covers a departure up to 48 h out plus multi-day trips
LOCATIONS_PER_REQUEST = 50  # keeps the URL comfortably short
SERIES_LOCATIONS_PER_REQUEST = 100  # heatmap batches: ~1.5 s and ~200 KB each for 49 hours
MAX_PARALLEL_REQUESTS = 4
RELAY_COORDINATE_TOLERANCE_DEG = 0.25  # Open-Meteo answers with its grid cell's coordinates

_TO_INCHES = {"inch": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}
_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 0.621371, "m/s": 2.236936, "kn": 1.150779}


class WeatherError(Exception):
    """Open-Meteo failed or has no forecast for a requested time."""


class RelayedWeatherError(WeatherError):
    """Forecast data relayed by the browser is malformed or doesn't match the request."""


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


def _params(locations: Sequence[tuple[float, float]], window: dict[str, Any]) -> dict[str, Any]:
    return {
        "latitude": ",".join(f"{lat:.2f}" for lat, _ in locations),
        "longitude": ",".join(f"{lon:.2f}" for _, lon in locations),
        "hourly": ",".join(HOURLY_VARIABLES),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timeformat": "unixtime",
        **window,
    }


def _chunks(
    locations: Sequence[tuple[float, float]], size: int
) -> list[Sequence[tuple[float, float]]]:
    return [locations[i : i + size] for i in range(0, len(locations), size)]


def _url(locations: Sequence[tuple[float, float]], window: dict[str, Any]) -> str:
    url = requests.Request("GET", FORECAST_URL, params=_params(locations, window)).prepare().url
    assert url is not None
    return url


def _series_window(start: datetime, hours: int) -> dict[str, str]:
    end = start + timedelta(hours=hours - 1)
    return {
        "timezone": "GMT",  # start_hour/end_hour are read in this timezone
        "start_hour": start.strftime("%Y-%m-%dT%H:%M"),
        "end_hour": end.strftime("%Y-%m-%dT%H:%M"),
    }


def _utc_hour(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def checkpoint_locations(queries: Sequence[WeatherQuery]) -> list[tuple[float, float]]:
    """The distinct rounded (lat, lon) cells for the queries, in request order."""
    return sorted({_location_key(q.lat, q.lon) for q in queries})


def checkpoint_request_urls(queries: Sequence[WeatherQuery], now: datetime) -> list[str]:
    """Open-Meteo URLs covering every query's forecast hour, for the browser to download.

    `forecast_hours` counts from the current hour whatever each location's timezone is, so
    `timezone=auto` still gives every checkpoint its local timezone. `past_hours=1` keeps the
    current hour available if the clock ticks over before the browser sends the request.
    """
    last_hour = max(nearest_hour(q.at) for q in queries)
    hours_ahead = int((last_hour - _utc_hour(now)).total_seconds() // 3600)
    window = {"timezone": "auto", "forecast_hours": max(hours_ahead, 0) + 2, "past_hours": 1}
    return [
        _url(chunk, window)
        for chunk in _chunks(checkpoint_locations(queries), LOCATIONS_PER_REQUEST)
    ]


def series_request_urls(
    locations: Sequence[tuple[float, float]], start: datetime, hours: int
) -> list[str]:
    """Open-Meteo URLs for `hours` hourly values from `start`, for the browser to download."""
    window = _series_window(_utc_hour(start), hours)
    return [_url(chunk, window) for chunk in _chunks(locations, SERIES_LOCATIONS_PER_REQUEST)]


def _check_relayed(
    forecasts: Sequence[Any], locations: Sequence[tuple[float, float]]
) -> list[list[WeatherSample]]:
    """Parse relayed forecasts, one per requested location and in the same order."""
    if len(forecasts) != len(locations):
        raise RelayedWeatherError(
            f"Expected forecasts for {len(locations)} locations, got {len(forecasts)}."
        )
    parsed = []
    for (lat, lon), forecast in zip(locations, forecasts, strict=True):
        try:
            got_lat, got_lon = float(forecast["latitude"]), float(forecast["longitude"])
            samples = WeatherClient._parse_samples(forecast)
        except RelayedWeatherError:
            raise
        except WeatherError as exc:  # e.g. an unknown unit
            raise RelayedWeatherError(str(exc)) from exc
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            raise RelayedWeatherError("Relayed forecast data is malformed.") from exc
        if (
            abs(got_lat - lat) > RELAY_COORDINATE_TOLERANCE_DEG
            or abs(got_lon - lon) > RELAY_COORDINATE_TOLERANCE_DEG
        ):
            raise RelayedWeatherError(
                f"A relayed forecast is for ({got_lat:.2f}, {got_lon:.2f}), "
                f"not the requested ({lat:.2f}, {lon:.2f})."
            )
        parsed.append(samples)
    return parsed


def samples_from_relayed(
    queries: Sequence[WeatherQuery], forecasts: Sequence[Any]
) -> list[WeatherSample]:
    """Like `WeatherClient.samples`, from forecasts the browser downloaded."""
    locations = checkpoint_locations(queries)
    by_key = {
        _cache_key(location, sample.forecast_time): sample
        for location, samples in zip(locations, _check_relayed(forecasts, locations), strict=True)
        for sample in samples
    }
    result = []
    for q in queries:
        key = _cache_key(_location_key(q.lat, q.lon), nearest_hour(q.at))
        if key not in by_key:
            raise RelayedWeatherError(
                f"Relayed forecasts have no data for {q.at.isoformat()} "
                f"at ({q.lat:.2f}, {q.lon:.2f})."
            )
        result.append(by_key[key])
    return result


def series_from_relayed(
    locations: Sequence[tuple[float, float]],
    start: datetime,
    hours: int,
    forecasts: Sequence[Any],
) -> list[list[WeatherSample]]:
    """Like `WeatherClient.hourly_series`, from forecasts the browser downloaded."""
    try:
        return _ordered_series(_check_relayed(forecasts, locations), _utc_hour(start), hours)
    except RelayedWeatherError:
        raise
    except WeatherError as exc:
        raise RelayedWeatherError(str(exc)) from exc


def _ordered_series(
    parsed: list[list[WeatherSample]], start: datetime, hours: int
) -> list[list[WeatherSample]]:
    expected = [start + timedelta(hours=h) for h in range(hours)]
    series = []
    for samples in parsed:
        by_time = {s.forecast_time: s for s in samples}
        if any(t not in by_time for t in expected):
            raise WeatherError("Open-Meteo returned an incomplete hourly forecast.")
        series.append([by_time[t] for t in expected])
    return series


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
        missing = {
            _location_key(q.lat, q.lon)
            for q, k in zip(queries, keys, strict=True)
            if k not in found
        }
        if missing:
            found.update(self._fetch_and_cache(sorted(missing)))

        samples = []
        for query, key in zip(queries, keys, strict=True):
            if key not in found:
                raise WeatherError(
                    f"No forecast available for {query.at.isoformat()} "
                    f"at ({query.lat:.2f}, {query.lon:.2f})."
                )
            samples.append(found[key])
        return samples

    def hourly_series(
        self, locations: Sequence[tuple[float, float]], start: datetime, hours: int
    ) -> list[list[WeatherSample]]:
        """`hours` consecutive hourly samples from `start` (UTC hour) for each (lat, lon).

        Returns [location][hour]. Batches run in parallel, so 300 locations take ~one round trip.
        """
        start = _utc_hour(start)
        window = _series_window(start, hours)
        chunks = _chunks(locations, SERIES_LOCATIONS_PER_REQUEST)
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_REQUESTS) as pool:
            responses = list(pool.map(lambda chunk: self._request(chunk, window), chunks))
        parsed = [self._parse_samples(f) for batch in responses for f in batch]
        return _ordered_series(parsed, start, hours)

    def _fetch_and_cache(
        self, locations: Sequence[tuple[float, float]]
    ) -> dict[str, WeatherSample]:
        entries: dict[str, WeatherSample] = {}
        window = {"timezone": "auto", "forecast_days": FORECAST_DAYS}
        for chunk in _chunks(locations, LOCATIONS_PER_REQUEST):
            for location, forecast in zip(chunk, self._request(chunk, window), strict=True):
                for sample in self._parse_samples(forecast):
                    entries[_cache_key(location, sample.forecast_time)] = sample
        self.cache.set_many(entries, timeout=self.cache_seconds)
        return entries

    def _request(
        self, locations: Sequence[tuple[float, float]], window: dict[str, Any]
    ) -> list[dict[str, Any]]:
        params = _params(locations, window)
        try:
            response = self.session.request(
                "GET", FORECAST_URL, params=params, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise WeatherError(f"Open-Meteo request failed: {exc}") from exc
        if not response.ok:
            raise WeatherError(
                f"Open-Meteo returned HTTP {response.status_code}: {response.text[:300]}"
            )
        data = response.json()
        forecasts = data if isinstance(data, list) else [data]  # single location -> object
        if len(forecasts) != len(locations):
            raise WeatherError(
                "Open-Meteo returned a different number of locations than requested."
            )
        return forecasts

    @staticmethod
    def _parse_samples(forecast: dict[str, Any]) -> list[WeatherSample]:
        hourly, units = forecast["hourly"], forecast["hourly_units"]
        timezone = forecast.get("timezone") or "UTC"
        samples = []
        for i, timestamp in enumerate(hourly["time"]):
            rain = _convert(hourly["rain"][i], units["rain"], _TO_INCHES, "rain")
            showers = _convert(hourly["showers"][i], units["showers"], _TO_INCHES, "showers")
            samples.append(
                WeatherSample(
                    wind_mph=_convert(
                        hourly["wind_speed_10m"][i], units["wind_speed_10m"], _TO_MPH, "wind"
                    ),
                    rain_in_per_hr=rain + showers,
                    snow_in_per_hr=_convert(
                        hourly["snowfall"][i], units["snowfall"], _TO_INCHES, "snowfall"
                    ),
                    forecast_time=datetime.fromtimestamp(timestamp, tz=UTC),
                    timezone=timezone,
                )
            )
        return samples


def get_weather_client() -> WeatherClient:
    return WeatherClient()

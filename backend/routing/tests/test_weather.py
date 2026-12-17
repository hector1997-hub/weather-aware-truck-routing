from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import pytest
from django.core.cache import cache

from routing.services.weather import (
    WeatherClient,
    WeatherError,
    WeatherQuery,
    checkpoint_request_urls,
    nearest_hour,
    series_request_urls,
)
from routing.tests.conftest import FakeResponse, FakeSession

T0 = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)


def forecast(hours: int = 6, *, snow_unit: str = "cm", wind: float = 10.0) -> dict:
    """One location's Open-Meteo payload: values grow by hour so we can tell hours apart."""
    times = [int((T0 + timedelta(hours=h)).timestamp()) for h in range(hours)]
    return {
        "timezone": "America/Denver",
        "hourly_units": {
            "time": "unixtime",
            "wind_speed_10m": "mp/h",
            "rain": "inch",
            "showers": "inch",
            "snowfall": snow_unit,
        },
        "hourly": {
            "time": times,
            "wind_speed_10m": [wind + h for h in range(hours)],
            "rain": [0.1 * h for h in range(hours)],
            "showers": [0.01] * hours,
            "snowfall": [2.54 * h if snow_unit == "cm" else 1.0 * h for h in range(hours)],
        },
    }


def client_returning(*payloads: list | dict) -> tuple[WeatherClient, FakeSession]:
    responses = iter(payloads)
    session = FakeSession(lambda method, url, kwargs: FakeResponse(next(responses)))
    return WeatherClient(session=session, cache=cache), session


def test_nearest_hour_rounds_half_up_and_to_utc() -> None:
    assert nearest_hour(T0 + timedelta(minutes=29)) == T0
    assert nearest_hour(T0 + timedelta(minutes=30)) == T0 + timedelta(hours=1)
    local = datetime(2026, 12, 14, 2, 10, tzinfo=UTC).astimezone()  # any offset
    assert nearest_hour(local) == datetime(2026, 12, 14, 2, 0, tzinfo=UTC)


def test_multiple_locations_in_one_request_and_values_at_eta_hour() -> None:
    client, session = client_returning([forecast(wind=30.0), forecast()])
    samples = client.samples(
        [
            WeatherQuery(39.7392, -104.9903, T0 + timedelta(hours=2, minutes=10)),
            WeatherQuery(32.7767, -96.7970, T0 + timedelta(hours=3, minutes=50)),
        ]
    )

    assert len(session.calls) == 1
    params = session.calls[0][2]["params"]
    assert params["latitude"] == "32.78,39.74"
    assert params["longitude"] == "-96.80,-104.99"
    assert params["wind_speed_unit"] == "mph"
    assert params["precipitation_unit"] == "inch"

    # Locations are requested sorted: Dallas (wind 30+) first, Denver (wind 10+) second.
    denver, dallas = samples
    assert denver.forecast_time == T0 + timedelta(hours=2)
    assert denver.wind_mph == pytest.approx(12)
    assert denver.rain_in_per_hr == pytest.approx(0.2 + 0.01)  # rain + showers
    assert dallas.forecast_time == T0 + timedelta(hours=4)
    assert dallas.wind_mph == pytest.approx(34)
    assert denver.timezone == "America/Denver"
    assert params["timezone"] == "auto"


def test_snowfall_in_cm_is_converted_to_inches() -> None:
    client, _ = client_returning(forecast(snow_unit="cm"))  # single location -> object
    (sample,) = client.samples([WeatherQuery(40, -100, T0 + timedelta(hours=3))])
    assert sample.snow_in_per_hr == pytest.approx(3.0)


def test_snowfall_already_in_inches_is_kept() -> None:
    client, _ = client_returning(forecast(snow_unit="inch"))
    (sample,) = client.samples([WeatherQuery(40, -100, T0 + timedelta(hours=3))])
    assert sample.snow_in_per_hr == pytest.approx(3.0)


def test_second_call_for_same_rounded_location_uses_cache() -> None:
    client, session = client_returning(forecast())
    client.samples([WeatherQuery(40.001, -100.001, T0)])
    # Same 2-decimal cell, another hour that was stored by the first fetch.
    client.samples([WeatherQuery(40.004, -99.996, T0 + timedelta(hours=5))])
    assert len(session.calls) == 1


def test_eta_beyond_forecast_raises() -> None:
    client, _ = client_returning(forecast(hours=2))
    with pytest.raises(WeatherError, match="No forecast"):
        client.samples([WeatherQuery(40, -100, T0 + timedelta(hours=10))])


def test_http_error_raises_weather_error() -> None:
    session = FakeSession(lambda *a: FakeResponse({"reason": "boom"}, status_code=500))
    with pytest.raises(WeatherError, match="HTTP 500"):
        WeatherClient(session=session).samples([WeatherQuery(40, -100, T0)])


def test_unknown_unit_is_rejected() -> None:
    payload = forecast()
    payload["hourly_units"]["snowfall"] = "furlongs"
    client, _ = client_returning(payload)
    with pytest.raises(WeatherError, match="Unexpected unit"):
        client.samples([WeatherQuery(40, -100, T0)])


def test_url_query_is_well_formed() -> None:
    # Sanity check that params are plain strings/ints that `requests` can encode.
    client, session = client_returning(forecast())
    client.samples([WeatherQuery(40, -100, T0)])
    params = session.calls[0][2]["params"]
    assert parse_qs(f"hourly={params['hourly']}")["hourly"] == [
        "wind_speed_10m,rain,showers,snowfall"
    ]


def test_hourly_series_batches_in_parallel_and_orders_by_hour() -> None:
    def handler(method, url, kwargs):  # type: ignore[no-untyped-def]
        params = kwargs["params"]
        n = len(params["latitude"].split(","))
        return FakeResponse([forecast(hours=6) for _ in range(n)] if n > 1 else forecast(hours=6))

    session = FakeSession(handler)
    locations = [(30 + i * 0.01, -100.0) for i in range(150)]
    series = WeatherClient(session=session).hourly_series(locations, T0 + timedelta(minutes=20), 4)

    assert len(session.calls) == 2  # 100 + 50 locations
    params = session.calls[0][2]["params"]
    assert params["timezone"] == "GMT"
    assert params["start_hour"] == "2026-12-14T08:00"
    assert params["end_hour"] == "2026-12-14T11:00"
    assert "forecast_days" not in params
    assert len(series) == 150 and all(len(s) == 4 for s in series)
    assert [s.forecast_time for s in series[0]] == [T0 + timedelta(hours=h) for h in range(4)]
    assert series[0][2].wind_mph == pytest.approx(12)


def test_hourly_series_rejects_missing_hours() -> None:
    session = FakeSession(lambda *a: FakeResponse(forecast(hours=2)))
    with pytest.raises(WeatherError, match="incomplete"):
        WeatherClient(session=session).hourly_series([(30.0, -100.0)], T0, 5)


def url_params(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(url.split("?", 1)[1]).items()}


def test_checkpoint_urls_dedupe_cells_batch_by_50_and_reach_the_last_eta() -> None:
    now = T0 + timedelta(minutes=50)
    queries = [WeatherQuery(30 + i * 0.01, -100.0, T0 + timedelta(hours=1)) for i in range(60)]
    queries += [WeatherQuery(30.001, -100.001, T0 + timedelta(hours=9, minutes=40))]  # same cell
    urls = checkpoint_request_urls(queries, now)

    assert len(urls) == 2  # 60 distinct cells -> 50 + 10
    first, second = (url_params(u) for u in urls)
    assert len(first["latitude"].split(",")) == 50
    assert len(second["latitude"].split(",")) == 10
    # Last ETA 17:40 rounds to 18:00, 10 h after the current hour (08:00), plus 2 h of margin.
    assert first["forecast_hours"] == "12"
    assert first["past_hours"] == "1"
    assert first["timezone"] == "auto"


def test_series_urls_use_a_gmt_window_in_batches_of_100() -> None:
    locations = [(30 + i * 0.01, -100.0) for i in range(250)]
    urls = series_request_urls(locations, T0 + timedelta(minutes=20), 49)
    assert len(urls) == 3
    params = url_params(urls[0])
    assert params["timezone"] == "GMT"
    assert params["start_hour"] == "2026-12-14T08:00"
    assert params["end_hour"] == "2026-12-16T08:00"
    assert len(url_params(urls[2])["latitude"].split(",")) == 50

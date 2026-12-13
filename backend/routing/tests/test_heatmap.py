from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing import views
from routing.heatmap import HEATMAP_HOURS, Corridor, build_heatmap, save_corridor
from routing.services.weather import WeatherSample

NOW = datetime(2026, 12, 14, 8, 40, tzinfo=UTC)
CORRIDOR = Corridor(points=[(-97.0, 33.0), (-98.0, 34.0)], spacing_km=20.0, load_lb=35_000)


class FakeSeriesWeather:
    """Wind grows by 10 mph per hour at the second point; the first point is calm."""

    def __init__(self) -> None:
        self.calls: list[tuple[list, datetime, int]] = []

    def hourly_series(self, locations, start, hours):  # type: ignore[no-untyped-def]
        self.calls.append((list(locations), start, hours))
        return [
            [
                WeatherSample(
                    wind_mph=0.0 if i == 0 else 10.0 * h,
                    rain_in_per_hr=0.249 if i == 0 else 0.0,
                    snow_in_per_hr=0.0,
                    forecast_time=start + timedelta(hours=h),
                )
                for h in range(hours)
            ]
            for i in range(len(locations))
        ]


def test_build_heatmap_shapes_and_values() -> None:
    weather = FakeSeriesWeather()
    data = build_heatmap("p1", CORRIDOR, weather, now=NOW)  # type: ignore[arg-type]

    locations, start, hours = weather.calls[0]
    assert locations == [(33.0, -97.0), (34.0, -98.0)]  # (lat, lon) for Open-Meteo
    assert start == datetime(2026, 12, 14, 8, 0, tzinfo=UTC)
    assert hours == HEATMAP_HOURS == 49

    assert data["start_time"] == "2026-12-14T08:00:00+00:00"
    assert data["points"] == [[33.0, -97.0], [34.0, -98.0]]
    for name in ("wind", "rain", "snow", "risk"):
        assert len(data[name]) == 49 and all(len(hour) == 2 for hour in data[name])
    assert data["wind"][3] == [0.0, 30.0]


def test_risk_uses_the_users_load_and_unrounded_values() -> None:
    data = build_heatmap("p1", CORRIDOR, FakeSeriesWeather(), now=NOW)  # type: ignore[arg-type]
    # Point 0: rain 0.249 is Moderate (1) even though it is sent rounded as 0.25 (High).
    assert data["rain"][0][0] == 0.25
    assert data["risk"][0][0] == 1
    # Point 1: wind 30 -> Moderate, 40 -> High... 40 mph + 35,000 lb is not > 40,000 -> High (2);
    # 50 mph + 35,000 lb > 30,000 -> No Travel (4).
    assert [data["risk"][h][1] for h in (3, 4, 5)] == [1, 2, 4]


def test_weather_is_cached_per_corridor_and_hour() -> None:
    weather = FakeSeriesWeather()
    build_heatmap("p1", CORRIDOR, weather, now=NOW)  # type: ignore[arg-type]
    build_heatmap("p2", CORRIDOR, weather, now=NOW + timedelta(minutes=10))  # type: ignore[arg-type]
    assert len(weather.calls) == 1
    build_heatmap("p3", CORRIDOR, weather, now=NOW + timedelta(hours=1))  # type: ignore[arg-type]
    assert len(weather.calls) == 2


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> APIClient:
    monkeypatch.setattr(views, "get_weather_client", FakeSeriesWeather)
    return APIClient()


def test_heatmap_endpoint_returns_compact_arrays(api: APIClient) -> None:
    plan_id = save_corridor(CORRIDOR)
    response = api.post("/api/heatmap/", {"plan_id": plan_id}, format="json")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["plan_id"] == plan_id
    assert body["hours"] == 49
    assert len(body["risk"]) == 49


def test_expired_plan_returns_404(api: APIClient) -> None:
    plan_id = save_corridor(CORRIDOR)
    cache.clear()
    response = api.post("/api/heatmap/", {"plan_id": plan_id}, format="json")
    assert response.status_code == 404
    assert "expired" in response.json()["detail"]


def test_malformed_plan_id_returns_400(api: APIClient) -> None:
    response = api.post("/api/heatmap/", {"plan_id": "../etc"}, format="json")
    assert response.status_code == 400

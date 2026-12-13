import math
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from routing import views
from routing.geo import EARTH_RADIUS_MI
from routing.services.routing_provider import (
    GeocodingError,
    Location,
    ProviderRoute,
    RoutingProvider,
)
from routing.services.weather import WeatherQuery, WeatherSample, nearest_hour

DEG_PER_MILE = 360 / (2 * math.pi * EARTH_RADIUS_MI)


def north_route(miles: float, hours: float, lon: float) -> ProviderRoute:
    return ProviderRoute(
        coordinates=[(lon, 30.0), (lon, 30.0 + miles * DEG_PER_MILE)],
        distance_m=miles * 1609.344,
        duration_s=hours * 3600,
        summary=f"Road {lon}",
    )


class FakeProvider(RoutingProvider):
    name = "fake"

    def __init__(self) -> None:
        pass

    def geocode(self, query: str) -> Location:
        if query == "Atlantis":
            raise GeocodingError("Could not find a location for 'Atlantis'.")
        return Location(lat=30.0, lon=-100.0, label=query)

    def routes(self, origin, destination, via=None):  # type: ignore[no-untyped-def]
        # route-1: fastest but crosses strong wind at lon -100; route-2 and -3 are calm.
        return [
            north_route(100, 2, -100.0),
            north_route(100, 3, -101.0),
            north_route(110, 2.5, -102.0),
        ]


class FakeWeather:
    """Wind 47 mph on the lon -100 corridor, calm elsewhere."""

    def samples(self, queries: list[WeatherQuery]) -> list[WeatherSample]:
        return [
            WeatherSample(
                wind_mph=47.0 if round(q.lon) == -100 else 5.0,
                rain_in_per_hr=0.0,
                snow_in_per_hr=0.0,
                forecast_time=nearest_hour(q.at),
            )
            for q in queries
        ]


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> APIClient:
    monkeypatch.setattr(views, "get_provider", FakeProvider)
    monkeypatch.setattr(views, "get_weather_client", FakeWeather)
    return APIClient()


def payload(**overrides: Any) -> dict[str, Any]:
    body = {
        "origin": "Dallas, TX",
        "destination": "Denver, CO",
        "departure_time": (timezone.now() + timedelta(hours=2)).isoformat(),
        "load_weight_lb": 35_000,
        "interval_miles": 25,
    }
    body.update(overrides)
    return body


def test_plan_ranks_routes_and_returns_checkpoints(api: APIClient) -> None:
    response = api.post("/api/plan/", payload(), format="json")
    assert response.status_code == 200, response.data
    data = response.json()

    # 47 mph + 35,000 lb -> No Travel on route-1, so it goes last.
    # route-2 and route-3 are both all-Low; route-3 is faster (2.5 h < 3 h).
    assert len(data["plan_id"]) == 32  # used by POST /api/heatmap/
    assert data["recommended_route_id"] == "route-3"
    assert data["recommendation_reason"] == "Same weather risk; fastest (2h 30m vs 3h 00m)."
    assert [r["id"] for r in data["routes"]] == ["route-3", "route-2", "route-1"]
    assert [r["rank"] for r in data["routes"]] == [1, 2, 3]

    best, _, worst = data["routes"]
    assert best["recommended"] and not best["not_recommended"]
    assert worst["not_recommended"] and worst["max_risk_level"] == "No Travel"
    assert [r["status"] for r in data["routes"]] == [
        "Recommended",
        "Alternative",
        "Not recommended",
    ]
    assert worst["miles_by_level"]["No Travel"] == pytest.approx(100)
    assert best["geometry"]["type"] == "LineString"

    cp = worst["checkpoints"][0]
    assert cp["mile"] == 25
    assert cp["risk_level"] == "No Travel"
    assert cp["causes"] == ["wind+load"]
    assert cp["load_rule_applied"] is True
    assert {
        "lat",
        "lon",
        "eta",
        "timezone",
        "wind_mph",
        "rain_in_per_hr",
        "snow_in_per_hr",
    } <= cp.keys()
    assert len(best["checkpoints"]) == 5  # 25, 50, 75, 100, 110


def test_light_load_makes_the_fast_windy_route_severe_not_no_travel(api: APIClient) -> None:
    data = api.post("/api/plan/", payload(load_weight_lb=30_000), format="json").json()
    windy = next(r for r in data["routes"] if r["id"] == "route-1")
    assert windy["max_risk_level"] == "Severe"
    assert not windy["not_recommended"]
    assert data["recommended_route_id"] == "route-3"  # still wins on fewer Severe miles


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"interval_miles": 30}, "interval_miles"),
        ({"load_weight_lb": 0}, "load_weight_lb"),
        ({"load_weight_lb": -5}, "load_weight_lb"),
        ({"departure_time": "2026-12-14T08:00:00"}, "departure_time"),  # no timezone
        ({"departure_time": "not a date"}, "departure_time"),
        ({"origin": ""}, "origin"),
    ],
)
def test_invalid_input_returns_400_with_field_error(
    api: APIClient, overrides: dict, field: str
) -> None:
    response = api.post("/api/plan/", payload(**overrides), format="json")
    assert response.status_code == 400
    assert field in response.json()


def test_departure_beyond_48_hours_is_rejected(api: APIClient) -> None:
    late = (timezone.now() + timedelta(hours=49)).isoformat()
    response = api.post("/api/plan/", payload(departure_time=late), format="json")
    assert response.status_code == 400
    assert "48 hours" in response.json()["departure_time"][0]


def test_departure_in_the_past_is_rejected(api: APIClient) -> None:
    past = (timezone.now() - timedelta(hours=2)).isoformat()
    response = api.post("/api/plan/", payload(departure_time=past), format="json")
    assert response.status_code == 400


def test_same_origin_and_destination_rejected(api: APIClient) -> None:
    response = api.post("/api/plan/", payload(destination="dallas, tx"), format="json")
    assert response.status_code == 400


def test_unknown_place_returns_400(api: APIClient) -> None:
    response = api.post("/api/plan/", payload(origin="Atlantis"), format="json")
    assert response.status_code == 400
    assert "Atlantis" in response.json()["detail"]


def test_health_check() -> None:
    response = APIClient().get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

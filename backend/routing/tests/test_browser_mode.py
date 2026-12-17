"""Browser mode: the backend hands out Open-Meteo URLs, the browser relays the forecasts back.

`relay()` plays the browser + Open-Meteo: it reads each URL the backend produced and answers
with Open-Meteo-shaped forecasts. The weather it reports matches `FakeWeather` in test_api, so
both modes must produce the very same plan.
"""

import copy
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing import views
from routing.heatmap import HEATMAP_HOURS
from routing.tests.test_api import FakeProvider, FakeWeather, payload


def wind_at(lat: float, lon: float) -> float:
    return 47.0 if round(lon) == -100 else 5.0  # same field as FakeWeather


def hours_requested(params: dict[str, str]) -> list[datetime]:
    if "start_hour" in params:  # heatmap: explicit GMT window
        start = datetime.fromisoformat(params["start_hour"]).replace(tzinfo=UTC)
        end = datetime.fromisoformat(params["end_hour"]).replace(tzinfo=UTC)
        count = int((end - start).total_seconds() // 3600) + 1
    else:  # checkpoints: counted from the current hour
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        start = now - timedelta(hours=int(params["past_hours"]))
        count = int(params["past_hours"]) + int(params["forecast_hours"])
    return [start + timedelta(hours=h) for h in range(count)]


def relay(urls: list[str], **tweaks: Any) -> list[dict[str, Any]]:
    """What the browser would send back after downloading `urls` from Open-Meteo."""
    forecasts = []
    for url in urls:
        assert url.startswith("https://api.open-meteo.com/v1/forecast?")
        params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        hours = hours_requested(params)[: tweaks.get("max_hours")]
        lats = [float(x) for x in params["latitude"].split(",")]
        lons = [float(x) for x in params["longitude"].split(",")]
        for lat, lon in zip(lats, lons, strict=True):
            forecasts.append(
                {
                    "latitude": lat + 0.01,  # Open-Meteo snaps to its grid cell
                    "longitude": lon - 0.01,
                    "timezone": "America/Chicago",
                    "hourly_units": {
                        "time": "unixtime",
                        "wind_speed_10m": "mp/h",
                        "rain": "inch",
                        "showers": "inch",
                        "snowfall": tweaks.get("snow_unit", "inch"),
                    },
                    "hourly": {
                        "time": [int(h.timestamp()) for h in hours],
                        "wind_speed_10m": [wind_at(lat, lon)] * len(hours),
                        "rain": [0.0] * len(hours),
                        "showers": [0.0] * len(hours),
                        "snowfall": [0.0] * len(hours),
                    },
                }
            )
    return forecasts


class NoServerWeather:
    """Browser mode must never fetch weather on the server."""

    def __init__(self) -> None:
        raise AssertionError("The server fetched weather in browser mode.")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> APIClient:
    monkeypatch.setattr(views, "get_provider", FakeProvider)
    monkeypatch.setattr(views, "get_weather_client", NoServerWeather)
    return APIClient()


def prepare(api: APIClient, **overrides: Any) -> dict[str, Any]:
    response = api.post("/api/plan/prepare/", payload(**overrides), format="json")
    assert response.status_code == 200, response.data
    return response.json()


def assess(api: APIClient, plan_id: str, forecasts: list[dict[str, Any]]) -> Any:
    return api.post(
        "/api/plan/assess/", {"plan_id": plan_id, "forecasts": forecasts}, format="json"
    )


def test_prepare_returns_open_meteo_urls_and_fetches_no_weather(api: APIClient) -> None:
    body = prepare(api)
    assert len(body["plan_id"]) == 32
    (url,) = body["weather_requests"]  # 3 routes share 25 checkpoint cells: one request
    params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert params["hourly"] == "wind_speed_10m,rain,showers,snowfall"
    assert params["wind_speed_unit"] == "mph"
    assert params["precipitation_unit"] == "inch"
    assert params["timezone"] == "auto"
    assert params["past_hours"] == "1"
    # Departure in 2 h + up to 3 h of driving: the last ETA rounds to 5-6 h from the current
    # hour, plus 2 h of margin.
    assert int(params["forecast_hours"]) in (7, 8)
    assert "forecast_days" not in params


def test_browser_mode_gives_the_same_plan_as_server_mode(
    api: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = prepare(api)
    browser = assess(api, body["plan_id"], relay(body["weather_requests"]))
    assert browser.status_code == 200, browser.data

    monkeypatch.setattr(views, "get_weather_client", FakeWeather)
    server = api.post("/api/plan/", payload(), format="json")
    assert server.status_code == 200, server.data

    def comparable(plan: dict[str, Any]) -> dict[str, Any]:
        plan = copy.deepcopy(plan)
        for key in ("plan_id", "heatmap_weather", "departure_time"):
            plan.pop(key)
        for route in plan["routes"]:
            route.pop("arrival_time")
            for cp in route["checkpoints"]:
                for key in ("eta", "forecast_time", "timezone"):
                    cp.pop(key)
        return plan

    assert comparable(browser.json()) == comparable(server.json())
    assert browser.json()["recommended_route_id"] == "route-3"
    assert browser.json()["routes"][0]["checkpoints"][0]["timezone"] == "America/Chicago"


def test_assess_rejects_a_wrong_number_of_locations(api: APIClient) -> None:
    body = prepare(api)
    response = assess(api, body["plan_id"], relay(body["weather_requests"])[:-1])
    assert response.status_code == 400
    assert "Expected forecasts for" in response.json()["detail"]


def test_assess_rejects_forecasts_for_other_places(api: APIClient) -> None:
    body = prepare(api)
    forecasts = relay(body["weather_requests"])
    forecasts[0]["latitude"] += 5
    response = assess(api, body["plan_id"], forecasts)
    assert response.status_code == 400
    assert "not the requested" in response.json()["detail"]


def test_assess_rejects_missing_hours(api: APIClient) -> None:
    body = prepare(api)
    response = assess(api, body["plan_id"], relay(body["weather_requests"], max_hours=2))
    assert response.status_code == 400
    assert "no data for" in response.json()["detail"]


def test_assess_rejects_unknown_units(api: APIClient) -> None:
    body = prepare(api)
    response = assess(api, body["plan_id"], relay(body["weather_requests"], snow_unit="ft"))
    assert response.status_code == 400
    assert "Unexpected unit" in response.json()["detail"]


def test_assess_rejects_malformed_forecasts(api: APIClient) -> None:
    body = prepare(api)
    forecasts = relay(body["weather_requests"])
    del forecasts[0]["hourly"]["snowfall"]
    response = assess(api, body["plan_id"], forecasts)
    assert response.status_code == 400
    assert "malformed" in response.json()["detail"]


def test_assess_requires_forecasts(api: APIClient) -> None:
    body = prepare(api)
    response = api.post("/api/plan/assess/", {"plan_id": body["plan_id"]}, format="json")
    assert response.status_code == 400
    assert "forecasts" in response.json()


def test_assess_expired_plan_returns_404(api: APIClient) -> None:
    body = prepare(api)
    cache.clear()
    response = assess(api, body["plan_id"], relay(body["weather_requests"]))
    assert response.status_code == 404
    assert "expired" in response.json()["detail"]


def test_heatmap_from_relayed_forecasts(api: APIClient) -> None:
    body = prepare(api)
    plan = assess(api, body["plan_id"], relay(body["weather_requests"])).json()
    heat = plan["heatmap_weather"]
    response = api.post(
        "/api/heatmap/",
        {"plan_id": body["plan_id"], "forecasts": relay(heat["requests"])},
        format="json",
    )
    assert response.status_code == 200, response.data
    data = response.json()
    assert data["start_time"] == heat["start_time"]  # hour 0 was fixed when planning
    assert data["hours"] == HEATMAP_HOURS
    assert len(data["risk"]) == HEATMAP_HOURS
    assert all(len(hour) == len(data["points"]) for hour in data["risk"])
    # Cells on the lon -100 corridor see 47 mph with 35,000 lb -> No Travel (4).
    windy = [i for i, (_, lon) in enumerate(data["points"]) if round(lon) == -100]
    assert windy and all(data["risk"][0][i] == 4 for i in windy)


def test_heatmap_rejects_incomplete_relayed_hours(api: APIClient) -> None:
    body = prepare(api)
    plan = assess(api, body["plan_id"], relay(body["weather_requests"])).json()
    forecasts = relay(plan["heatmap_weather"]["requests"], max_hours=10)
    response = api.post(
        "/api/heatmap/", {"plan_id": body["plan_id"], "forecasts": forecasts}, format="json"
    )
    assert response.status_code == 400
    assert "incomplete" in response.json()["detail"]

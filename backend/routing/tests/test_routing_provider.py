import pytest

from routing.geo import LonLat
from routing.services.routing_provider import (
    GeocodingError,
    Location,
    OrsProvider,
    OsrmProvider,
    ProviderRoute,
    RoutingError,
    RoutingProvider,
    get_route_options,
    parse_coordinates,
    vertex_times_from_steps,
)
from routing.tests.conftest import FakeResponse, FakeSession

DALLAS = Location(lat=32.7767, lon=-96.7970, label="Dallas")
DENVER = Location(lat=39.7392, lon=-104.9903, label="Denver")
FORT_WORTH = Location(lat=32.7555, lon=-97.3308, label="Fort Worth")


def route(distance_m: float, duration_s: float = 1000.0) -> ProviderRoute:
    return ProviderRoute(
        coordinates=[DALLAS.lonlat, DENVER.lonlat],
        distance_m=distance_m,
        duration_s=duration_s,
        summary="",
    )


class StubProvider(RoutingProvider):
    name = "stub"

    def __init__(self, direct: list[ProviderRoute], detours: list[ProviderRoute | None]) -> None:
        self.direct = direct
        self.detours = iter(detours)
        self.vias: list[LonLat] = []

    def geocode(self, query: str) -> Location:
        raise NotImplementedError

    def routes(self, origin, destination, via=None):  # type: ignore[no-untyped-def]
        if via is None:
            return self.direct
        self.vias.append(via)
        detour = next(self.detours)
        if detour is None:
            raise RoutingError("unroutable waypoint")
        return [detour]


# ---------------------------------------------------------------- route options / detours


def test_three_provider_routes_need_no_detours() -> None:
    provider = StubProvider([route(1000), route(1100), route(1200)], detours=[])
    routes = get_route_options(provider, DALLAS, DENVER)
    assert [r.distance_m for r in routes] == [1000, 1100, 1200]
    assert provider.vias == []


def test_single_route_is_completed_with_detours() -> None:
    provider = StubProvider([route(1000)], detours=[route(1200, 1300), route(1300, 1400)])
    routes = get_route_options(provider, DALLAS, DENVER)

    assert [r.source for r in routes] == ["provider", "detour", "detour"]
    assert len(provider.vias) == 2
    # Waypoints sit on opposite sides of the Dallas-Denver line.
    assert provider.vias[0] != provider.vias[1]


def test_duplicate_and_failed_detours_are_skipped() -> None:
    provider = StubProvider(
        [route(1000)],
        detours=[route(1005, 1004), None, route(1500, 1600), route(2000, 2100)],
    )
    routes = get_route_options(provider, DALLAS, DENVER)
    assert [r.distance_m for r in routes] == [1000, 1500, 2000]


def test_returns_what_it_can_when_detours_run_out() -> None:
    provider = StubProvider([route(1000)], detours=[None, None, None, None])
    assert len(get_route_options(provider, DALLAS, DENVER)) == 1


def test_no_route_at_all_raises() -> None:
    with pytest.raises(RoutingError):
        get_route_options(StubProvider([], detours=[]), DALLAS, DENVER)


# ---------------------------------------------------------------- helpers


def test_parse_coordinates() -> None:
    loc = parse_coordinates(" 32.7767, -96.797 ")
    assert loc is not None and (loc.lat, loc.lon) == (32.7767, -96.797)
    assert parse_coordinates("Dallas, TX") is None
    assert parse_coordinates("95, 10") is None  # latitude out of range


def test_vertex_times_from_steps_distribute_by_distance() -> None:
    coords = [(0.0, 0.0), (0.0, 0.1), (0.0, 0.3), (0.0, 0.4)]
    steps = [
        {"duration": 300, "way_points": [0, 2]},  # 0.1 then 0.2 degrees -> 100 s, 200 s
        {"duration": 50, "way_points": [2, 3]},
        {"duration": 0, "way_points": [3, 3]},  # ORS "arrive" step
    ]
    assert vertex_times_from_steps(coords, steps) == pytest.approx([0, 100, 300, 350])


# ---------------------------------------------------------------- ORS


def ors_feature(distance: float = 50_000, duration: float = 3000) -> dict:
    return {
        "geometry": {"coordinates": [[-96.79, 32.77], [-97.0, 32.76], [-97.33, 32.75]]},
        "properties": {
            "summary": {"distance": distance, "duration": duration},
            "segments": [
                {
                    "steps": [
                        {"distance": 10_000, "duration": 600, "name": "I 30", "way_points": [0, 1]},
                        {
                            "distance": 40_000,
                            "duration": 2400,
                            "name": "I 30",
                            "way_points": [1, 2],
                        },
                    ]
                }
            ],
        },
    }


def test_ors_requests_alternatives_for_short_trips() -> None:
    session = FakeSession(
        lambda m, u, k: FakeResponse({"features": [ors_feature(), ors_feature(60_000, 3500)]})
    )
    routes = OrsProvider("key", session=session).routes(DALLAS, FORT_WORTH)

    method, url, kwargs = session.calls[0]
    assert url.endswith("/v2/directions/driving-hgv/geojson")
    assert kwargs["headers"]["Authorization"] == "key"
    assert kwargs["json"]["alternative_routes"]["target_count"] == 3
    assert len(routes) == 2
    assert routes[0].summary == "I 30"
    assert routes[0].vertex_times_s == pytest.approx([0, 600, 3000])


def test_ors_skips_alternatives_for_long_trips() -> None:
    session = FakeSession(lambda m, u, k: FakeResponse({"features": [ors_feature()]}))
    OrsProvider("key", session=session).routes(DALLAS, DENVER)
    assert "alternative_routes" not in session.calls[0][2]["json"]


def test_ors_retries_without_alternatives_when_rejected() -> None:
    def handler(method, url, kwargs):  # type: ignore[no-untyped-def]
        if "alternative_routes" in kwargs["json"]:
            return FakeResponse({"error": {"code": 2004}}, status_code=400)
        return FakeResponse({"features": [ors_feature()]})

    session = FakeSession(handler)
    routes = OrsProvider("key", session=session).routes(DALLAS, FORT_WORTH)
    assert len(session.calls) == 2
    assert len(routes) == 1


def test_ors_geocode_and_not_found() -> None:
    found = {
        "features": [
            {
                "geometry": {"coordinates": [-96.79, 32.77]},
                "properties": {"label": "Dallas, TX, USA"},
            }
        ]
    }
    provider = OrsProvider("key", session=FakeSession(lambda *a: FakeResponse(found)))
    assert provider.resolve("Dallas, TX") == Location(32.77, -96.79, "Dallas, TX, USA")

    empty = OrsProvider("key", session=FakeSession(lambda *a: FakeResponse({"features": []})))
    with pytest.raises(GeocodingError):
        empty.geocode("Nowhere")


def test_ors_requires_api_key() -> None:
    with pytest.raises(RoutingError):
        OrsProvider("")


# ---------------------------------------------------------------- OSRM / Nominatim


def osrm_route(distance: float) -> dict:
    return {
        "distance": distance,
        "duration": 3600,
        "geometry": {"coordinates": [[-96.79, 32.77], [-97.0, 32.9], [-97.3, 33.0]]},
        "legs": [{"summary": "I 35E", "annotation": {"duration": [1000, 2600]}}],
    }


def test_osrm_parses_routes_and_per_vertex_durations() -> None:
    payload = {"code": "Ok", "routes": [osrm_route(80_000), osrm_route(90_000)]}
    session = FakeSession(lambda *a: FakeResponse(payload))
    routes = OsrmProvider("ua", session=session).routes(DALLAS, DENVER)

    _, url, kwargs = session.calls[0]
    assert "/route/v1/driving/-96.797,32.7767;-104.9903,39.7392" in url
    assert kwargs["params"]["alternatives"] == "3"
    assert kwargs["params"]["steps"] == "true"
    assert [r.distance_m for r in routes] == [80_000, 90_000]
    assert routes[0].vertex_times_s == [0, 1000, 3600]
    assert routes[0].summary == "I 35E"


def test_osrm_error_code_raises() -> None:
    session = FakeSession(lambda *a: FakeResponse({"code": "NoRoute", "message": "Impossible"}))
    with pytest.raises(RoutingError, match="Impossible"):
        OsrmProvider("ua", session=session).routes(DALLAS, DENVER)


def test_nominatim_sends_user_agent() -> None:
    session = FakeSession(
        lambda *a: FakeResponse([{"lat": "32.77", "lon": "-96.79", "display_name": "Dallas"}])
    )
    loc = OsrmProvider("my-agent/1.0", session=session).geocode("Dallas")
    assert session.calls[0][2]["headers"]["User-Agent"] == "my-agent/1.0"
    assert (loc.lat, loc.lon) == (32.77, -96.79)


def test_vertex_times_reject_per_segment_way_points() -> None:
    # If step indices restarted at 0 for a second segment, we must not trust them.
    coords = [(0.0, 0.0), (0.0, 0.1), (0.0, 0.2), (0.0, 0.3)]
    steps = [
        {"duration": 100, "way_points": [0, 1]},
        {"duration": 100, "way_points": [0, 2]},
    ]
    assert vertex_times_from_steps(coords, steps) is None


def test_vertex_times_reject_out_of_range_way_points() -> None:
    coords = [(0.0, 0.0), (0.0, 0.1)]
    assert vertex_times_from_steps(coords, [{"duration": 10, "way_points": [0, 5]}]) is None


def test_osrm_summary_dedupes_road_names_across_legs() -> None:
    route = osrm_route(1000)
    route["legs"] = [
        {"summary": "I 35E, US 287", "annotation": {"duration": [1000]}},
        {"summary": "US 287, I 25", "annotation": {"duration": [2600]}},
    ]
    session = FakeSession(lambda *a: FakeResponse({"code": "Ok", "routes": [route]}))
    (parsed,) = OsrmProvider("ua", session=session).routes(DALLAS, DENVER)
    assert parsed.summary == "I 35E, US 287, I 25"

"""Geocoding + route options behind a small provider interface.

Providers:
- OrsProvider: OpenRouteService, profile driving-hgv, ORS geocoding. Needs ORS_API_KEY.
  The hosted ORS API caps "Distance (alternative & round trip)" at 100 km and "Alternative route
  count" at 3 (https://giscience.github.io/openrouteservice/hosted-api-restrictions). The docs
  don't say whether that is road or straight-line distance, so we only ask for alternatives
  under 100 km straight-line and retry without them if ORS rejects the request. Longer trips get
  a single route and the rest are built with detours (see below).
- OsrmProvider: public OSRM demo server (car profile; no truck restrictions) with
  alternatives=3, and Nominatim for geocoding. No key needed.

If a provider returns fewer than 3 routes, `get_route_options` forces extra alternatives by
routing through a waypoint pushed sideways from the origin-destination midpoint.
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import requests
from django.conf import settings

from routing.geo import METERS_PER_MILE, LonLat, cumulative_miles, haversine_mi, offset_midpoint

ROUTE_OPTIONS = 3
ORS_ALTERNATIVES_MAX_MILES = 100_000 / METERS_PER_MILE  # hosted ORS limit for alternatives
DETOUR_OFFSETS = (0.15, -0.15, 0.30, -0.30)  # fraction of the straight-line distance
SIMILARITY_TOLERANCE = 0.01  # routes within 1% in distance AND duration count as duplicates


class RoutingError(Exception):
    """The routing/geocoding service failed or returned something unusable."""


class GeocodingError(RoutingError):
    """The user's place could not be found."""


@dataclass(frozen=True)
class Location:
    lat: float
    lon: float
    label: str

    @property
    def lonlat(self) -> LonLat:
        return (self.lon, self.lat)


@dataclass(frozen=True)
class ProviderRoute:
    coordinates: list[LonLat]
    distance_m: float
    duration_s: float
    summary: str  # main roads, e.g. "I 35, US 287"
    vertex_times_s: list[float] | None = None  # cumulative seconds at each coordinate
    source: str = "provider"  # "provider" or "detour"


# --------------------------------------------------------------------------- helpers

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_coordinates(query: str) -> Location | None:
    """Accept "lat,lon" input directly so callers can skip geocoding."""
    match = _COORD_RE.match(query)
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return Location(lat=lat, lon=lon, label=f"{lat:.5f}, {lon:.5f}")


def _json_or_raise(response: requests.Response, service: str) -> Any:
    if not response.ok:
        raise RoutingError(f"{service} returned HTTP {response.status_code}: {response.text[:300]}")
    try:
        return response.json()
    except ValueError as exc:
        raise RoutingError(f"{service} returned invalid JSON.") from exc


def _are_similar(a: ProviderRoute, b: ProviderRoute) -> bool:
    def close(x: float, y: float) -> bool:
        return abs(x - y) <= SIMILARITY_TOLERANCE * max(x, y, 1.0)

    return close(a.distance_m, b.distance_m) and close(a.duration_s, b.duration_s)


def vertex_times_from_steps(coords: Sequence[LonLat], steps: Sequence[dict]) -> list[float] | None:
    """Spread each step's duration over its vertices by distance; returns cumulative seconds.

    `steps` are ORS-style dicts with `duration` and `way_points` ([first, last] vertex index).
    """
    if not _way_points_are_global(steps, len(coords)):
        return None  # can't map steps onto the geometry; caller falls back to distance-based ETA
    increments = [0.0] * len(coords)
    cum = cumulative_miles(coords)
    for step in steps:
        first, last = step["way_points"]
        span = cum[last] - cum[first]
        for i in range(first + 1, last + 1):
            share = (cum[i] - cum[i - 1]) / span if span > 0 else 1 / (last - first)
            increments[i] += step["duration"] * share
    if sum(increments) <= 0:
        return None
    times, total = [], 0.0
    for inc in increments:
        total += inc
        times.append(total)
    return times


def _way_points_are_global(steps: Sequence[dict], n_coords: int) -> bool:
    """Step way_points must be ordered, in range and contiguous across the whole geometry.

    ORS documents route-level way_points as geometry indices but not the step-level ones, so we
    check instead of assuming (per-segment indices would restart at 0 and fail this check).
    """
    previous_last = 0
    for step in steps:
        first, last = step["way_points"]
        if first != previous_last or last < first or last >= n_coords:
            return False
        previous_last = last
    return True


def _top_road_names(steps: Sequence[dict], limit: int = 2) -> str:
    distance_by_name: dict[str, float] = {}
    for step in steps:
        name = (step.get("name") or "").strip()
        if name and name != "-":
            distance_by_name[name] = distance_by_name.get(name, 0.0) + step.get("distance", 0.0)
    top = sorted(distance_by_name, key=distance_by_name.__getitem__, reverse=True)[:limit]
    return ", ".join(top)


# --------------------------------------------------------------------------- providers


class RoutingProvider(ABC):
    name: str

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.timeout = settings.HTTP_TIMEOUT_SECONDS

    @abstractmethod
    def geocode(self, query: str) -> Location: ...

    @abstractmethod
    def routes(
        self, origin: Location, destination: Location, via: LonLat | None = None
    ) -> list[ProviderRoute]:
        """Routes origin -> destination. With `via`, a single route through that point."""

    def resolve(self, query: str) -> Location:
        return parse_coordinates(query) or self.geocode(query)

    def _http(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        try:
            return self.session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise RoutingError(f"{self.name} request failed: {exc}") from exc


class OrsProvider(RoutingProvider):
    name = "ors"
    BASE_URL = "https://api.openrouteservice.org"

    def __init__(self, api_key: str, session: requests.Session | None = None) -> None:
        super().__init__(session)
        if not api_key:
            raise RoutingError("ORS_API_KEY is not configured.")
        self.api_key = api_key

    def geocode(self, query: str) -> Location:
        response = self._http(
            "GET",
            f"{self.BASE_URL}/geocode/search",
            params={"api_key": self.api_key, "text": query, "size": 1},
        )
        features = _json_or_raise(response, "ORS geocode").get("features") or []
        if not features:
            raise GeocodingError(f"Could not find a location for '{query}'.")
        lon, lat = features[0]["geometry"]["coordinates"][:2]
        label = features[0].get("properties", {}).get("label") or query
        return Location(lat=lat, lon=lon, label=label)

    def routes(
        self, origin: Location, destination: Location, via: LonLat | None = None
    ) -> list[ProviderRoute]:
        coordinates = [origin.lonlat, *([via] if via else []), destination.lonlat]
        body: dict[str, Any] = {"coordinates": [list(c) for c in coordinates]}
        straight_miles = haversine_mi(origin.lonlat, destination.lonlat)
        if via is None and straight_miles < ORS_ALTERNATIVES_MAX_MILES:
            body["alternative_routes"] = {
                "target_count": ROUTE_OPTIONS,
                "weight_factor": 1.6,
                "share_factor": 0.6,
            }
        response = self._post_directions(body)
        if not response.ok and "alternative_routes" in body:
            # Real road distance can exceed the limit even when the straight line doesn't.
            body.pop("alternative_routes")
            response = self._post_directions(body)
        data = _json_or_raise(response, "ORS directions")
        return [self._parse_feature(f) for f in data.get("features", [])]

    def _post_directions(self, body: dict[str, Any]) -> requests.Response:
        return self._http(
            "POST",
            f"{self.BASE_URL}/v2/directions/driving-hgv/geojson",
            json=body,
            headers={"Authorization": self.api_key, "Content-Type": "application/json"},
        )

    @staticmethod
    def _parse_feature(feature: dict) -> ProviderRoute:
        coords = [(c[0], c[1]) for c in feature["geometry"]["coordinates"]]
        props = feature.get("properties", {})
        summary = props.get("summary", {})
        steps = [step for seg in props.get("segments", []) for step in seg.get("steps", [])]
        return ProviderRoute(
            coordinates=coords,
            distance_m=float(summary.get("distance", 0.0)),
            duration_s=float(summary.get("duration", 0.0)),
            summary=_top_road_names(steps),
            vertex_times_s=vertex_times_from_steps(coords, steps) if steps else None,
        )


class OsrmProvider(RoutingProvider):
    name = "osrm"
    BASE_URL = "https://router.project-osrm.org"
    NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

    def __init__(self, user_agent: str, session: requests.Session | None = None) -> None:
        super().__init__(session)
        self.user_agent = user_agent

    def geocode(self, query: str) -> Location:
        response = self._http(
            "GET",
            self.NOMINATIM_URL,
            params={"q": query, "format": "jsonv2", "limit": 1},
            headers={"User-Agent": self.user_agent},
        )
        results = _json_or_raise(response, "Nominatim")
        if not results:
            raise GeocodingError(f"Could not find a location for '{query}'.")
        first = results[0]
        return Location(
            lat=float(first["lat"]), lon=float(first["lon"]), label=first.get("display_name", query)
        )

    def routes(
        self, origin: Location, destination: Location, via: LonLat | None = None
    ) -> list[ProviderRoute]:
        points = [origin.lonlat, *([via] if via else []), destination.lonlat]
        path = ";".join(f"{lon},{lat}" for lon, lat in points)
        response = self._http(
            "GET",
            f"{self.BASE_URL}/route/v1/driving/{path}",
            params={
                "alternatives": "false" if via else str(ROUTE_OPTIONS),
                "overview": "full",
                "geometries": "geojson",
                "annotations": "duration",
                "steps": "true",  # OSRM only fills leg `summary` (road names) with steps
            },
        )
        data = _json_or_raise(response, "OSRM")
        if data.get("code") != "Ok":
            raise RoutingError(f"OSRM could not route: {data.get('message', data.get('code'))}")
        return [self._parse_route(r) for r in data.get("routes", [])]

    @staticmethod
    def _parse_route(route: dict) -> ProviderRoute:
        coords = [(c[0], c[1]) for c in route["geometry"]["coordinates"]]
        legs = route.get("legs", [])
        durations = [d for leg in legs for d in leg.get("annotation", {}).get("duration", [])]
        vertex_times: list[float] | None = None
        if len(durations) == len(coords) - 1:
            vertex_times = [0.0]
            for d in durations:
                vertex_times.append(vertex_times[-1] + d)
        names = [n.strip() for leg in legs for n in leg.get("summary", "").split(",") if n.strip()]
        summary = ", ".join(dict.fromkeys(names))  # dedupe, keep order (detours have 2 legs)
        return ProviderRoute(
            coordinates=coords,
            distance_m=float(route["distance"]),
            duration_s=float(route["duration"]),
            summary=summary,
            vertex_times_s=vertex_times,
        )


# --------------------------------------------------------------------------- public API


def get_provider() -> RoutingProvider:
    if settings.ROUTING_PROVIDER == "ors":
        return OrsProvider(settings.ORS_API_KEY)
    if settings.ROUTING_PROVIDER == "osrm":
        return OsrmProvider(settings.NOMINATIM_USER_AGENT)
    raise RoutingError(f"Unknown ROUTING_PROVIDER '{settings.ROUTING_PROVIDER}'.")


def get_route_options(
    provider: RoutingProvider, origin: Location, destination: Location, count: int = ROUTE_OPTIONS
) -> list[ProviderRoute]:
    """Up to `count` distinct routes: the provider's own, then forced detours if needed."""
    routes: list[ProviderRoute] = []
    for route in provider.routes(origin, destination):
        if not any(_are_similar(route, r) for r in routes):
            routes.append(route)
    if not routes:
        raise RoutingError("No route found between origin and destination.")

    for fraction in DETOUR_OFFSETS:
        if len(routes) >= count:
            break
        via = offset_midpoint(origin.lonlat, destination.lonlat, fraction)
        try:
            candidates = provider.routes(origin, destination, via=via)
        except RoutingError:
            continue  # e.g. the waypoint fell in the sea; try the next offset
        for route in candidates[:1]:
            if not any(_are_similar(route, r) for r in routes):
                routes.append(replace(route, source="detour"))
    return routes[:count]


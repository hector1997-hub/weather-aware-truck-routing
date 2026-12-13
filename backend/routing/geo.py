"""Small geometry helpers. Coordinates are (lon, lat) tuples, matching GeoJSON order."""

import math
from collections.abc import Sequence
from itertools import pairwise

LonLat = tuple[float, float]

EARTH_RADIUS_MI = 3958.7613
METERS_PER_MILE = 1609.344


def haversine_mi(a: LonLat, b: LonLat) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def cumulative_miles(coords: Sequence[LonLat]) -> list[float]:
    """Cumulative haversine distance (miles) at every vertex; first element is 0."""
    totals = [0.0]
    for prev, curr in pairwise(coords):
        totals.append(totals[-1] + haversine_mi(prev, curr))
    return totals


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def interpolate(a: LonLat, b: LonLat, t: float) -> LonLat:
    """Linear interpolation between two close vertices (fine at route-vertex spacing)."""
    return (lerp(a[0], b[0], t), lerp(a[1], b[1], t))


def offset_midpoint(a: LonLat, b: LonLat, fraction: float) -> LonLat:
    """Midpoint of a-b pushed perpendicular to the a-b line by `fraction` of its length.

    Uses a local equirectangular projection, which is accurate enough to pick a detour waypoint.
    """
    kx = math.cos(math.radians((a[1] + b[1]) / 2))
    dx, dy = (b[0] - a[0]) * kx, b[1] - a[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return a
    mid_lon, mid_lat = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    px, py = -dy / length, dx / length  # unit perpendicular (left of travel direction)
    return (mid_lon + px * fraction * length / kx, mid_lat + py * fraction * length)

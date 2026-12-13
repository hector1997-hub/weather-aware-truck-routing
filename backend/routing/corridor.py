"""Grid of weather sample points inside a corridor around the route options.

Points lie on a roughly uniform grid (same spacing in km north-south and east-west) and are kept
only if they are within `radius_km` of some route. The spacing grows until the grid fits in
`max_points`, so short trips get a dense grid and long trips a coarser one.
"""

import math
from collections import defaultdict
from collections.abc import Iterator, Sequence
from itertools import pairwise

from routing.geo import LonLat, haversine_mi

KM_PER_DEG_LAT = 111.32
KM_PER_MILE = 1.609344
CORRIDOR_RADIUS_KM = 40.0
MAX_POINTS = 300
MIN_SPACING_KM = 8.0
SPACING_GROWTH = 1.12

Bucket = tuple[int, int]


def _haversine_km(a: LonLat, b: LonLat) -> float:
    return haversine_mi(a, b) * KM_PER_MILE


def densify(coords: Sequence[LonLat], step_km: float) -> list[LonLat]:
    """A point every `step_km` along the polyline (by arc length), plus both ends."""
    samples = [coords[0]]
    to_next = step_km
    for a, b in pairwise(coords):
        length = _haversine_km(a, b)
        pos = 0.0
        while length - pos >= to_next:
            pos += to_next
            t = pos / length
            samples.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            to_next = step_km
        to_next -= length - pos
    if samples[-1] != coords[-1]:
        samples.append(coords[-1])
    return samples


class _RouteIndex:
    """Route samples bucketed on a planar grid so each lookup only checks nearby samples."""

    def __init__(self, samples: Sequence[LonLat], radius_km: float, lat0: float) -> None:
        self.radius_km = radius_km
        self.kx = KM_PER_DEG_LAT * math.cos(math.radians(lat0))
        # Generous cells: the single-latitude projection distorts east-west distances a little.
        self.cell_km = radius_km * 1.3
        self.buckets: dict[Bucket, list[LonLat]] = defaultdict(list)
        for p in samples:
            self.buckets[self._bucket(p)].append(p)

    def _bucket(self, p: LonLat) -> Bucket:
        return (
            math.floor(p[0] * self.kx / self.cell_km),
            math.floor(p[1] * KM_PER_DEG_LAT / self.cell_km),
        )

    def is_near(self, p: LonLat) -> bool:
        bx, by = self._bucket(p)
        return any(
            _haversine_km(p, s) <= self.radius_km
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for s in self.buckets.get((bx + dx, by + dy), ())
        )


def _grid(
    west: float, south: float, east: float, north: float, spacing_km: float
) -> Iterator[LonLat]:
    dlat = spacing_km / KM_PER_DEG_LAT
    lat = south
    while lat <= north:
        dlon = spacing_km / (KM_PER_DEG_LAT * max(math.cos(math.radians(lat)), 0.01))
        lon = west
        while lon <= east:
            yield (lon, lat)
            lon += dlon
        lat += dlat


def corridor_grid(
    routes: Sequence[Sequence[LonLat]],
    radius_km: float = CORRIDOR_RADIUS_KM,
    max_points: int = MAX_POINTS,
) -> tuple[list[LonLat], float]:
    """Grid points (lon, lat), rounded to 2 decimals, within `radius_km` of any route.

    Returns the points and the spacing (km) that was used.
    """
    samples = [p for route in routes for p in densify(route, step_km=radius_km / 4)]
    if not samples:
        return [], 0.0
    lats = [p[1] for p in samples]
    lons = [p[0] for p in samples]
    lat0 = sum(lats) / len(lats)
    index = _RouteIndex(samples, radius_km, lat0)

    pad_lat = radius_km / KM_PER_DEG_LAT
    pad_lon = radius_km / (KM_PER_DEG_LAT * math.cos(math.radians(max(map(abs, lats)))))
    bounds = (min(lons) - pad_lon, min(lats) - pad_lat, max(lons) + pad_lon, max(lats) + pad_lat)

    # First guess: corridor area ~ 2r x longest route; then grow until the grid fits.
    longest_km = max(sum(_haversine_km(a, b) for a, b in pairwise(r)) for r in routes)
    spacing = max(
        MIN_SPACING_KM, math.sqrt(2 * radius_km * max(longest_km, radius_km) / max_points)
    )
    while True:
        points = list(
            dict.fromkeys(
                (round(lon, 2), round(lat, 2))
                for lon, lat in _grid(*bounds, spacing)
                if index.is_near((lon, lat))
            )
        )
        if len(points) <= max_points:
            return points, spacing
        spacing *= SPACING_GROWTH

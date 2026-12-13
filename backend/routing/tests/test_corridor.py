from itertools import pairwise

import pytest

from routing.corridor import corridor_grid, densify
from routing.geo import haversine_mi

KM_PER_MILE = 1.609344


def km(a, b) -> float:  # type: ignore[no-untyped-def]
    return haversine_mi(a, b) * KM_PER_MILE


DALLAS_DENVER = [(-96.80, 32.78), (-101.83, 35.22), (-104.99, 39.74)]
DALLAS_FORT_WORTH = [(-96.80, 32.78), (-97.33, 32.75)]


def test_densify_splits_long_segments_and_keeps_ends() -> None:
    samples = densify(DALLAS_DENVER, step_km=10)
    assert samples[0] == DALLAS_DENVER[0]
    assert samples[-1] == DALLAS_DENVER[-1]
    assert max(km(a, b) for a, b in pairwise(samples)) <= 10.5


def test_every_point_is_inside_the_corridor() -> None:
    points, _ = corridor_grid([DALLAS_DENVER], radius_km=40)
    route = densify(DALLAS_DENVER, step_km=1)
    # Rounding to 2 decimals moves a point by at most ~0.8 km.
    assert all(min(km(p, s) for s in route) <= 41 for p in points)


def test_long_trip_respects_max_points_and_spaces_out() -> None:
    points, spacing = corridor_grid([DALLAS_DENVER], max_points=300)
    assert 150 <= len(points) <= 300
    assert spacing > 8


def test_short_trip_uses_minimum_spacing() -> None:
    points, spacing = corridor_grid([DALLAS_FORT_WORTH])
    assert spacing == pytest.approx(8.0)
    assert 0 < len(points) <= 300


def test_overlapping_routes_do_not_duplicate_points() -> None:
    one, _ = corridor_grid([DALLAS_DENVER])
    three, _ = corridor_grid([DALLAS_DENVER, DALLAS_DENVER, DALLAS_DENVER])
    assert len(three) == len(set(three)) == len(one)


def test_points_are_rounded_for_cache_friendly_weather_keys() -> None:
    points, _ = corridor_grid([DALLAS_FORT_WORTH])
    assert all(round(lon, 2) == lon and round(lat, 2) == lat for lon, lat in points)

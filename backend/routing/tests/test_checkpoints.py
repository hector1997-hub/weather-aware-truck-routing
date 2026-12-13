import math
from datetime import UTC, datetime, timedelta

import pytest

from routing.checkpoints import build_checkpoints, checkpoint_miles
from routing.geo import EARTH_RADIUS_MI, haversine_mi

MILES_PER_DEGREE_LAT = 2 * math.pi * EARTH_RADIUS_MI / 360
DEPARTURE = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)


def north_line(total_miles: float, vertices: int = 11) -> list[tuple[float, float]]:
    """Straight line along the prime meridian, `total_miles` long, evenly split."""
    end_lat = total_miles / MILES_PER_DEGREE_LAT
    return [(0.0, end_lat * i / (vertices - 1)) for i in range(vertices)]


def test_line_helper_has_expected_length() -> None:
    line = north_line(100)
    assert haversine_mi(line[0], line[-1]) == pytest.approx(100, abs=1e-6)


def test_checkpoint_miles_exact_multiple() -> None:
    assert checkpoint_miles(100, 25) == [25, 50, 75, 100]


def test_checkpoint_miles_with_remainder() -> None:
    assert checkpoint_miles(110, 25) == [25, 50, 75, 100, 110]


def test_checkpoint_miles_route_shorter_than_interval() -> None:
    assert checkpoint_miles(8, 10) == [8]


def test_100_mile_line_every_25_miles_proportional_eta() -> None:
    cps = build_checkpoints(north_line(100), 25, DEPARTURE, total_duration_s=4 * 3600)

    assert [round(cp.mile, 6) for cp in cps] == [25, 50, 75, 100]
    assert [round(cp.segment_miles, 6) for cp in cps] == [25, 25, 25, 25]
    assert [cp.eta for cp in cps] == [DEPARTURE + timedelta(hours=h) for h in (1, 2, 3, 4)]
    # Positions are where the miles say they are.
    for cp in cps:
        assert cp.lon == pytest.approx(0)
        assert cp.lat * MILES_PER_DEGREE_LAT == pytest.approx(cp.mile, abs=1e-6)


def test_last_tramo_shorter_than_interval() -> None:
    cps = build_checkpoints(north_line(110), 25, DEPARTURE, total_duration_s=11 * 3600)

    assert len(cps) == 5
    assert cps[-1].mile == pytest.approx(110)
    assert cps[-1].segment_miles == pytest.approx(10)
    assert sum(cp.segment_miles for cp in cps) == pytest.approx(110)
    assert cps[-1].eta == DEPARTURE + timedelta(hours=11)


def test_interval_10_on_100_miles_gives_10_checkpoints() -> None:
    cps = build_checkpoints(north_line(100), 10, DEPARTURE, total_duration_s=3600)
    assert len(cps) == 10


def test_eta_uses_provider_vertex_times() -> None:
    # Two 50-mile halves: the first takes 1 h, the second (slow, e.g. mountains) 3 h.
    coords = north_line(100, vertices=3)
    cps = build_checkpoints(
        coords, 25, DEPARTURE, total_duration_s=4 * 3600, vertex_times_s=[0, 3600, 4 * 3600]
    )
    hours = [(cp.eta - DEPARTURE).total_seconds() / 3600 for cp in cps]
    assert hours == pytest.approx([0.5, 1.0, 2.5, 4.0])


def test_vertex_times_are_rescaled_to_route_duration() -> None:
    coords = north_line(100, vertices=3)
    cps = build_checkpoints(coords, 50, DEPARTURE, 2 * 3600, vertex_times_s=[0, 1800, 3600])
    assert cps[-1].eta == DEPARTURE + timedelta(hours=2)


def test_rejects_degenerate_routes() -> None:
    with pytest.raises(ValueError):
        build_checkpoints([(0, 0)], 10, DEPARTURE, 100)
    with pytest.raises(ValueError):
        build_checkpoints([(0, 0), (0, 0)], 10, DEPARTURE, 100)

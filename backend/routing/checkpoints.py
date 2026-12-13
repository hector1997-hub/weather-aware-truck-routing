"""Place weather checkpoints every N miles along a route and estimate when the truck gets there.

Convention: checkpoints sit at N, 2N, 3N ... miles and at the destination (the last tramo may be
shorter). Each checkpoint represents the tramo that ends at it (`segment_miles`), so the
miles of a route add up exactly to the sum of `segment_miles`.
"""

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from routing.geo import LonLat, cumulative_miles, interpolate, lerp

# Don't add a destination checkpoint this close to the previous one (avoids a ~0-mile tramo).
_MIN_LAST_TRAMO_MI = 0.01


@dataclass(frozen=True)
class Checkpoint:
    index: int
    lon: float
    lat: float
    mile: float  # cumulative miles from the origin
    segment_miles: float  # length of the tramo this checkpoint represents
    eta: datetime


def checkpoint_miles(total_miles: float, interval_miles: float) -> list[float]:
    """Mile markers for the checkpoints: interval multiples, then the destination."""
    marks: list[float] = []
    mark = interval_miles
    while mark < total_miles - _MIN_LAST_TRAMO_MI:
        marks.append(mark)
        mark += interval_miles
    marks.append(total_miles)
    return marks


def _elapsed_seconds(
    mile: float,
    segment: int,
    t: float,
    total_miles: float,
    total_duration_s: float,
    vertex_times_s: Sequence[float] | None,
) -> float:
    if vertex_times_s is None or vertex_times_s[-1] <= 0:
        return total_duration_s * mile / total_miles
    # Per-vertex times from the provider, rescaled so the arrival matches the route duration.
    scale = total_duration_s / vertex_times_s[-1]
    return lerp(vertex_times_s[segment], vertex_times_s[segment + 1], t) * scale


def build_checkpoints(
    coords: Sequence[LonLat],
    interval_miles: float,
    departure: datetime,
    total_duration_s: float,
    vertex_times_s: Sequence[float] | None = None,
) -> list[Checkpoint]:
    """Walk the polyline by cumulative haversine distance and drop a checkpoint every interval.

    `vertex_times_s` (optional) holds the provider's cumulative travel time at each vertex; when
    absent, the ETA is proportional to distance.
    """
    if len(coords) < 2:
        raise ValueError("A route needs at least two coordinates.")
    if vertex_times_s is not None and len(vertex_times_s) != len(coords):
        raise ValueError("vertex_times_s must have one entry per coordinate.")
    cum = cumulative_miles(coords)
    total = cum[-1]
    if total <= 0:
        raise ValueError("Route has zero length.")

    checkpoints: list[Checkpoint] = []
    previous_mile = 0.0
    for index, mile in enumerate(checkpoint_miles(total, interval_miles)):
        segment = min(bisect_right(cum, mile) - 1, len(cum) - 2)
        seg_len = cum[segment + 1] - cum[segment]
        t = (mile - cum[segment]) / seg_len if seg_len > 0 else 0.0
        lon, lat = interpolate(coords[segment], coords[segment + 1], t)
        elapsed = _elapsed_seconds(mile, segment, t, total, total_duration_s, vertex_times_s)
        checkpoints.append(
            Checkpoint(
                index=index,
                lon=lon,
                lat=lat,
                mile=mile,
                segment_miles=mile - previous_mile,
                eta=departure + timedelta(seconds=round(elapsed)),
            )
        )
        previous_mile = mile
    return checkpoints

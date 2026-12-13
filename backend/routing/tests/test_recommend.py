import pytest

from routing.recommend import rank_routes, recommended_route_id, summarize_route
from routing.risk import RiskLevel

L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


def ids(ranked) -> list[str]:
    return [s.route_id for s in ranked]


def test_summary_miles_average_and_max() -> None:
    summary = summarize_route("a", [(25, L), (25, M), (40, H), (10, S)], duration_s=3600)

    assert summary.miles_by_level == {L: 25, M: 25, H: 40, S: 10, N: 0}
    # (0*25 + 1*25 + 2*40 + 3*10) / 100
    assert summary.average_risk == pytest.approx(1.35)
    assert summary.max_level == S
    assert not summary.has_no_travel


def test_average_is_weighted_by_miles_not_by_checkpoint_count() -> None:
    # One long High tramo and one short Low tramo: the simple mean would be 1.0.
    summary = summarize_route("a", [(90, H), (10, L)], duration_s=0)
    assert summary.average_risk == pytest.approx(1.8)


def test_fewer_severe_miles_wins_first() -> None:
    a = summarize_route("a", [(10, S), (90, L)], duration_s=100)
    b = summarize_route("b", [(5, S), (95, H)], duration_s=999)  # worse on everything else
    assert ids(rank_routes([a, b])) == ["b", "a"]


def test_fewer_high_miles_breaks_severe_tie() -> None:
    a = summarize_route("a", [(30, H), (70, L)], duration_s=100)
    b = summarize_route("b", [(20, H), (80, M)], duration_s=999)
    assert ids(rank_routes([a, b])) == ["b", "a"]


def test_lower_average_risk_breaks_high_tie() -> None:
    a = summarize_route("a", [(20, H), (80, M)], duration_s=100)
    b = summarize_route("b", [(20, H), (80, L)], duration_s=999)
    assert ids(rank_routes([a, b])) == ["b", "a"]


def test_shorter_time_breaks_full_risk_tie() -> None:
    a = summarize_route("a", [(100, M)], duration_s=5000)
    b = summarize_route("b", [(100, M)], duration_s=4000)
    assert ids(rank_routes([a, b])) == ["b", "a"]


def test_no_travel_route_goes_last_even_if_otherwise_better() -> None:
    a = summarize_route("a", [(1, N), (99, L)], duration_s=100)
    b = summarize_route("b", [(50, S), (50, H)], duration_s=999)
    ranked = rank_routes([a, b])

    assert ids(ranked) == ["b", "a"]
    assert ranked[1].has_no_travel
    assert recommended_route_id(ranked) == "b"


def test_no_recommendation_when_every_route_has_no_travel() -> None:
    a = summarize_route("a", [(1, N), (99, L)], duration_s=100)
    b = summarize_route("b", [(5, N), (95, L)], duration_s=50)
    assert recommended_route_id(rank_routes([a, b])) is None


def test_float_noise_does_not_decide_ties() -> None:
    a = summarize_route("a", [(0.1, S), (0.2, S)], duration_s=200)  # 0.30000000000000004
    b = summarize_route("b", [(0.3, S)], duration_s=100)
    assert ids(rank_routes([a, b])) == ["b", "a"]

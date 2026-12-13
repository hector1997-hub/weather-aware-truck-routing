"""Per-route risk summary and ranking.

Ranking order: any No Travel tramo (always last) -> fewer Severe miles -> fewer High miles ->
lower mile-weighted average risk -> shorter travel time.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from routing.risk import RiskLevel

# Mile and risk values are rounded before comparing so float noise never decides a tie.
_MILES_DECIMALS = 2
_RISK_DECIMALS = 4


@dataclass(frozen=True)
class RouteSummary:
    route_id: str
    miles_by_level: dict[RiskLevel, float]
    average_risk: float  # mile-weighted mean of the numeric levels (0-4)
    max_level: RiskLevel
    duration_s: float

    @property
    def has_no_travel(self) -> bool:
        return self.miles_by_level[RiskLevel.NO_TRAVEL] > 0

    def sort_key(self) -> tuple[bool, float, float, float, float]:
        return (
            self.has_no_travel,
            round(self.miles_by_level[RiskLevel.SEVERE], _MILES_DECIMALS),
            round(self.miles_by_level[RiskLevel.HIGH], _MILES_DECIMALS),
            round(self.average_risk, _RISK_DECIMALS),
            self.duration_s,
        )


def summarize_route(
    route_id: str, tramos: Iterable[tuple[float, RiskLevel]], duration_s: float
) -> RouteSummary:
    """Build a summary from (miles, level) pairs, one per checkpoint tramo."""
    miles_by_level = {level: 0.0 for level in RiskLevel}
    for miles, level in tramos:
        miles_by_level[level] += miles

    total = sum(miles_by_level.values())
    weighted = sum(level * miles for level, miles in miles_by_level.items())
    used = [level for level, miles in miles_by_level.items() if miles > 0]
    return RouteSummary(
        route_id=route_id,
        miles_by_level=miles_by_level,
        average_risk=weighted / total if total > 0 else 0.0,
        max_level=max(used, default=RiskLevel.LOW),
        duration_s=duration_s,
    )


def rank_routes(summaries: Iterable[RouteSummary]) -> list[RouteSummary]:
    """Best route first. Python's sort is stable, so full ties keep provider order."""
    return sorted(summaries, key=RouteSummary.sort_key)


def recommended_route_id(ranked: Sequence[RouteSummary]) -> str | None:
    """The top-ranked route, unless every route has a No Travel tramo."""
    if not ranked or ranked[0].has_no_travel:
        return None
    return ranked[0].route_id

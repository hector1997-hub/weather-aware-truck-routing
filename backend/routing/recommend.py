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


def _miles(value: float) -> str:
    return f"{value:.0f}" if value >= 10 or value == int(value) else f"{value:.1f}"


def _hours(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def _risk(value: float, other: float) -> str:
    """Average risk with 2 decimals, or more when 2 would make two different values look equal."""
    for decimals in range(2, _RISK_DECIMALS + 1):
        if f"{value:.{decimals}f}" != f"{other:.{decimals}f}":
            return f"{value:.{decimals}f}"
    return f"{value:.{_RISK_DECIMALS}f}"


def recommendation_reason(ranked: Sequence[RouteSummary]) -> str | None:
    """Why the top route beats the runner-up: the first ranking criterion that separates them."""
    if not ranked or ranked[0].has_no_travel:
        return None
    best = ranked[0]
    if len(ranked) == 1:
        return "Only route available."
    other = ranked[1]
    if other.has_no_travel:
        return "The other routes have No Travel segments."

    best_key, other_key = best.sort_key(), other.sort_key()
    if best_key[1] != other_key[1]:
        return f"Fewest Severe miles ({_miles(best_key[1])} vs {_miles(other_key[1])} mi)."
    if best_key[2] != other_key[2]:
        return (
            f"Same Severe miles; fewest High miles "
            f"({_miles(best_key[2])} vs {_miles(other_key[2])} mi)."
        )
    if best_key[3] != other_key[3]:
        return (
            "Same Severe and High miles; lowest average risk "
            f"({_risk(best_key[3], other_key[3])} vs {_risk(other_key[3], best_key[3])})."
        )
    if best_key[4] != other_key[4]:
        return (
            f"Same weather risk; fastest ({_hours(best.duration_s)} vs {_hours(other.duration_s)})."
        )
    return "Tied with the next route on risk and travel time."


def recommended_route_id(ranked: Sequence[RouteSummary]) -> str | None:
    """The top-ranked route, unless every route has a No Travel tramo."""
    if not ranked or ranked[0].has_no_travel:
        return None
    return ranked[0].route_id

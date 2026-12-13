"""Pure risk-classification rules for a single checkpoint.

Ranges are lower-bound inclusive / upper-bound exclusive. The "No Travel" boundary is
inclusive for wind (>= 55 mph) and strictly greater for rain (> 1.00) and snow (> 3.0),
so exactly 1.00 in/h of rain or 3.0 in/h of snow is still "Severe".
"""

from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}

HEAVY_LOAD_NO_TRAVEL_LB = 30_000  # applies with wind 45-54 mph
HEAVY_LOAD_SEVERE_LB = 40_000  # applies with wind 35-44 mph


def _classify(
    value: float,
    moderate: float,
    high: float,
    severe: float,
    no_travel: float,
    *,
    no_travel_inclusive: bool,
) -> RiskLevel:
    is_no_travel = value >= no_travel if no_travel_inclusive else value > no_travel
    if is_no_travel:
        return RiskLevel.NO_TRAVEL
    if value >= severe:
        return RiskLevel.SEVERE
    if value >= high:
        return RiskLevel.HIGH
    if value >= moderate:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_wind(mph: float) -> RiskLevel:
    return _classify(mph, 25, 35, 45, 55, no_travel_inclusive=True)


def classify_rain(inches_per_hour: float) -> RiskLevel:
    return _classify(inches_per_hour, 0.10, 0.25, 0.50, 1.00, no_travel_inclusive=False)


def classify_snow(inches_per_hour: float) -> RiskLevel:
    return _classify(inches_per_hour, 0.5, 1.0, 2.0, 3.0, no_travel_inclusive=False)


def load_rule_level(wind_mph: float, load_lb: float) -> RiskLevel:
    """Minimum level imposed by the wind + cargo-weight rules (LOW when no rule applies)."""
    if wind_mph >= 55:
        return RiskLevel.NO_TRAVEL
    if 45 <= wind_mph < 55 and load_lb > HEAVY_LOAD_NO_TRAVEL_LB:
        return RiskLevel.NO_TRAVEL
    if 35 <= wind_mph < 45 and load_lb > HEAVY_LOAD_SEVERE_LB:
        return RiskLevel.SEVERE
    return RiskLevel.LOW


@dataclass(frozen=True)
class CheckpointRisk:
    level: RiskLevel
    causes: tuple[str, ...]  # conditions that produced the final level; empty when LOW
    load_rule_applied: bool  # True when the cargo-weight rule raised the level


def assess_checkpoint(
    wind_mph: float, rain_in_per_hr: float, snow_in_per_hr: float, load_lb: float
) -> CheckpointRisk:
    """Worst level among wind/rain/snow, then raised by the load rules if they are stricter."""
    by_condition = {
        "wind": classify_wind(wind_mph),
        "rain": classify_rain(rain_in_per_hr),
        "snow": classify_snow(snow_in_per_hr),
    }
    weather_level = max(by_condition.values())
    load_level = load_rule_level(wind_mph, load_lb)
    level = max(weather_level, load_level)
    if level == RiskLevel.LOW:
        return CheckpointRisk(level, (), False)

    load_rule_applied = load_level > weather_level
    causes = [name for name, lvl in by_condition.items() if lvl == level]
    if load_rule_applied:
        causes.append("wind+load")
    return CheckpointRisk(level, tuple(causes), load_rule_applied)

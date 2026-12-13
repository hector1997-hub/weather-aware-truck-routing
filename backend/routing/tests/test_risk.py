import pytest

from routing.risk import (
    RiskLevel,
    assess_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    load_rule_level,
)

L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


@pytest.mark.parametrize(
    ("mph", "expected"),
    [
        (0, L),
        (24.9, L),
        (25, M),
        (34.9, M),
        (35, H),
        (44.9, H),
        (45, S),
        (54.9, S),
        (55, N),
        (80, N),
    ],
)
def test_wind_boundaries(mph: float, expected: RiskLevel) -> None:
    assert classify_wind(mph) == expected


@pytest.mark.parametrize(
    ("inches", "expected"),
    [
        (0, L),
        (0.09, L),
        (0.10, M),
        (0.24, M),
        (0.25, H),
        (0.49, H),
        (0.50, S),
        (0.99, S),
        (1.00, S),
        (1.01, N),
    ],
)
def test_rain_boundaries(inches: float, expected: RiskLevel) -> None:
    assert classify_rain(inches) == expected


@pytest.mark.parametrize(
    ("inches", "expected"),
    [
        (0, L),
        (0.49, L),
        (0.5, M),
        (0.99, M),
        (1.0, H),
        (1.99, H),
        (2.0, S),
        (2.99, S),
        (3.0, S),
        (3.01, N),
    ],
)
def test_snow_boundaries(inches: float, expected: RiskLevel) -> None:
    assert classify_snow(inches) == expected


@pytest.mark.parametrize(
    ("mph", "load", "expected"),
    [
        # wind >= 55: No Travel for any load
        (55, 0, N),
        (60, 1_000, N),
        # wind 45-54 and load > 30,000 -> No Travel (30,000 exactly does not apply)
        (45, 30_001, N),
        (54.9, 45_000, N),
        (45, 30_000, L),
        (50, 20_000, L),
        # wind 35-44 and load > 40,000 -> Severe (40,000 exactly does not apply)
        (35, 40_001, S),
        (44.9, 80_000, S),
        (40, 40_000, L),
        # below 35 mph no load rule applies
        (34.9, 80_000, L),
    ],
)
def test_load_rules(mph: float, load: float, expected: RiskLevel) -> None:
    assert load_rule_level(mph, load) == expected


def test_checkpoint_takes_worst_condition() -> None:
    risk = assess_checkpoint(wind_mph=10, rain_in_per_hr=0.3, snow_in_per_hr=0.6, load_lb=10_000)
    assert risk.level == H
    assert risk.causes == ("rain",)
    assert not risk.load_rule_applied


def test_checkpoint_all_low_has_no_causes() -> None:
    risk = assess_checkpoint(5, 0, 0, 80_000)
    assert risk.level == L
    assert risk.causes == ()


def test_load_rule_raises_level_above_weather() -> None:
    # 47 mph wind alone is Severe; with 35,000 lb it becomes No Travel.
    risk = assess_checkpoint(wind_mph=47, rain_in_per_hr=0, snow_in_per_hr=0, load_lb=35_000)
    assert risk.level == N
    assert risk.causes == ("wind+load",)
    assert risk.load_rule_applied


def test_load_rule_does_not_lower_worse_weather() -> None:
    # 40 mph + 45,000 lb -> Severe by load rule, but rain is already No Travel.
    risk = assess_checkpoint(wind_mph=40, rain_in_per_hr=1.5, snow_in_per_hr=0, load_lb=45_000)
    assert risk.level == N
    assert risk.causes == ("rain",)
    assert not risk.load_rule_applied


def test_ties_report_every_cause() -> None:
    risk = assess_checkpoint(wind_mph=36, rain_in_per_hr=0.3, snow_in_per_hr=0, load_lb=0)
    assert risk.level == H
    assert risk.causes == ("wind", "rain")

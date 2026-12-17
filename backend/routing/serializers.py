from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

FORECAST_WINDOW = timedelta(hours=48)
MAX_RELAYED_FORECASTS = 400  # heatmap corridor (<= 300 points) or checkpoints, with headroom
PAST_TOLERANCE = timedelta(minutes=15)  # allow "now" sent a few minutes late
INTERVAL_CHOICES = (10, 25, 50)


class AwareDateTimeField(serializers.DateTimeField):
    """ISO 8601 datetime that must carry a timezone (DRF would silently assume server time)."""

    def to_internal_value(self, value):  # type: ignore[no-untyped-def]
        parsed = parse_datetime(value) if isinstance(value, str) else None
        if parsed is not None and parsed.tzinfo is None:
            raise serializers.ValidationError(
                "Include a timezone offset, e.g. 2026-12-14T08:00:00-06:00 or ...Z."
            )
        return super().to_internal_value(value)


class PlanRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=200, trim_whitespace=True)
    destination = serializers.CharField(max_length=200, trim_whitespace=True)
    departure_time = AwareDateTimeField()
    load_weight_lb = serializers.FloatField()
    interval_miles = serializers.ChoiceField(
        choices=INTERVAL_CHOICES,
        error_messages={"invalid_choice": "Must be one of 10, 25 or 50 miles."},
    )

    def validate_load_weight_lb(self, value: float) -> float:
        if value <= 0:
            raise serializers.ValidationError("Must be greater than 0 lb.")
        return value

    def validate_departure_time(self, value):  # type: ignore[no-untyped-def]
        now = timezone.now()
        if value < now - PAST_TOLERANCE:
            raise serializers.ValidationError("Departure time cannot be in the past.")
        if value > now + FORECAST_WINDOW:
            raise serializers.ValidationError(
                "Departure must be within the next 48 hours (forecast limit)."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["origin"].casefold() == attrs["destination"].casefold():
            raise serializers.ValidationError("Origin and destination must be different.")
        return attrs


def plan_id_field() -> serializers.RegexField:
    return serializers.RegexField(r"^[0-9a-f]{32}$", error_messages={"invalid": "Invalid plan id."})


def forecasts_field(required: bool) -> serializers.ListField:
    """Open-Meteo location objects as the browser downloaded them (validated in weather.py)."""
    return serializers.ListField(
        child=serializers.DictField(),
        max_length=MAX_RELAYED_FORECASTS,
        required=required,
        allow_empty=False,
    )


class AssessRequestSerializer(serializers.Serializer):
    plan_id = plan_id_field()
    forecasts = forecasts_field(required=True)


class HeatmapRequestSerializer(serializers.Serializer):
    plan_id = plan_id_field()
    forecasts = forecasts_field(required=False)  # omitted: the server fetches the weather

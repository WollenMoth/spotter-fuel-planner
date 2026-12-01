from decimal import Decimal, InvalidOperation

from rest_framework import serializers

from .errors import PlanError
from .locations import resolve


class LocationField(serializers.Field):
    def get_value(self, dictionary):
        return dictionary.get(self.field_name, "")

    def to_internal_value(self, value):
        try:
            return resolve(value, self.field_name)
        except PlanError as exc:
            raise serializers.ValidationError(str(exc), code=exc.code) from exc


class FuelAmountField(serializers.Field):
    def __init__(self, maximum, **kwargs):
        super().__init__(**kwargs)
        self.maximum = maximum

    def to_internal_value(self, raw):
        try:
            if len(raw) > 20:
                raise ValueError
            value = Decimal(raw)
            if (
                not value.is_finite()
                or not 0 <= value <= self.maximum
                or value.as_tuple().exponent < -8
            ):
                raise ValueError
            return value
        except (InvalidOperation, ValueError):
            raise serializers.ValidationError(
                f"{self.field_name} must be a number from 0 to {self.maximum} with up to eight decimals.",
                code="invalid_fuel_input",
            ) from None


class RouteQuerySerializer(serializers.Serializer):
    start = LocationField()
    finish = LocationField()
    initial_gallons = FuelAmountField(50, default=50)
    initial_price = FuelAmountField(1000, default=None)

    def validate(self, attrs):
        if attrs["start"].coords == attrs["finish"].coords:
            raise serializers.ValidationError(
                "Choose different start and finish locations.",
                code="identical_locations",
            )
        attrs["initial_gallons"] = float(attrs["initial_gallons"])
        return attrs

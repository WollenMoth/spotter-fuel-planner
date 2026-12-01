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


def fuel_amount(raw, field_name, maximum):
    try:
        if len(raw) > 20:
            raise ValueError
        value = Decimal(raw)
        if (
            not value.is_finite()
            or not 0 <= value <= maximum
            or value.as_tuple().exponent < -8
        ):
            raise ValueError
        return value
    except (InvalidOperation, ValueError):
        raise serializers.ValidationError(
            f"{field_name} must be a number from 0 to {maximum} with up to eight decimals.",
            code="invalid_fuel_input",
        ) from None


class RouteQuerySerializer(serializers.Serializer):
    start = LocationField()
    finish = LocationField()
    initial_gallons = serializers.CharField(
        default="50", allow_blank=True, trim_whitespace=False
    )
    initial_price = serializers.CharField(
        default=None, allow_blank=True, trim_whitespace=False
    )

    def validate(self, attrs):
        if attrs["start"].coords == attrs["finish"].coords:
            raise serializers.ValidationError(
                "Choose different start and finish locations.",
                code="identical_locations",
            )
        attrs["initial_gallons"] = float(
            fuel_amount(attrs["initial_gallons"], "initial_gallons", 50)
        )
        if attrs["initial_price"] is not None:
            attrs["initial_price"] = fuel_amount(
                attrs["initial_price"], "initial_price", 1000
            )
        return attrs

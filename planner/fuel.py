from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .errors import PlanError
from .stations import Candidate

MPG = 10
RANGE_MILES = 500
EPSILON = 1e-7


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    gallons: float
    arrival_gallons: float

    @property
    def cost(self):
        return money(Decimal(str(self.gallons)) * self.candidate.station.price)


def money(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def purchases(stops, finish, initial_gallons, capacity_miles=RANGE_MILES):
    """Minimum purchase cost on a fixed distance axis, with divisible gallons."""
    # A monotone stack finds the next equally priced or cheaper station in O(n).
    next_cheaper = [finish] * len(stops)
    stack = []
    for i in reversed(range(len(stops))):
        while stack and stops[stack[-1]].station.price > stops[i].station.price:
            stack.pop()
        if stack:
            next_cheaper[i] = stops[stack[-1]].mile
        stack.append(i)

    remaining = min(initial_gallons * MPG, capacity_miles)
    last_mile = 0.0
    result = []
    for stop, cheaper_mile in zip(stops, next_cheaper, strict=True):
        remaining -= stop.mile - last_mile
        if remaining < -EPSILON:
            raise coverage_gap()
        remaining = max(0.0, remaining)
        target = min(capacity_miles, cheaper_mile - stop.mile)
        if target > remaining + EPSILON:
            result.append(Purchase(stop, (target - remaining) / MPG, remaining / MPG))
            remaining = target
        last_mile = stop.mile
    if finish - last_mile > remaining + EPSILON:
        raise coverage_gap()
    return result


def coverage_gap():
    return PlanError(
        "fuel_coverage_gap",
        "The available priced stations cannot cover this route within the vehicle's range.",
        422,
    )

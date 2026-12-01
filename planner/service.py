import hashlib
from dataclasses import replace
from decimal import Decimal
from itertools import accumulate

import numpy as np
from django.core.cache import cache
from shapely import LineString

from .errors import PlanError
from .fuel import MPG, RANGE_MILES, money, purchases
from .routing import driving_route
from .stations import Candidate, candidates, catalog


def via_stations(start, finish, chosen):
    return driving_route(
        [start.coords, *(s.station.coords for s in chosen), finish.coords]
    )


def verified_plan(start, finish, base, available, initial_gallons):
    chosen = [p.candidate for p in purchases(available, base.miles, initial_gallons)]
    if not chosen:
        return base, []
    route = via_stations(start, finish, chosen)
    for attempt in range(2):
        mileposts = list(accumulate(route.legs))
        routed = [
            Candidate(mile, c.station)
            for c, mile in zip(chosen, mileposts[:-1], strict=True)
        ]
        try:
            return route, purchases(routed, route.miles, initial_gallons)
        except PlanError:
            if attempt:
                raise
            # Access roads can push a projected leg over range. Rescale all candidate
            # mileposts to the measured legs before choosing replacement waypoints.
            baseline = [0, *(c.mile for c in chosen), base.miles]
            corrected = np.interp(
                [c.mile for c in available], baseline, [0, *mileposts]
            )
            adjusted = [
                replace(c, mile=float(m))
                for c, m in zip(available, corrected, strict=True)
            ]
            revised = [
                p.candidate for p in purchases(adjusted, route.miles, initial_gallons)
            ]
            if [c.station.id for c in revised] == [c.station.id for c in chosen]:
                raise
            chosen = revised
            route = via_stations(start, finish, chosen)


def plan(start, finish, initial_gallons, initial_price):
    inventory = catalog()
    key = hashlib.sha256(
        repr(
            (inventory.fingerprint, start, finish, initial_gallons, initial_price)
        ).encode()
    ).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    base = driving_route([start.coords, finish.coords])
    route, buys = base, []
    if base.miles > initial_gallons * MPG:
        available = candidates(base.coords, base.miles, inventory)
        route, buys = verified_plan(start, finish, base, available, initial_gallons)

    gallons = route.miles / MPG
    spent = sum((p.cost for p in buys), Decimal("0.00"))
    remaining = initial_gallons + sum(p.gallons for p in buys) - gallons
    price = inventory.national_median if initial_price is None else initial_price
    initial_used = Decimal(str(min(initial_gallons, gallons)))
    stops = []
    for p in buys:
        s = p.candidate.station
        stops.append(
            {
                "station_id": s.id,
                "name": s.name,
                "address": s.address,
                "city": s.city,
                "state": s.state,
                "coordinates": s.coords,
                "route_mile": round(p.candidate.mile, 3),
                "price_usd_per_gallon": str(s.price),
                "gallons_to_buy": round(p.gallons, 6),
                "arrival_gallons": round(p.arrival_gallons, 6),
                "cost_usd": str(p.cost),
            }
        )
    result = {
        "start": {"label": start.label, "coordinates": start.coords},
        "finish": {"label": finish.label, "coordinates": finish.coords},
        "geometry": {
            "type": "LineString",
            "coordinates": list(
                LineString(route.coords)
                .simplify(0.0001, preserve_topology=False)
                .coords
            ),
        },
        "distance_miles": round(route.miles, 3),
        "fuel_stops": stops,
        "mpg": MPG,
        "range_miles": RANGE_MILES,
        "initial_gallons": initial_gallons,
        "remaining_gallons": round(max(remaining, 0), 6),
        "fuel_used_gallons": round(gallons, 6),
        "total_spent_usd": str(spent),
        "estimated_trip_fuel_cost_usd": str(spent + money(initial_used * price)),
        "initial_price_usd_per_gallon": str(price),
        "initial_price_source": "snapshot_us_median"
        if initial_price is None
        else "caller",
        "attribution": "Routing by FOSSGIS OSRM, © OpenStreetMap contributors",
    }
    cache.set(key, result, timeout=3600)
    return result

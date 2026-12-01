import hashlib
import json
import math
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import caches
from filelock import FileLock, Timeout

from .errors import PlanError
from .stations import METERS_PER_MILE


@dataclass
class RoadRoute:
    coords: list
    legs: list[float]

    @property
    def miles(self):
        return sum(self.legs)


def parse_response(data, waypoint_count):
    if data.get("code") in ("NoSegment", "NoRoute"):
        raise PlanError(
            "no_road_route",
            "No connected driving route was found for these locations.",
            422,
        )
    try:
        route = data["routes"][0]
        if data["code"] != "Ok" or route["geometry"]["type"] != "LineString":
            raise ValueError
        coords = route["geometry"]["coordinates"]
        legs = [float(leg["distance"]) / METERS_PER_MILE for leg in route["legs"]]
        if (
            len(coords) < 2
            or len(legs) != waypoint_count - 1
            or not all(math.isfinite(d) and d >= 0 for d in legs)
        ):
            raise ValueError
        if not all(
            len(p) == 2 and -180 <= p[0] <= 180 and -90 <= p[1] <= 90 for p in coords
        ):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError):
        raise PlanError(
            "routing_unavailable",
            "The routing service returned an incomplete route.",
            502,
        ) from None
    return RoadRoute(coords, legs)


def request_route(url, waypoint_count):
    request = Request(
        url,
        headers={
            "User-Agent": "SpotterFuelPlanner/1.0 (+https://github.com/WollenMoth/spotter-fuel-planner)"
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            data = json.load(response)
    except HTTPError as e:
        if e.code == 400:
            try:
                body = json.load(e)
                if isinstance(body, dict) and body.get("code") in (
                    "NoRoute",
                    "NoSegment",
                ):
                    return parse_response(body, waypoint_count)
            except (ValueError, OSError):
                pass
        raise PlanError(
            "routing_unavailable",
            "The routing service is unavailable. Try again shortly.",
            503,
        ) from e
    except (TimeoutError, URLError, OSError, ValueError):
        raise PlanError(
            "routing_unavailable",
            "The routing service could not complete the request. Try again shortly.",
            503,
        ) from None
    if not isinstance(data, dict):
        raise PlanError(
            "routing_unavailable",
            "The routing service returned an incomplete route.",
            502,
        )
    return parse_response(data, waypoint_count)


def driving_route(waypoints):
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in waypoints)
    # Keep endpoints on nearby roads and station waypoints close to their pumps.
    radiuses = ["5000", *(["200"] * (len(waypoints) - 2)), "5000"]
    query = urlencode(
        {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "radiuses": ";".join(radiuses),
        }
    )
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{path}?{query}"
    key = hashlib.sha256(url.encode()).hexdigest()
    cache = caches["roads"]
    cached = cache.get(key)
    if cached is not None:
        return cached
    # A shared lock coalesces identical misses and enforces the public host's 1 req/s limit.
    lock = FileLock(settings.ROUTING_CACHE / "provider.lock", timeout=20)
    try:
        with lock:
            cached = cache.get(key)
            if cached is not None:
                return cached
            delay = cache.get("last-request", 0) + 1.01 - time.time()
            if delay > 0:
                time.sleep(min(delay, 1.01))
            cache.set("last-request", time.time(), timeout=10)
            route = request_route(url, len(waypoints))
            cache.set(key, route, timeout=86400)
            return route
    except Timeout:
        raise PlanError(
            "routing_busy", "The routing service is busy. Try again shortly.", 503
        ) from None

import gzip
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from functools import cache

from django.conf import settings
from shapely import Point, from_wkb, prepare

from .errors import PlanError


@dataclass(frozen=True)
class Location:
    label: str
    coords: tuple[float, float]  # longitude, latitude


def name_key(value):
    value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    )
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\bst\.? ", "saint ", value))


@cache
def gazetteer():
    with gzip.open(settings.BASE_DIR / "data/us-cities.json.gz") as f:
        data = json.load(f)
    states = {name_key(name): abbr for abbr, name in data["states"].items()}
    states.update({abbr.lower(): abbr for abbr in data["states"]})
    cities = {}
    for city, state, lon, lat, _ in sorted(data["cities"], key=lambda row: row[-1]):
        cities[name_key(city), state] = Location(f"{city}, {state}", (lon, lat))
    cities["newyork", "NY"] = cities["newyorkcity", "NY"]
    return states, cities


@cache
def boundary():
    with gzip.open(settings.BASE_DIR / "data/us-boundary.wkb.gz") as f:
        polygon = from_wkb(f.read())
    prepare(polygon)
    return polygon


def resolve(value, field):
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 2 or len(value) > 150 or not all(parts):
        raise PlanError(
            "invalid_location", f"Enter {field} as City, ST or latitude,longitude."
        )
    try:
        lat, lon = map(float, parts)
    except ValueError:
        states, cities = gazetteer()
        location = cities.get((name_key(parts[0]), states.get(name_key(parts[1]))))
        if location is None:
            raise PlanError(
                "unknown_location",
                f"Could not locate {field}. Try a US city and state or coordinates.",
            ) from None
        return location
    if not (
        math.isfinite(lat) and math.isfinite(lon) and boundary().covers(Point(lon, lat))
    ):
        raise PlanError(
            "outside_us",
            f"The {field} coordinates must be within the 50 US states or DC.",
        )
    return Location(f"{lat:.5f}, {lon:.5f}", (round(lon, 6), round(lat, 6)))

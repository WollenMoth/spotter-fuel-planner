from dataclasses import dataclass
from decimal import Decimal
from math import cos, radians

import numpy as np
from django.db import transaction
from shapely import STRtree, box, points

from .errors import PlanError
from .models import CatalogSnapshot, PricedStation

METERS_PER_MILE = 1609.344
CORRIDOR_MILES = 1.5


@dataclass(frozen=True)
class Station:
    id: int
    name: str
    address: str
    city: str
    state: str
    coords: tuple[float, float]
    price: Decimal


@dataclass(frozen=True)
class Candidate:
    mile: float
    station: Station


@dataclass
class Catalog:
    stations: list[Station]
    tree: STRtree
    national_median: Decimal
    fingerprint: str = ""


_inventory: Catalog | None = None


def catalog():
    """One indexed revision check per request; rebuild the STRtree once per import."""
    global _inventory
    fingerprint = (
        CatalogSnapshot.objects.filter(pk=1)
        .values_list("fingerprint", flat=True)
        .first()
    )
    if fingerprint is None:
        raise PlanError(
            "catalog_unavailable",
            "Import the station catalog before planning a route.",
            503,
        )
    current = _inventory
    if current is not None and current.fingerprint == fingerprint:
        return current
    # Hold the importer's row lock only while copying this generation's rows.
    with transaction.atomic():
        snapshot = CatalogSnapshot.objects.select_for_update().get(pk=1)
        rows = list(
            PricedStation.objects.filter(longitude__isnull=False)
            .order_by("opis_id")
            .values_list(
                "opis_id",
                "name",
                "address",
                "city",
                "state",
                "longitude",
                "latitude",
                "price",
            )
        )
    stations = [
        Station(pk, name, address, city, state, (lon, lat), price.normalize())
        for pk, name, address, city, state, lon, lat, price in rows
    ]
    tree = STRtree(points([s.coords for s in stations])) if stations else STRtree([])
    current = Catalog(
        stations, tree, snapshot.national_median.normalize(), snapshot.fingerprint
    )
    _inventory = current
    return current


def candidates(coords, distance, inventory):
    """Find nearby pumps and their mileage along the *driven* line, in travel order."""
    line = np.asarray(coords, dtype=float)
    delta = np.diff(line, axis=0)
    # Local tangent-plane segment lengths, scaled to OSRM's odometer at the finish.
    dx = delta[:, 0] * np.cos(np.radians((line[:-1, 1] + line[1:, 1]) / 2))
    lengths = np.hypot(dx, delta[:, 1])
    if not lengths.any():
        return []
    miles = np.r_[0, np.cumsum(lengths)]
    miles *= distance / miles[-1]
    best = {}
    for start in range(0, len(delta), 96):
        chunk = line[start : start + 97]
        west, south = chunk.min(axis=0)
        east, north = chunk.max(axis=0)
        scale = np.array([69.093 * cos(radians((south + north) / 2)), 69.093])
        pad_x, pad_y = CORRIDOR_MILES / scale
        nearby = inventory.tree.query(
            box(west - pad_x, south - pad_y, east + pad_x, north + pad_y)
        )
        if not len(nearby):
            continue
        vectors = np.diff(chunk, axis=0) * scale
        squared = (vectors * vectors).sum(axis=1)
        for index in nearby:
            station = inventory.stations[index]
            offsets = (station.coords - chunk[:-1]) * scale
            fractions = np.clip(
                (offsets * vectors).sum(axis=1) / np.maximum(squared, 1e-20), 0, 1
            )
            residues = offsets - fractions[:, None] * vectors
            gaps = (residues * residues).sum(axis=1)
            i = int(gaps.argmin())
            gap = gaps[i]
            if gap > CORRIDOR_MILES**2 or (index in best and best[index][0] <= gap):
                continue
            j = start + i
            mile = miles[j] + fractions[i] * (miles[j + 1] - miles[j])
            best[index] = gap, Candidate(float(mile), station)
    return sorted(
        (item for _, item in best.values()),
        key=lambda c: (c.mile, c.station.price, c.station.id),
    )

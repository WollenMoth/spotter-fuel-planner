import csv
import gzip
import hashlib
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from planner.locations import gazetteer
from planner.models import CatalogSnapshot, PricedStation


class Command(BaseCommand):
    help = "Replace the US priced-station catalog from an OPIS CSV and offline location index."

    def add_arguments(self, parser):
        parser.add_argument("--csv", type=Path, default=settings.FUEL_PRICE_FILE)
        parser.add_argument(
            "--locations",
            type=Path,
            default=settings.BASE_DIR / "data/station-locations.json.gz",
        )

    def handle(self, *args, **options):
        prices = options["csv"].read_bytes()
        locations = options["locations"].read_bytes()
        fingerprint = hashlib.sha256(prices + b"\0" + locations).hexdigest()
        if CatalogSnapshot.objects.filter(pk=1, fingerprint=fingerprint).exists():
            return "Station catalog already imported."
        rows = csv.DictReader(io.StringIO(prices.decode("utf-8-sig"), newline=""))
        positions = json.loads(gzip.decompress(locations))
        states, _ = gazetteer()
        stations = {}
        try:
            for row in rows:
                state = row["State"].strip().upper()
                if state.lower() not in states or len(state) != 2:
                    continue
                key = int(row["OPIS Truckstop ID"])
                price = Decimal(row["Retail Price"])
                if not price.is_finite() or price.as_tuple().exponent < -8:
                    raise ValueError("invalid retail price")
                if price <= 0 or (key in stations and stations[key].price <= price):
                    continue
                _, lon, lat = positions.get(str(key), (None, None, None))
                stations[key] = PricedStation(
                    opis_id=key,
                    name=row["Truckstop Name"].strip(),
                    city=row["City"].strip(),
                    address=row["Address"].strip(),
                    state=state,
                    price=price,
                    longitude=lon,
                    latitude=lat,
                )
        except (KeyError, ValueError, InvalidOperation) as exc:
            raise CommandError(
                f"Invalid station on CSV line {rows.line_num}: {exc}"
            ) from exc
        if not stations:
            raise CommandError("The CSV contains no priced US stations.")
        values = {
            "fingerprint": fingerprint,
            "national_median": median(s.price for s in stations.values()),
        }
        with transaction.atomic():
            snapshot, created = (
                CatalogSnapshot.objects.select_for_update().get_or_create(
                    pk=1, defaults=values
                )
            )
            if not created and snapshot.fingerprint == fingerprint:
                return "Station catalog already imported."
            PricedStation.objects.all().delete()
            PricedStation.objects.bulk_create(stations.values(), batch_size=1000)
            if not created:
                CatalogSnapshot.objects.filter(pk=1).update(**values)
        return f"Imported {len(stations)} US stations ({sum(s.longitude is not None for s in stations.values())} located)."

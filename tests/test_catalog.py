import csv
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction

from planner.models import CatalogSnapshot, PricedStation
from planner.routing import RoadRoute
from planner.stations import candidates, catalog

pytestmark = pytest.mark.django_db


def write_prices(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "OPIS Truckstop ID",
                "Truckstop Name",
                "Address",
                "City",
                "State",
                "Retail Price",
            ]
        )
        for key, state, price in rows:
            writer.writerow([key, "Test stop", "I-90", "Tomah", state, price])
    return path


def test_replace_snapshot_and_refresh_worker_caches(
    tmp_path, client, django_assert_num_queries
):
    assert connection.vendor == "postgresql"
    path = tmp_path / "prices.csv"
    write_prices(
        path, [(9, "WI", "4"), (9, "WI", "2.25"), (999999, "WI", "5"), (15, "ON", "1")]
    )
    call_command("import_stations", csv=path)
    before = CatalogSnapshot.objects.get().fingerprint
    call_command("import_stations", csv=path)
    assert CatalogSnapshot.objects.get().fingerprint == before
    assert PricedStation.objects.count() == 2
    stock = catalog()
    assert stock.national_median == Decimal("3.625")
    assert [s.id for s in stock.stations] == [9]
    with django_assert_num_queries(1):
        assert catalog() is stock
        line = [(-91 + j / 1000, 44) for j in range(1000)]
        candidates(line, 60, stock)
    query = {"start": "Chicago, IL", "finish": "Denver, CO"}
    road = RoadRoute([[-87, 41], [-104, 40]], [100])
    with patch("planner.service.driving_route", return_value=road) as drive:
        assert (
            client.get("/api/route", query).json()["estimated_trip_fuel_cost_usd"]
            == "36.25"
        )
        write_prices(path, [(9, "WI", "2.10")])
        call_command("import_stations", csv=path)
        assert (
            client.get("/api/route", query).json()["estimated_trip_fuel_cost_usd"]
            == "21.00"
        )
        assert drive.call_count == 2
    assert PricedStation.objects.count() == 1
    assert catalog().stations[0].price == Decimal("2.10")


def test_failed_replacement_rolls_back(tmp_path):
    path = tmp_path / "prices.csv"
    call_command("import_stations", csv=write_prices(path, [(9, "WI", "3")]))
    before = CatalogSnapshot.objects.get().fingerprint
    with pytest.raises(IntegrityError):
        call_command("import_stations", csv=write_prices(path, [(-9, "WI", "4")]))
    assert list(PricedStation.objects.values_list("opis_id", flat=True)) == [9]
    assert CatalogSnapshot.objects.get().fingerprint == before


@pytest.mark.parametrize(
    "lon,lat,price",
    [(None, 42, 3), (-90, None, 3), (0, 91, 3), (181, 40, 3), (0, 0, 0)],
)
def test_catalog_constraints(lon, lat, price):
    with pytest.raises(IntegrityError), transaction.atomic():
        PricedStation.objects.create(
            opis_id=9, state="WI", price=price, longitude=lon, latitude=lat
        )


@pytest.mark.parametrize(
    "extra,code,message",
    [
        (
            {"start": ""},
            "invalid_location",
            "Enter start as City, ST or latitude,longitude.",
        ),
        (
            {"finish": "0,0"},
            "outside_us",
            "The finish coordinates must be within the 50 US states or DC.",
        ),
        (
            {"finish": "Chicago, IL"},
            "identical_locations",
            "Choose different start and finish locations.",
        ),
        (
            {"initial_price": ""},
            "invalid_fuel_input",
            "initial_price must be a number from 0 to 1000 with up to eight decimals.",
        ),
    ],
)
def test_validation_error_contract(client, extra, code, message):
    response = client.get(
        "/api/route", {"start": "Chicago, IL", "finish": "Denver, CO", **extra}
    )
    assert response.status_code == 400
    assert response.json() == {"error": {"code": code, "message": message}}


def test_location_errors_precede_fuel_errors_even_with_html_accept(client):
    response = client.get(
        "/api/route",
        {"start": "Chicago, IL", "finish": "Chicago, IL", "initial_gallons": "bad"},
        HTTP_ACCEPT="text/html",
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "identical_locations",
            "message": "Choose different start and finish locations.",
        }
    }

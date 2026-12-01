import io
import json
import random
import tempfile
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from shapely import STRtree, points

from planner.errors import PlanError
from planner.fuel import purchases
from planner.locations import resolve
from planner.routing import RoadRoute, driving_route, parse_response
from planner.stations import Candidate, Catalog, Station, candidates, catalog


def stop(mile, price, uid=1, coords=(-90.0, 40.0)):
    return Candidate(
        mile,
        Station(uid, f"Station {uid}", "I-80", "Town", "IA", coords, Decimal(price)),
    )


def exhaustive_cost(miles, prices, initial):
    @lru_cache(None)
    def cheapest(i, gas):
        if i == len(miles):
            return 0
        leg = (miles + [12])[i + 1] - miles[i]
        return min(
            (
                qty * prices[i] + cheapest(i + 1, gas + qty - leg)
                for qty in range(6 - gas)
                if gas + qty >= leg
            ),
            default=float("inf"),
        )

    return cheapest(0, initial - miles[0]) if initial >= miles[0] else float("inf")


class OptimizerTests(SimpleTestCase):
    def test_partial_purchase_to_reach_cheaper_station(self):
        stations = [stop(100, "5"), stop(200, "2", 2), stop(480, "7", 3)]
        result = purchases(stations, 650, 10)
        self.assertEqual(
            [(p.candidate.station.id, p.gallons) for p in result], [(1, 10), (2, 45)]
        )

    def test_initial_tank_at_exact_range_and_gap(self):
        self.assertEqual(purchases([], 500, 50), [])
        with self.assertRaises(PlanError):
            purchases([stop(500.01, "1")], 600, 50)

    def test_greedy_cost_against_exhaustive_small_tanks(self):
        rng = random.Random(24)
        for _ in range(100):
            # Scale distances by 10 so integer gallon purchases cover every optimum.
            miles = sorted(rng.sample(range(1, 12), 5))
            prices = [rng.randint(1, 7) for _ in miles]
            initial = rng.randint(1, 5)

            expected = exhaustive_cost(miles, prices, initial)
            stations = [
                stop(m * 10, p, i)
                for i, (m, p) in enumerate(zip(miles, prices, strict=True))
            ]
            if expected == float("inf"):
                with self.assertRaises(PlanError):
                    purchases(stations, 120, initial, capacity_miles=50)
            else:
                result = purchases(stations, 120, initial, capacity_miles=50)
                self.assertEqual(sum(p.cost for p in result), expected)


class GeographyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("import_stations")

    def test_projection_uses_whole_segments_and_route_order(self):
        stations = [
            stop(0, "3", 1, (-99.5, 40.01)).station,
            stop(0, "2", 2, (-99, 40.5)).station,
            stop(0, "1", 3, (-99.5, 40.2)).station,
        ]
        stock = Catalog(
            stations, STRtree(points([s.coords for s in stations])), Decimal(3)
        )
        found = candidates([(-100, 40), (-99, 40), (-99, 41)], 200, stock)
        self.assertEqual([c.station.id for c in found], [1, 2])
        self.assertLess(found[0].mile, found[1].mile)
        self.assertGreater(found[0].mile, 35)
        self.assertLess(found[0].mile, 50)

    def test_us_coordinates_and_named_cities(self):
        for value in [
            "31.7619,-106.4850",
            "21.3069,-157.8583",
            "61.2181,-149.9003",
            "Washington, District of Columbia",
        ]:
            self.assertIsNotNone(resolve(value, "start"))
        for value in [
            "32.515,-117.038",
            "43.65,-79.38",
            "0,0",
            "NaN,-105",
            "Paris, France",
        ]:
            with self.assertRaises(PlanError):
                resolve(value, "start")

    def test_catalog_uses_attached_price_and_pump_coordinates(self):
        station = next(s for s in catalog().stations if s.id == 9)
        self.assertEqual(
            (station.city, station.state, station.price),
            ("Tomah", "WI", Decimal("3.28733333")),
        )
        self.assertTrue(-91 < station.coords[0] < -90)


class ApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("import_stations")

    def setUp(self):
        cache.clear()
        self.params = {"start": "Chicago, IL", "finish": "Denver, CO"}
        self.line = [[-87.65, 41.85], [-96, 40], [-104.98, 39.74]]

    @patch("planner.service.driving_route")
    def test_short_trip_cost_and_cache(self, drive):
        drive.return_value = RoadRoute(self.line, [125])
        query = {**self.params, "initial_price": "3.50"}
        r = self.client.get("/api/route", query)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(
            (d["total_spent_usd"], d["estimated_trip_fuel_cost_usd"]), ("0.00", "43.75")
        )
        self.assertEqual(
            (d["fuel_used_gallons"], d["remaining_gallons"], d["fuel_stops"]),
            (12.5, 37.5, []),
        )
        map_page = self.client.get(d["map_url"])
        self.assertEqual(map_page.status_code, 200)
        self.assertEqual(map_page.headers["Referrer-Policy"], "strict-origin")
        self.assertEqual(self.client.get("/api/route", query).json(), d)
        drive.assert_called_once()

    @patch("planner.service.candidates")
    @patch("planner.service.driving_route")
    def test_prices_and_mileage_use_verified_road_legs(self, drive, finds):
        finds.return_value = [stop(250, "4"), stop(470, "2", 2), stop(840, "3", 3)]
        drive.side_effect = [
            RoadRoute(self.line, [1050]),
            RoadRoute(self.line, [471, 371, 212]),
        ]
        d = self.client.get("/api/route", self.params).json()
        self.assertEqual(d["distance_miles"], 1054)
        self.assertEqual([s["route_mile"] for s in d["fuel_stops"]], [471, 842])
        self.assertEqual([s["gallons_to_buy"] for s in d["fuel_stops"]], [47.1, 8.3])
        self.assertEqual(d["total_spent_usd"], "119.10")
        self.assertEqual(d["remaining_gallons"], 0)
        self.assertEqual(drive.call_count, 2)

    @patch("planner.service.candidates")
    @patch("planner.service.driving_route")
    def test_detour_range_violation_corrected_with_third_call(self, drive, finds):
        finds.return_value = [stop(260, "4"), stop(499, "2", 2)]
        drive.side_effect = [
            RoadRoute(self.line, [599]),
            RoadRoute(self.line, [503, 100]),
            RoadRoute(self.line, [260, 243, 100]),
        ]
        d = self.client.get("/api/route", self.params).json()
        self.assertEqual([s["route_mile"] for s in d["fuel_stops"]], [260, 503])
        self.assertEqual(d["total_spent_usd"], "21.20")
        self.assertEqual(drive.call_count, 3)

    @patch("planner.service.candidates", return_value=[])
    @patch("planner.service.driving_route")
    def test_uncovered_route(self, drive, finds):
        drive.return_value = RoadRoute(self.line, [550])
        response = self.client.get("/api/route", self.params)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "fuel_coverage_gap")
        drive.assert_called_once()

    @patch("planner.service.driving_route")
    def test_invalid_inputs_make_zero_calls(self, drive):
        for extra in [
            {"start": ""},
            {"start": "0,0"},
            {"start": "Denver, CO"},
            {"initial_gallons": "51"},
            {"initial_gallons": "NaN"},
            {"initial_price": "-1"},
        ]:
            self.assertEqual(
                self.client.get("/api/route", {**self.params, **extra}).status_code, 400
            )
        drive.assert_not_called()


class ProviderTests(SimpleTestCase):
    def test_no_route_and_malformed_response(self):
        for body, status in [
            ({"code": "NoRoute"}, 422),
            ({"code": "Ok", "routes": []}, 502),
        ]:
            with self.assertRaises(PlanError) as error:
                parse_response(body, 2)
            self.assertEqual(error.exception.status, status)

    @patch("planner.routing.urlopen")
    def test_osrm_response_reused_across_requests(self, fetch):
        coords = [[-98, 42], [-97, 42]]
        payload = {
            "code": "Ok",
            "routes": [
                {
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "legs": [{"distance": 16093.44}],
                }
            ],
        }
        fetch.return_value = io.BytesIO(json.dumps(payload).encode())
        with tempfile.TemporaryDirectory() as folder:
            caches = {
                "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
                "roads": {
                    "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                    "LOCATION": folder + "/roads",
                },
            }
            with override_settings(ROUTING_CACHE=Path(folder), CACHES=caches):
                self.assertAlmostEqual(driving_route(coords).miles, 10)
                self.assertAlmostEqual(driving_route(coords).miles, 10)
        fetch.assert_called_once()

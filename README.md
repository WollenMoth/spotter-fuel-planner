# Spotter Fuel Planner

Spotter plans a US drive for a 10 mpg vehicle with a 50-gallon tank. The Django REST Framework API
returns the driving route, a map link, recommended fuel stops, gallons to buy at each stop, and the
trip's fuel costs. The included CSV supplies every pump price.

![Chicago to Denver with two fuel stops in Nebraska](docs/route-map.webp)

## Run with Docker

From a clean checkout, start the app and PostgreSQL with one command.
The app waits for the database, migrates it and imports the bundled station
catalog before Gunicorn starts serving requests.

```sh
git clone https://github.com/WollenMoth/spotter-fuel-planner.git
cd spotter-fuel-planner
docker compose up --build --detach --wait
```

### Postman demo

In Postman, select **Import**, paste this command, then select **Send**.

```sh
curl 'http://localhost:8000/api/route?start=Chicago%2C%20IL&finish=Denver%2C%20CO'
```

The response includes stop-by-stop gallons and prices, route geometry and both
fuel totals. Open the returned `map_url` relative to `http://localhost:8000`
in a browser to see the interactive map. Run `docker compose down` to stop
the demo. The named volume retains the catalog.

## Run with uv

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and provide a
PostgreSQL database. By default the app connects to database `spotter` as
`spotter` with password `spotter` on `127.0.0.1:5432`. Override these with
`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and
`POSTGRES_PORT`. The lockfile pins Django 6.1.3. Routing needs no API key.

```sh
uv sync --locked
uv run --locked python manage.py migrate
uv run --locked python manage.py import_stations
uv run --locked python manage.py runserver
```

Open the [route planner](http://127.0.0.1:8000/) or try the [Chicago–Denver map][demo]. The first
request for a route needs internet access to OSRM. The interactive map loads OpenStreetMap tiles in
the browser.

## API

```sh
curl --get 'http://127.0.0.1:8000/api/route' \
  --data-urlencode 'start=Chicago, IL' \
  --data-urlencode 'finish=Denver, CO'
```

| Query parameter | Meaning |
| --- | --- |
| `start`, `finish` | Required. Each accepts a US city and state, such as `Denver, CO`, or a latitude/longitude pair, such as `39.7392,-104.9903`. State names and abbreviations both work. |
| `initial_gallons` | Gallons in the tank at departure, from 0 to 50. Defaults to a full tank. |
| `initial_price` | USD per gallon paid for starting fuel. Defaults to the median of the US snapshot's deduplicated station prices. |

The JSON response includes a GeoJSON `geometry` in **longitude, latitude** order and a relative
`map_url` that opens the same plan. Each `fuel_stops` entry has the station ID and address, its
coordinates, the driven mile at arrival, remaining fuel, unit price, purchase quantity, and cost.
Dollar amounts and source prices are decimal strings. Purchase costs round to cents at each pump.

| Result field | Chicago to Denver example |
| --- | --- |
| `distance_miles` | 1,005.694 |
| `fuel_used_gallons` | 100.5694 |
| `total_spent_usd` | $148.12 in purchases at the two stops |
| `estimated_trip_fuel_cost_usd` | $317.74 including the starting fuel consumed |

With the default full tank, a trip of up to 500 miles can have zero pump spending. Its trip fuel
cost still includes the value of the starting gallons consumed. The example uses the supplied
snapshot. Road distances and stop selections can change as routing data changes.

Errors include a machine-readable `error.code` and a message. Invalid inputs return HTTP 400. A
disconnected route or a gap beyond the available fuel range returns 422. Upstream service failures
return 502 or 503.

## Routing and fuel optimization

1. Look up named endpoints in a local GeoNames index. Check coordinate inputs against US Census
   boundaries for the 50 states and DC.
1. Request a driving route from FOSSGIS's public OSRM service. Trips covered by the starting tank
   need only this call. [OSRM route API](https://project-osrm.org/docs/v26.5.0/http)
1. Use a spatial index to find priced station coordinates within 1.5 miles of the road geometry.
   Project them onto route segments in travel order. A linear-time greedy pass buys enough to reach
   an equally priced or cheaper station. If none is reachable, it buys as much as useful up to the
   tank limit or finish.
1. Route through all selected pumps in **one** additional OSRM request. Recalculate purchases using
   the actual driving legs, including access roads. If a detour pushes a leg out of range, use its
   measured length to revise the selection and verify it with one final request. Successful plans
   respect the starting fuel and tank capacity throughout.

The cost minimum applies to purchases on a fixed route with the available station mileposts. The API
uses the provider's driving route as the search corridor. Alternative highways, unresolved stations,
live prices, and time spent stopping can change the real-world optimum.

Identical plans are cached in process for an hour. Road responses are cached on disk for 24 hours
and shared across workers on the same host. A file lock coalesces concurrent route misses and limits
upstream traffic to one request per second. The public service is intended for light usage. Set
`OSRM_BASE_URL` to use another OSRM driving server.
[FOSSGIS usage policy](https://map.project-osrm.org/about.html)

## Fuel data and coverage

PostgreSQL stores one row per US OPIS ID, including unmatched stations for the
national median. The importer validates positive prices and paired coordinates,
then replaces the snapshot in a transaction. An identical CSV and location index
reuse the existing snapshot. To load different input files, run
`uv run --locked python manage.py import_stations --csv FILE --locations INDEX`.

Workers check the snapshot fingerprint by primary key on each valid request.
After an import each worker loads located stations in one bulk query and builds
a Shapely STRtree. All route-segment lookups use this in-memory index. Changing
the fingerprint also invalidates cached fuel plans while keeping road routes.

The original assessment CSV is included in `data/fuel-prices.csv`. It has 8,151 rows, including
Canadian stations and repeated quotes. The planner filters to US stations and takes the lowest
positive retail quote for each OPIS station ID.

**3,702 of 6,626 unique US station IDs have matched coordinates** in the supplied index. These cover
48 states. The snapshot has especially sparse coverage in California and contains no Alaskan or
Hawaiian stations. Unmatched stations are excluded from route optimization. Trips with inadequate
coverage return `fuel_coverage_gap`.

The offline build joins store numbers or unambiguous chain locations within a city and state to All
The Places. It also matches retailer names or chain/store-number pairs against the USDA retailer
directory. Conflicting matches are skipped. City coordinates are used for endpoint lookup and
location sanity checks. Fuel markers use matched store coordinates.

| Reference | Use |
| --- | --- |
| [All The Places](https://www.alltheplaces.xyz/) | Chain store coordinates from the November 21, 2026 run, with the November 7 CEFCO extract. Data released under CC0. |
| [USDA SNAP Retailer Locator historical data](https://www.fna.usda.gov/snap/retailer-locator/data) | Supplemental store coordinates from the 2005–2025 directory. |
| [GeoNames](https://www.geonames.org/export/) | Local US city index derived from the December 1, 2026 `cities500` data, under CC BY. |
| [US Census cartographic boundaries](https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.html) | 2024 state boundaries at 1:5 million scale. Coastlines and borders are approximate at that resolution. |
| [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), [FOSSGIS](https://map.project-osrm.org/about.html), [Leaflet](https://leafletjs.com/) | Road network, routing, and interactive map. Leaflet's license is included with its bundled assets. |

To rebuild the reference files after changing the station snapshot, run these commands. The script
caches downloads in `.cache/reference/`. GeoNames publishes a rolling city extract, so later builds
can include updated city records.

```sh
uv run --locked --group data python scripts/build_reference.py
uv run --locked python manage.py import_stations
```

## Verification

Install uv and Docker, then install both Git hooks in the checkout. PostgreSQL
must be reachable when the pre-push hook runs the tests.

```sh
uv sync --locked
uv run --locked pre-commit install --install-hooks
docker compose up --detach --wait db
uv run --locked pre-commit run --all-files
```

GitHub Actions runs the locked checks, migrations, import and pytest on every
push and pull request. The Chicago–Denver Postman request above is a separate
live smoke test.

```sh
uv run --locked python manage.py check
uv run --locked pytest
```

Tests use PostgreSQL and mock OSRM. The test database role needs permission to create a database.
Tests cover price optimization against exhaustive search, route geometry projection, US boundaries,
fuel exhaustion, detour corrections, cash and fuel accounting, and upstream request reuse.

[demo]: http://127.0.0.1:8000/?start=Chicago%2C+IL&finish=Denver%2C+CO

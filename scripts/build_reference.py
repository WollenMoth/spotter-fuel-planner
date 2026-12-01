"""Rebuild the compact reference files. Run with uv run --group data."""

import csv
import gzip
import io
import json
import re
import unicodedata
from collections import defaultdict
from math import cos, hypot, radians
from pathlib import Path
from urllib.request import urlretrieve
from zipfile import ZipFile

import shapefile
from shapely import to_wkb, union_all
from shapely.geometry import shape

DATA = Path(__file__).resolve().parents[1] / "data"
CACHE = DATA.parent / ".cache" / "reference"
RUN = "2026-11-21-13-32-33"
BRANDS = {
    "loves_us": r"\bLOVES\b",
    "pilot_flying_j": r"\b(PILOT|FLYING J|ONE9)\b",
    "travelcenters_of_america_us": r"^(TA\b|PETRO (STOPPING|TRAVEL))",
    "kwik_trip": r"^KWIK (TRIP|STAR)\b",
    "kwik_fill_us": r"^KWIK FILL\b",
    "caseys_general_store_us": r"^CASEYS\b",
    "speedway_us": r"^SPEEDWAY\b",
    "quiktrip_us": r"^QUIKTRIP\b",
    "circle_k": r"^CIRCLE K\b",
    "maverik": r"^MAVERIK\b",
    "allsups_yesway_us": r"^(ALLSUPS|YESWAY)\b",
    "seven_eleven_ca_us": r"^(7.ELEVEN|STRIPES)\b",
    "road_ranger_us": r"^ROAD RANGER\b",
    "thorntons_us": r"^THORNTONS\b",
    "sheetz": r"^SHEETZ\b",
    "race_trac_us": r"^RACETRAC\b",
    "cefco_us": r"^CEFCO\b",
    "rutters_us": r"^RUTTERS\b",
    "hucks_us": r"^HUCKS\b",
}


def download(name, url):
    path = CACHE / name
    if not path.exists():
        temp = path.with_suffix(".download")
        urlretrieve(url, temp)
        temp.replace(path)
    return path


def norm(text):
    text = (
        unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    )
    return re.sub("[^A-Z0-9]", "", re.sub(r"\bST\.? ", "SAINT ", text))


def write_json(name, obj):
    payload = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    (DATA / name).write_bytes(gzip.compress(payload, mtime=0))


def build_geography():
    archive = download(
        "states.zip",
        "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_5m.zip",
    )
    states = {}
    polygons = []
    with shapefile.Reader(str(archive)) as reader:
        for record in reader.iterShapeRecords():
            if int(record.record["STATEFP"]) <= 56:
                states[record.record["STUSPS"]] = record.record["NAME"]
                polygons.append(shape(record.shape.__geo_interface__))
    boundary = union_all(polygons)
    (DATA / "us-boundary.wkb.gz").write_bytes(gzip.compress(to_wkb(boundary), mtime=0))
    archive = download(
        "cities500.zip", "https://download.geonames.org/export/dump/cities500.zip"
    )
    cities = []
    with ZipFile(archive) as z, z.open("cities500.txt") as f:
        for row in csv.reader(
            io.TextIOWrapper(f, encoding="utf-8"),
            delimiter="\t",
            quoting=csv.QUOTE_NONE,
        ):
            if row[8] == "US" and row[10] in states:
                cities.append(
                    [row[1], row[10], float(row[5]), float(row[4]), int(row[14] or 0)]
                )
    write_json("us-cities.json.gz", {"states": states, "cities": cities})
    return states


def store_number(value):
    match = re.fullmatch(r"0*(\d+)(?:_(?:store|fuel|shop))?", value, re.IGNORECASE)
    return int(match[1]) if match else None


def read_chain(brand):
    run = "2026-11-07-13-32-32" if brand == "cefco_us" else RUN
    filename = brand + ".geojson"
    path = download(
        filename,
        f"https://alltheplaces-data.openaddresses.io/runs/{run}/output/{filename}",
    )
    cities = defaultdict(dict)
    for feature in json.loads(path.read_bytes())["features"]:
        p = feature["properties"]
        if (
            p.get("addr:country") != "US"
            or (feature.get("geometry") or {}).get("type") != "Point"
        ):
            continue
        city = p.get("addr:city", "")
        state = p.get("addr:state", "")
        if not city and brand in ("cefco_us", "road_ranger_us"):
            address = p.get("addr:full", "")
            match = re.search(
                r",\s*([^,()]+?)(?:,\s*|\s+)" + re.escape(state) + r"\b", address
            )
            city = match[1] if match else ""
        coords = tuple(round(n, 6) for n in feature["geometry"]["coordinates"][:2])
        ref = str(p["ref"])
        # Some chains export separate shop and fuel POIs for the same store.
        number = store_number(ref)
        key = number if number is not None else ref
        cities[state, norm(city)].setdefault(key, coords)
    return cities


def retailer_key(name):
    name = (
        re.sub(r"\b(LLC|INC|CORP)\b\.?", "", name.upper())
        .replace("'", "")
        .replace("’", "")
    )
    number = re.search(r"[ #](\d+)\s*$", name)
    if number:
        # Use a store number only together with a known banner, city and state.
        for brand, pattern in BRANDS.items():
            if re.search(pattern, name):
                return f"{brand}#{int(number[1])}"
    return norm(name)


def match_retailer_names(rows, matches):
    """Add independent stops with an unambiguous retailer name, city and state."""
    keys = defaultdict(set)
    for row in rows:
        station_id = int(row["OPIS Truckstop ID"])
        if station_id not in matches:
            keys[
                (row["State"], norm(row["City"]), retailer_key(row["Truckstop Name"]))
            ].add(station_id)
    archive = download(
        "snap.zip",
        "https://fns-prod.azureedge.us/sites/default/files/resource-files/snap-retailer-locator-data2005-2025.zip",
    )
    by_store = defaultdict(set)
    with ZipFile(archive) as z, z.open(z.namelist()[0]) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
            key = row["State"], norm(row["City"]), retailer_key(row["Store Name"])
            if (
                key in keys
                and len(keys[key]) == 1
                and row["Longitude"]
                and row["Latitude"]
            ):
                by_store[key].add(
                    (
                        round(float(row["Longitude"]), 4),
                        round(float(row["Latitude"]), 4),
                    )
                )
    for key, points in by_store.items():
        if len(points) == 1:
            matches[next(iter(keys[key]))].add(("usda_snap", *next(iter(points))))


def build_stations(states):
    with (DATA / "fuel-prices.csv").open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r["State"] in states]
    matches = defaultdict(set)
    for brand, pattern in BRANDS.items():
        cities = read_chain(brand)
        for row in rows:
            name = row["Truckstop Name"].upper().replace("'", "").replace("’", "")
            if not re.search(pattern, name):
                continue
            stores = cities.get((row["State"], norm(row["City"])), {})
            number = re.search(r"#\s*(\d+)", name)
            coords = stores.get(int(number[1])) if number else None
            # Allow a unique chain in town only when store IDs cannot contradict the match.
            if (
                coords is None
                and len(stores) == 1
                and (not number or not isinstance(next(iter(stores)), int))
            ):
                coords = next(iter(stores.values()))
            if coords:
                matches[int(row["OPIS Truckstop ID"])].add((brand, *coords))
    match_retailer_names(rows, matches)
    with gzip.open(DATA / "us-cities.json.gz") as f:
        towns = defaultdict(list)
        for city, state, lon, lat, _ in json.load(f)["cities"]:
            towns[state, norm(city)].append((lon, lat))
    locality = {
        int(r["OPIS Truckstop ID"]): (r["State"], norm(r["City"])) for r in rows
    }
    locations = {}
    for station_id, hits in sorted(matches.items()):
        if len(hits) == 1:
            source, lon, lat = next(iter(hits))
            centers = towns[locality[station_id]]
            if (
                centers
                and min(
                    hypot((x - lon) * cos(radians(lat)), y - lat) for x, y in centers
                )
                * 69
                > 30
            ):
                continue
            locations[station_id] = (source, lon, lat)
    write_json("station-locations.json.gz", locations)
    print(
        f"{len(locations)} located stations among {len({r['OPIS Truckstop ID'] for r in rows})} US IDs"
    )


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True, parents=True)
    build_stations(build_geography())

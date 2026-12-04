import json
import math
import time
from collections import Counter, defaultdict
from datetime import timedelta

import httpx

from etl.config import (
    CACHE_DIR,
    HOME_LATITUDE,
    HOME_LONGITUDE,
    OSM_USER_AGENT,
    TRIP_DISTANCE_THRESHOLD_KM,
)

NOMINATIM_CACHE_PATH = CACHE_DIR / "nominatim_cache.json"
CITY_POP_CACHE_PATH = CACHE_DIR / "city_population_cache.json"
TRIP_MAX_GAP_HOURS = 48


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 2)


def _load_json(path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _save_json(path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _lookup_nominatim(client: httpx.Client, lat: float, lon: float, cache: dict) -> dict:
    key = f"{lat:.3f},{lon:.3f}"
    if key in cache:
        return cache[key]

    time.sleep(1.05)  # Respect OSM Nominatim 1 req/sec policy
    try:
        resp = client.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={
                "lat": lat,
                "lon": lon,
                "format": "jsonv2",
                "addressdetails": 1,
                "zoom": 17,
            },
            headers={"User-Agent": OSM_USER_AGENT},
        )
        if resp.status_code == 200:
            payload = resp.json()
            addr = payload.get("address") or {}
            city = (
                addr.get("city")
                or addr.get("town")
                or addr.get("village")
                or addr.get("municipality")
                or addr.get("county")
                or "Unknown City"
            )
            state = addr.get("state") or addr.get("region") or ""
            cc = (addr.get("country_code") or "xx").upper()[:2]
            poi_name = (payload.get("name") or addr.get("road") or "Unnamed Location").strip()
            poi_category = payload.get("type") or payload.get("category")

            result = {
                "city_name": city[:100],
                "state_province": state[:100],
                "country_code": cc if len(cc) == 2 else "XX",
                "poi_name": (poi_name or "Unnamed Location")[:128],
                "poi_category": poi_category[:64] if poi_category else None,
            }
            cache[key] = result
            return result
    except httpx.HTTPError:
        pass

    return {}


def _lookup_city_population(client: httpx.Client, city_name: str, country_code: str, cache: dict) -> int | None:
    key = f"{city_name.lower()}::{country_code.upper()}"
    if key in cache:
        return cache[key]

    pop = None
    if city_name != "Unknown City" and country_code != "XX":
        try:
            resp = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city_name, "count": 5, "language": "en", "format": "json"},
            )
            if resp.status_code == 200:
                for item in resp.json().get("results") or []:
                    if (item.get("country_code") or "").upper() == country_code.upper():
                        raw_pop = item.get("population")
                        if raw_pop is not None and int(raw_pop) >= 0:
                            pop = int(raw_pop)
                        break
        except (httpx.HTTPError, ValueError):
            pass

    cache[key] = pop
    return pop


def enrich_places_and_trips(
    assets: list[dict],
    asset_tags: list[dict],
    tags: list[dict],
    on_progress=None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Populates cities, places, and trips, and stamps place_key & trip_key onto assets in place.
    """
    nom_cache = _load_json(NOMINATIM_CACHE_PATH)
    pop_cache = _load_json(CITY_POP_CACHE_PATH)

    cities_by_key: dict[tuple[str, str, str], dict] = {}
    places_by_key: dict[tuple, dict] = {}
    asset_distance: dict = {}

    gps_assets = [a for a in assets if a["latitude"] is not None and a["longitude"] is not None]
    total_gps = len(gps_assets)
    api_calls = 0
    cache_hits = 0

    if on_progress:
        on_progress(0, max(total_gps, 1), "Starting reverse geocoding...")

    with httpx.Client(timeout=15.0) as client:
        for idx, asset in enumerate(gps_assets, start=1):
            lat, lon = asset["latitude"], asset["longitude"]
            dist_km = haversine_km(HOME_LATITUDE, HOME_LONGITUDE, lat, lon)
            asset_distance[asset["asset_id"]] = dist_km

            bucket_key = f"{round(lat, 3):.3f},{round(lon, 3):.3f}"
            is_cached = bucket_key in nom_cache
            if is_cached:
                cache_hits += 1
            else:
                api_calls += 1

            geo = _lookup_nominatim(client, round(lat, 3), round(lon, 3), nom_cache)
            city_name = (geo.get("city_name") or asset.get("_exif_city") or "Unknown City")[:100]
            state_prov = (geo.get("state_province") or asset.get("_exif_state") or "")[:100]
            country_code = (geo.get("country_code") or "XX")[:2].upper()
            if len(country_code) != 2:
                country_code = "XX"

            city_key = (city_name, state_prov, country_code)
            if city_key not in cities_by_key:
                population = _lookup_city_population(client, city_name, country_code, pop_cache)
                cities_by_key[city_key] = {
                    "city_key": city_key,
                    "city_name": city_name,
                    "state_province": state_prov,
                    "country_code": country_code,
                    "population": population,
                }

            poi_name = (geo.get("poi_name") or "Unnamed Location")[:128]
            poi_category = geo.get("poi_category")
            place_key = (city_key, poi_name, poi_category)
            if place_key not in places_by_key:
                places_by_key[place_key] = {
                    "place_key": place_key,
                    "city_key": city_key,
                    "poi_name": poi_name,
                    "poi_category": poi_category,
                    "home_distance_km": dist_km,
                }

            asset["place_key"] = place_key

            if on_progress and (not is_cached or idx % 50 == 0 or idx == total_gps):
                on_progress(
                    idx,
                    total_gps,
                    f"Geo: {city_name} ({len(places_by_key)} places | {api_calls} API, {cache_hits} cached)",
                )

    _save_json(NOMINATIM_CACHE_PATH, nom_cache)
    _save_json(CITY_POP_CACHE_PATH, pop_cache)

    if on_progress:
        on_progress(total_gps, max(total_gps, 1), "Clustering spatiotemporal trips...")

    # Spatiotemporal Trip Clustering (breaks trip on >48h gap OR return home)
    trips: list[dict] = []
    sorted_assets = sorted(assets, key=lambda a: a["captured_at"])

    current_cluster: list[dict] = []
    last_away_time = None

    def flush_cluster(cluster: list[dict]) -> None:
        if not cluster:
            return
        countries = [
            a["place_key"][0][2]
            for a in cluster
            if a["place_key"] and a["place_key"][0][2] != "XX"
        ]
        cities_seen = [
            a["place_key"][0][0]
            for a in cluster
            if a["place_key"] and a["place_key"][0][0] != "Unknown City"
        ]
        primary_country = Counter(countries).most_common(1)[0][0] if countries else None
        top_city = Counter(cities_seen).most_common(1)[0][0] if cities_seen else "Away"
        start_dt = cluster[0]["captured_at"]
        end_dt = cluster[-1]["captured_at"]
        max_dist = max(asset_distance.get(a["asset_id"], 0.0) for a in cluster)

        trip_key = f"trip_{len(trips) + 1}"
        trips.append({
            "trip_key": trip_key,
            "trip_name": f"{top_city} ({start_dt.strftime('%b %Y')})"[:128],
            "start_date": start_dt,
            "end_date": end_dt,
            "primary_country": primary_country,
            "max_distance_km": round(max_dist, 2),
        })
        for a in cluster:
            a["trip_key"] = trip_key

    for asset in sorted_assets:
        dist = asset_distance.get(asset["asset_id"])
        if dist is None:
            continue

        if dist < TRIP_DISTANCE_THRESHOLD_KM:
            # Returned home — close any active trip
            flush_cluster(current_cluster)
            current_cluster = []
            last_away_time = None
            continue

        if last_away_time and (asset["captured_at"] - last_away_time) > timedelta(hours=TRIP_MAX_GAP_HOURS):
            flush_cluster(current_cluster)
            current_cluster = []

        current_cluster.append(asset)
        last_away_time = asset["captured_at"]

    flush_cluster(current_cluster)

    # Optional manual override: assets tagged with 'Trip/<Name>' without a GPS trip
    tag_parent_map = {(t["tag_name"], t["tag_source"]): t["parent_category"] for t in tags}
    manual_trip_assets: dict[str, list[dict]] = defaultdict(list)
    assets_by_id = {a["asset_id"]: a for a in assets}

    for at in asset_tags:
        parent = (tag_parent_map.get(at["tag_key"]) or "").lower()
        if parent == "trip":
            asset = assets_by_id.get(at["asset_id"])
            if asset and asset["trip_key"] is None:
                manual_trip_assets[at["tag_key"][0]].append(asset)

    for trip_label, group in manual_trip_assets.items():
        group.sort(key=lambda a: a["captured_at"])
        trip_key = f"trip_manual_{trip_label.lower()}"
        trips.append({
            "trip_key": trip_key,
            "trip_name": f"{trip_label} Trip"[:128],
            "start_date": group[0]["captured_at"],
            "end_date": group[-1]["captured_at"],
            "primary_country": None,
            "max_distance_km": None,
        })
        for a in group:
            a["trip_key"] = trip_key

    # Inherit place_key / trip_key for un-geotagged photos (e.g., dedicated cameras)
    # within ±2 hours of a geotagged phone photo
    geotagged_sorted = [a for a in sorted_assets if a["place_key"] is not None]
    if geotagged_sorted:
        import bisect

        geo_times = [a["captured_at"] for a in geotagged_sorted]
        max_delta = timedelta(hours=2)

        for asset in sorted_assets:
            if asset["place_key"] is not None:
                continue

            ts = asset["captured_at"]
            idx = bisect.bisect_left(geo_times, ts)
            candidates = []
            if idx > 0:
                candidates.append(geotagged_sorted[idx - 1])
            if idx < len(geotagged_sorted):
                candidates.append(geotagged_sorted[idx])

            nearest = min(
                candidates,
                key=lambda c: abs((c["captured_at"] - ts).total_seconds()),
                default=None,
            )
            if nearest and abs(nearest["captured_at"] - ts) <= max_delta:
                asset["place_key"] = nearest["place_key"]
                if asset["trip_key"] is None:
                    asset["trip_key"] = nearest["trip_key"]

    return list(cities_by_key.values()), list(places_by_key.values()), trips
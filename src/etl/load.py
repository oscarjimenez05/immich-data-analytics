from psycopg.rows import dict_row
from etl.db import get_target_conn


def _upsert_cameras(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO cameras (camera_id, make, model, device_category)
        VALUES (%(camera_id)s, %(make)s, %(model)s, %(device_category)s)
        ON CONFLICT (make, model) DO UPDATE
            SET device_category = EXCLUDED.device_category;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_stacks(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO stacks (stack_id, stack_type, created_at)
        VALUES (%(stack_id)s, %(stack_type)s, %(created_at)s)
        ON CONFLICT (stack_id) DO UPDATE
            SET stack_type = EXCLUDED.stack_type;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_cities(cur, rows: list[dict]) -> dict[tuple, int]:
    """Upserts cities and returns {(city_name, state_province, country_code): city_id}."""
    key_to_id: dict[tuple, int] = {}
    sql = """
        INSERT INTO cities (city_name, state_province, country_code, population)
        VALUES (%(city_name)s, %(state_province)s, %(country_code)s, %(population)s)
        ON CONFLICT (city_name, state_province, country_code) DO UPDATE
            SET population = COALESCE(EXCLUDED.population, cities.population)
        RETURNING city_id, city_name, state_province, country_code;
    """
    for row in rows:
        res = cur.execute(sql, row).fetchone()
        key = (res["city_name"], res["state_province"], res["country_code"])
        key_to_id[key] = res["city_id"]
    return key_to_id


def _upsert_places(cur, rows: list[dict], city_lookup: dict[tuple, int]) -> dict[str, int]:
    """Resolves city_id and returns {place_key: place_id}."""
    key_to_id: dict[str, int] = {}
    sql = """
        INSERT INTO places (city_id, poi_name, poi_category, home_distance_km)
        VALUES (%(city_id)s, %(poi_name)s, %(poi_category)s, %(home_distance_km)s)
        ON CONFLICT (city_id, poi_name, poi_category) DO UPDATE
            SET home_distance_km = EXCLUDED.home_distance_km
        RETURNING place_id;
    """
    for row in rows:
        city_id = row.get("city_id") or city_lookup.get(row.get("city_key"))
        if not city_id:
            continue
        payload = {
            "city_id": city_id,
            "poi_name": row.get("poi_name") or "Unnamed Location",
            "poi_category": row.get("poi_category"),
            "home_distance_km": row.get("home_distance_km"),
        }
        res = cur.execute(sql, payload).fetchone()
        natural_key = row.get("place_key") or (city_id, payload["poi_name"], payload["poi_category"])
        key_to_id[natural_key] = res["place_id"]
    return key_to_id


def _upsert_trips(cur, rows: list[dict]) -> dict[str, int]:
    """Upserts trips and returns {trip_key: trip_id}."""
    key_to_id: dict[str, int] = {}
    sql = """
        INSERT INTO trips (trip_name, start_date, end_date, primary_country, max_distance_km)
        VALUES (%(trip_name)s, %(start_date)s, %(end_date)s, %(primary_country)s, %(max_distance_km)s)
        RETURNING trip_id;
    """
    # Clear and re-insert trips cleanly on full re-runs so clustering stays deterministic
    cur.execute("TRUNCATE TABLE trips RESTART IDENTITY CASCADE;")
    for idx, row in enumerate(rows):
        res = cur.execute(sql, row).fetchone()
        natural_key = row.get("trip_key") or row.get("trip_name") or idx
        key_to_id[natural_key] = res["trip_id"]
    return key_to_id


def _upsert_weather(cur, rows: list[dict]) -> dict[tuple, int]:
    """Upserts weather_observations and returns {weather_key: weather_id}."""
    key_to_id: dict[tuple, int] = {}
    sql = """
        INSERT INTO weather_observations (
            observed_hour, grid_lat, grid_lon, condition_label,
            temp_celsius, precipitation_mm, is_golden_hour
        )
        VALUES (
            %(observed_hour)s, %(grid_lat)s, %(grid_lon)s, %(condition_label)s,
            %(temp_celsius)s, %(precipitation_mm)s, %(is_golden_hour)s
        )
        ON CONFLICT (observed_hour, grid_lat, grid_lon) DO UPDATE
            SET condition_label = EXCLUDED.condition_label,
                temp_celsius = EXCLUDED.temp_celsius,
                precipitation_mm = EXCLUDED.precipitation_mm,
                is_golden_hour = EXCLUDED.is_golden_hour
        RETURNING weather_id;
    """
    for row in rows:
        res = cur.execute(sql, row).fetchone()
        natural_key = row.get("weather_key") or (
            row["observed_hour"],
            round(float(row["grid_lat"]), 2),
            round(float(row["grid_lon"]), 2),
        )
        key_to_id[natural_key] = res["weather_id"]
    return key_to_id


def _upsert_assets(
    cur,
    rows: list[dict],
    place_lookup: dict,
    trip_lookup: dict,
    weather_lookup: dict,
) -> int:
    if not rows:
        return 0
    prepared = []
    for r in rows:
        row = dict(r)
        if not row.get("place_id") and row.get("place_key") in place_lookup:
            row["place_id"] = place_lookup[row["place_key"]]
        if not row.get("trip_id") and row.get("trip_key") in trip_lookup:
            row["trip_id"] = trip_lookup[row["trip_key"]]
        if not row.get("weather_id") and row.get("weather_key") in weather_lookup:
            row["weather_id"] = weather_lookup[row["weather_key"]]
        row.setdefault("place_id", None)
        row.setdefault("trip_id", None)
        row.setdefault("weather_id", None)
        prepared.append(row)

    sql = """
        INSERT INTO assets (
            asset_id, camera_id, stack_id, place_id, trip_id, weather_id,
            original_file_name, mime_type, file_size_bytes, width, height,
            duration_ms, captured_at, latitude, longitude,
            focal_length_mm, f_number, iso, exposure_time_sec,
            is_favorite, visibility
        )
        VALUES (
            %(asset_id)s, %(camera_id)s, %(stack_id)s, %(place_id)s, %(trip_id)s, %(weather_id)s,
            %(original_file_name)s, %(mime_type)s, %(file_size_bytes)s, %(width)s, %(height)s,
            %(duration_ms)s, %(captured_at)s, %(latitude)s, %(longitude)s,
            %(focal_length_mm)s, %(f_number)s, %(iso)s, %(exposure_time_sec)s,
            %(is_favorite)s, %(visibility)s
        )
        ON CONFLICT (asset_id) DO UPDATE SET
            camera_id = EXCLUDED.camera_id,
            stack_id = EXCLUDED.stack_id,
            place_id = COALESCE(EXCLUDED.place_id, assets.place_id),
            trip_id = COALESCE(EXCLUDED.trip_id, assets.trip_id),
            weather_id = COALESCE(EXCLUDED.weather_id, assets.weather_id),
            is_favorite = EXCLUDED.is_favorite,
            visibility = EXCLUDED.visibility;
    """
    cur.executemany(sql, prepared)
    return len(prepared)


def _upsert_people(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO people (
            person_id, person_group_id, full_name, birth_date,
            relationship_tier, is_shared, is_hidden
        )
        VALUES (
            %(person_id)s, %(person_group_id)s, %(full_name)s, %(birth_date)s,
            %(relationship_tier)s, %(is_shared)s, %(is_hidden)s
        )
        ON CONFLICT (person_id) DO UPDATE SET
            full_name = EXCLUDED.full_name,
            birth_date = EXCLUDED.birth_date,
            is_shared = EXCLUDED.is_shared,
            is_hidden = EXCLUDED.is_hidden;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_faces(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO faces (face_id, asset_id, person_id, box_width, box_height, is_foreground)
        VALUES (%(face_id)s, %(asset_id)s, %(person_id)s, %(box_width)s, %(box_height)s, %(is_foreground)s)
        ON CONFLICT (face_id) DO UPDATE SET
            person_id = EXCLUDED.person_id,
            is_foreground = EXCLUDED.is_foreground;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_memories(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO memories (memory_id, celebrated_person_id, memory_type, title, memory_date, is_saved)
        VALUES (%(memory_id)s, %(celebrated_person_id)s, %(memory_type)s, %(title)s, %(memory_date)s, %(is_saved)s)
        ON CONFLICT (memory_id) DO UPDATE SET
            title = EXCLUDED.title,
            is_saved = EXCLUDED.is_saved;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_memory_assets(cur, rows: list[dict]) -> int:
    if not rows:
        return 0
    sql = """
        INSERT INTO memory_assets (memory_id, asset_id, is_cover_asset)
        VALUES (%(memory_id)s, %(asset_id)s, %(is_cover_asset)s)
        ON CONFLICT (memory_id, asset_id) DO NOTHING;
    """
    cur.executemany(sql, rows)
    return len(rows)


def _upsert_tags(cur, rows: list[dict]) -> dict[tuple, int]:
    key_to_id: dict[tuple, int] = {}
    sql = """
        INSERT INTO tags (tag_name, parent_category, tag_source)
        VALUES (%(tag_name)s, %(parent_category)s, %(tag_source)s)
        ON CONFLICT (tag_name, tag_source) DO UPDATE
            SET parent_category = EXCLUDED.parent_category
        RETURNING tag_id, tag_name, tag_source;
    """
    for row in rows:
        res = cur.execute(sql, row).fetchone()
        natural_key = row.get("tag_key") or (res["tag_name"], res["tag_source"])
        key_to_id[natural_key] = res["tag_id"]
    return key_to_id


def _upsert_asset_tags(cur, rows: list[dict], tag_lookup: dict) -> int:
    prepared = []
    for r in rows:
        tag_id = r.get("tag_id") or tag_lookup.get(r.get("tag_key"))
        if not tag_id:
            continue
        prepared.append({
            "asset_id": r["asset_id"],
            "tag_id": tag_id,
            "confidence_score": r.get("confidence_score"),
        })
    if not prepared:
        return 0
    sql = """
        INSERT INTO asset_tags (asset_id, tag_id, confidence_score)
        VALUES (%(asset_id)s, %(tag_id)s, %(confidence_score)s)
        ON CONFLICT (asset_id, tag_id) DO UPDATE
            SET confidence_score = EXCLUDED.confidence_score;
    """
    cur.executemany(sql, prepared)
    return len(prepared)


def _upsert_ocr_entities(cur, rows: list[dict]) -> dict[tuple, int]:
    key_to_id: dict[tuple, int] = {}
    sql = """
        INSERT INTO ocr_entities (entity_text, entity_type)
        VALUES (%(entity_text)s, %(entity_type)s)
        ON CONFLICT (entity_text, entity_type) DO UPDATE
            SET entity_text = EXCLUDED.entity_text
        RETURNING ocr_entity_id, entity_text, entity_type;
    """
    for row in rows:
        res = cur.execute(sql, row).fetchone()
        natural_key = row.get("ocr_key") or (res["entity_text"], res["entity_type"])
        key_to_id[natural_key] = res["ocr_entity_id"]
    return key_to_id


def _upsert_ocr_mentions(cur, rows: list[dict], ocr_lookup: dict) -> int:
    prepared = []
    for r in rows:
        eid = r.get("ocr_entity_id") or ocr_lookup.get(r.get("ocr_key"))
        if not eid:
            continue
        prepared.append({
            "asset_id": r["asset_id"],
            "ocr_entity_id": eid,
            "raw_snippet": r.get("raw_snippet"),
            "ocr_confidence": r.get("ocr_confidence"),
        })
    if not prepared:
        return 0
    sql = """
        INSERT INTO asset_ocr_mentions (asset_id, ocr_entity_id, raw_snippet, ocr_confidence)
        VALUES (%(asset_id)s, %(ocr_entity_id)s, %(raw_snippet)s, %(ocr_confidence)s)
        ON CONFLICT (asset_id, ocr_entity_id) DO UPDATE
            SET raw_snippet = EXCLUDED.raw_snippet,
                ocr_confidence = EXCLUDED.ocr_confidence;
    """
    cur.executemany(sql, prepared)
    return len(prepared)


def load_all(enriched_data: dict[str, list[dict]]) -> dict[str, int]:
    """Loads all 15 tables in dependency order inside a single transaction."""
    counts: dict[str, int] = {}
    with get_target_conn() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # 1:N Dimensions
            counts["cameras"] = _upsert_cameras(cur, enriched_data.get("cameras", []))
            counts["stacks"] = _upsert_stacks(cur, enriched_data.get("stacks", []))

            city_lookup = _upsert_cities(cur, enriched_data.get("cities", []))
            counts["cities"] = len(city_lookup)

            place_lookup = _upsert_places(cur, enriched_data.get("places", []), city_lookup)
            counts["places"] = len(place_lookup)

            trip_lookup = _upsert_trips(cur, enriched_data.get("trips", []))
            counts["trips"] = len(trip_lookup)

            weather_lookup = _upsert_weather(cur, enriched_data.get("weather_observations", []))
            counts["weather_observations"] = len(weather_lookup)

            # Central Fact Table
            counts["assets"] = _upsert_assets(
                cur,
                enriched_data.get("assets", []),
                place_lookup,
                trip_lookup,
                weather_lookup,
            )

            # Entities & M:N Junctions
            counts["people"] = _upsert_people(cur, enriched_data.get("people", []))
            counts["faces"] = _upsert_faces(cur, enriched_data.get("faces", []))
            counts["memories"] = _upsert_memories(cur, enriched_data.get("memories", []))
            counts["memory_assets"] = _upsert_memory_assets(cur, enriched_data.get("memory_assets", []))

            tag_lookup = _upsert_tags(cur, enriched_data.get("tags", []))
            counts["tags"] = len(tag_lookup)
            counts["asset_tags"] = _upsert_asset_tags(cur, enriched_data.get("asset_tags", []), tag_lookup)

            ocr_lookup = _upsert_ocr_entities(cur, enriched_data.get("ocr_entities", []))
            counts["ocr_entities"] = len(ocr_lookup)
            counts["asset_ocr_mentions"] = _upsert_ocr_mentions(
                cur, enriched_data.get("asset_ocr_mentions", []), ocr_lookup
            )
        conn.commit()
    return counts
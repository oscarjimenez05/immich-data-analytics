from datetime import datetime, timezone
import httpx
import pytest

from etl import config, db, extract
from etl.enrich import geo_trips, ocr, weather

pytestmark = pytest.mark.live


def test_live_immich_source_connection_and_owner_exists():
    """Verifies Tailscale/NAS Postgres connection and that IMMICH_OWNER_EMAIL exists."""
    with db.get_source_conn() as conn:
        user = conn.execute(
            'SELECT id, email FROM "user" WHERE email = %(email)s',
            {"email": config.IMMICH_OWNER_EMAIL},
        ).fetchone()
        assert user is not None, f"Owner '{config.IMMICH_OWNER_EMAIL}' not found in Immich."


def test_live_immich_extract_queries_match_schema():
    """
    Runs every extraction function against your real Immich instance to catch
    any column-name mismatches on your exact Immich version.
    """
    with db.get_source_conn() as conn:
        assets = extract.fetch_user_assets(conn)
        stacks = extract.fetch_user_stacks(conn)
        people = extract.fetch_user_people(conn)
        faces = extract.fetch_user_faces(conn)
        memories = extract.fetch_user_memories(conn)
        tags = extract.fetch_user_tags(conn)
        ocr_rows = extract.fetch_user_ocr(conn)

    assert isinstance(assets, list) and len(assets) > 0, "Expected at least 1 asset for owner."
    assert isinstance(stacks, list)
    assert isinstance(people, list)
    assert isinstance(faces, list)
    assert "memories" in memories and "memory_assets" in memories
    assert "tags" in tags and "asset_tags" in tags
    assert isinstance(ocr_rows, list)


def test_live_target_db_connection_and_all_15_tables_exist():
    """Verifies local Docker Postgres is up and tables.ddl has been applied."""
    expected_tables = {
        "cameras", "stacks", "cities", "places", "trips", "weather_observations",
        "assets", "people", "faces", "memories", "memory_assets",
        "tags", "asset_tags", "ocr_entities", "asset_ocr_mentions",
    }
    with db.get_target_conn() as conn:
        rows = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            """
        ).fetchall()
    existing = {r["table_name"] for r in rows}
    missing = expected_tables - existing
    assert not missing, f"Missing tables in target DB (run tables.ddl first): {sorted(missing)}"


def test_live_nominatim_user_agent_accepted():
    """Verifies OSM_USER_AGENT is accepted by Nominatim (no HTTP 403)."""
    with httpx.Client(timeout=15.0) as client:
        res = geo_trips._lookup_nominatim(client, 42.444, -76.502, cache={})
    assert res.get("city_name"), "Nominatim returned empty city_name (check OSM_USER_AGENT)."
    assert res.get("country_code") == "US"


def test_live_open_meteo_geocoding_population():
    """Verifies Open-Meteo Geocoding API returns city population."""
    with httpx.Client(timeout=15.0) as client:
        pop = geo_trips._lookup_city_population(client, "New York", "US", cache={})
    assert isinstance(pop, int) and pop > 1_000_000


def test_live_open_meteo_historical_weather():
    """Verifies Open-Meteo Archive API returns hourly weather + golden hour."""
    with httpx.Client(timeout=20.0) as client:
        hours_map = weather._fetch_month_grid(client, 42.45, -76.50, 2024, 6, cache={})
    assert "2024-06-15T12:00" in hours_map
    sample = hours_map["2024-06-15T12:00"]
    assert sample["temp_celsius"] is not None
    assert isinstance(sample["is_golden_hour"], bool)


def test_live_spacy_model_loaded():
    """Verifies en_core_web_sm is installed and extracts entities."""
    entities = ocr._extract_entities_from_text("Total: $14.50 at Starbucks in Seattle")
    types = {etype for _, etype, _ in entities}
    assert "FINANCIAL_TOTAL" in types
    assert "ORGANIZATION" in types or "LOCATION_TEXT" in types
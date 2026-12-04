import uuid
from datetime import datetime, timedelta, timezone
from etl.enrich import geo_trips


class _FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, call_log):
        self.call_log = call_log

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, params=None, headers=None):
        self.call_log.append((url, params))
        if "nominatim" in url:
            lat = float(params["lat"])
            if lat > 41.0:
                return _FakeResp({
                    "name": "Cornell",
                    "type": "university",
                    "address": {"city": "Ithaca", "state": "New York", "country_code": "us"},
                })
            return _FakeResp({
                "name": "Central Park",
                "type": "park",
                "address": {"city": "New York", "state": "New York", "country_code": "us"},
            })
        if "geocoding-api.open-meteo.com" in url:
            pop = 32000 if params["name"] == "Ithaca" else 8800000
            return _FakeResp({"results": [{"country_code": "US", "population": pop}]})
        return _FakeResp({}, status_code=404)


def test_haversine_km_accuracy():
    assert geo_trips.haversine_km(42.44, -76.50, 42.44, -76.50) == 0.0
    # 1 degree of latitude is ~111.19 km
    assert 110.5 <= geo_trips.haversine_km(42.0, -76.5, 43.0, -76.5) <= 111.5


def test_places_dedup_and_trip_clustering(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(geo_trips, "NOMINATIM_CACHE_PATH", tmp_path / "nom.json")
    monkeypatch.setattr(geo_trips, "CITY_POP_CACHE_PATH", tmp_path / "pop.json")
    monkeypatch.setattr(geo_trips, "HOME_LATITUDE", 42.4439)
    monkeypatch.setattr(geo_trips, "HOME_LONGITUDE", -76.5019)
    monkeypatch.setattr(geo_trips, "TRIP_DISTANCE_THRESHOLD_KM", 50.0)
    monkeypatch.setattr(geo_trips.time, "sleep", lambda _: None)
    monkeypatch.setattr(geo_trips.httpx, "Client", lambda **kw: _FakeClient(calls))

    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    a_home = {"asset_id": uuid.uuid4(), "latitude": 42.4441, "longitude": -76.5021, "captured_at": t0, "place_key": None, "trip_key": None}
    # Two NYC photos within same 0.001° bucket -> should share 1 Nominatim lookup & 1 Trip
    a_nyc1 = {"asset_id": uuid.uuid4(), "latitude": 40.7812, "longitude": -73.9665, "captured_at": t0 + timedelta(hours=5), "place_key": None, "trip_key": None}
    a_nyc2 = {"asset_id": uuid.uuid4(), "latitude": 40.7814, "longitude": -73.9664, "captured_at": t0 + timedelta(hours=8), "place_key": None, "trip_key": None}
    # Gap > 48h later in NYC -> triggers a second trip
    a_nyc3 = {"asset_id": uuid.uuid4(), "latitude": 40.7812, "longitude": -73.9665, "captured_at": t0 + timedelta(hours=70), "place_key": None, "trip_key": None}
    # No-GPS asset with manual Trip/Iceland tag
    a_manual = {"asset_id": uuid.uuid4(), "latitude": None, "longitude": None, "captured_at": t0 + timedelta(days=10), "place_key": None, "trip_key": None}

    tags = [{"tag_name": "Iceland", "parent_category": "Trip", "tag_source": "USER"}]
    asset_tags = [{"asset_id": a_manual["asset_id"], "tag_key": ("Iceland", "USER")}]

    cities, places, trips = geo_trips.enrich_places_and_trips(
        [a_home, a_nyc1, a_nyc2, a_nyc3, a_manual], asset_tags, tags
    )

    nominatim_calls = [c for c in calls if "nominatim" in c[0]]
    assert len(nominatim_calls) == 2  # Ithaca once, NYC once (deduplicated)
    assert len(cities) == 2
    assert len(places) == 2
    assert a_home["trip_key"] is None
    assert a_nyc1["trip_key"] == a_nyc2["trip_key"] == "trip_1"
    assert a_nyc3["trip_key"] == "trip_2"
    assert a_manual["trip_key"] == "trip_manual_iceland"
    assert len(trips) == 3
    assert (tmp_path / "nom.json").exists()

def test_ungeotagged_inherits_nearest_place_and_trip_within_two_hours(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(geo_trips, "NOMINATIM_CACHE_PATH", tmp_path / "nom.json")
    monkeypatch.setattr(geo_trips, "CITY_POP_CACHE_PATH", tmp_path / "pop.json")
    monkeypatch.setattr(geo_trips, "HOME_LATITUDE", -48.8767)
    monkeypatch.setattr(geo_trips, "HOME_LONGITUDE", -123.3933)
    monkeypatch.setattr(geo_trips, "TRIP_DISTANCE_THRESHOLD_KM", 50.0)
    monkeypatch.setattr(geo_trips.time, "sleep", lambda _: None)
    monkeypatch.setattr(geo_trips.httpx, "Client", lambda **kw: _FakeClient(calls))

    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)

    # Geotagged anchors: Home at 10:00, NYC (trip_1) at 13:00
    a_home = {
        "asset_id": uuid.uuid4(), "latitude": -48.8769, "longitude": -123.3931,
        "captured_at": t0, "place_key": None, "trip_key": None,
    }
    a_nyc = {
        "asset_id": uuid.uuid4(), "latitude": 40.7812, "longitude": -73.9665,
        "captured_at": t0 + timedelta(hours=3), "place_key": None, "trip_key": None,
    }

    # 1. Dedicated cam 30m after Home (and 2h30m before NYC) -> inherits Home (no trip)
    cam_near_home = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0 + timedelta(minutes=30), "place_key": None, "trip_key": None,
    }
    # 2. Dedicated cam 45m before NYC (and 2h15m after Home) -> inherits NYC + trip_1
    cam_before_nyc = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0 + timedelta(hours=2, minutes=15), "place_key": None, "trip_key": None,
    }
    # 3. Dedicated cam exactly 2h00m after NYC -> boundary inclusive, inherits NYC + trip_1
    cam_at_boundary = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0 + timedelta(hours=5), "place_key": None, "trip_key": None,
    }
    # 4. Dedicated cam 2h01m after NYC -> outside window, remains None
    cam_outside = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0 + timedelta(hours=5, minutes=1), "place_key": None, "trip_key": None,
    }

    geo_trips.enrich_places_and_trips(
        [a_home, a_nyc, cam_near_home, cam_before_nyc, cam_at_boundary, cam_outside],
        asset_tags=[],
        tags=[],
    )

    assert cam_near_home["place_key"] == a_home["place_key"]
    assert cam_near_home["trip_key"] is None

    assert cam_before_nyc["place_key"] == a_nyc["place_key"]
    assert cam_before_nyc["trip_key"] == "trip_1"

    assert cam_at_boundary["place_key"] == a_nyc["place_key"]
    assert cam_at_boundary["trip_key"] == "trip_1"

    assert cam_outside["place_key"] is None
    assert cam_outside["trip_key"] is None

    # Ensure raw GPS coordinates were never fabricated
    assert cam_before_nyc["latitude"] is None
    assert cam_before_nyc["longitude"] is None


def test_ungeotagged_preserves_manual_trip_tag_when_inheriting_place(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(geo_trips, "NOMINATIM_CACHE_PATH", tmp_path / "nom.json")
    monkeypatch.setattr(geo_trips, "CITY_POP_CACHE_PATH", tmp_path / "pop.json")
    monkeypatch.setattr(geo_trips, "HOME_LATITUDE", -48.8767)
    monkeypatch.setattr(geo_trips, "HOME_LONGITUDE", -123.3933)
    monkeypatch.setattr(geo_trips, "TRIP_DISTANCE_THRESHOLD_KM", 50.0)
    monkeypatch.setattr(geo_trips.time, "sleep", lambda _: None)
    monkeypatch.setattr(geo_trips.httpx, "Client", lambda **kw: _FakeClient(calls))

    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    a_nyc = {
        "asset_id": uuid.uuid4(), "latitude": 40.7812, "longitude": -73.9665,
        "captured_at": t0, "place_key": None, "trip_key": None,
    }
    a_manual = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0 + timedelta(minutes=15), "place_key": None, "trip_key": None,
    }

    tags = [{"tag_name": "Graduation", "parent_category": "Trip", "tag_source": "USER"}]
    asset_tags = [{"asset_id": a_manual["asset_id"], "tag_key": ("Graduation", "USER")}]

    geo_trips.enrich_places_and_trips([a_nyc, a_manual], asset_tags, tags)

    # Inherits nearby place_key, but keeps its explicit manual trip_key
    assert a_manual["place_key"] == a_nyc["place_key"]
    assert a_manual["trip_key"] == "trip_manual_graduation"


def test_all_ungeotagged_assets_handled_gracefully(monkeypatch, tmp_path):
    monkeypatch.setattr(geo_trips, "NOMINATIM_CACHE_PATH", tmp_path / "nom.json")
    monkeypatch.setattr(geo_trips, "CITY_POP_CACHE_PATH", tmp_path / "pop.json")
    monkeypatch.setattr(geo_trips.httpx, "Client", lambda **kw: _FakeClient([]))

    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    a_only = {
        "asset_id": uuid.uuid4(), "latitude": None, "longitude": None,
        "captured_at": t0, "place_key": None, "trip_key": None,
    }

    cities, places, trips = geo_trips.enrich_places_and_trips([a_only], [], [])
    assert cities == []
    assert places == []
    assert trips == []
    assert a_only["place_key"] is None
    assert a_only["trip_key"] is None
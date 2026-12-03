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
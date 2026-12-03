import uuid
from datetime import datetime, timezone
from etl.enrich import weather


class _FakeResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class _FakeWeatherClient:
    def __init__(self, call_log):
        self.call_log = call_log

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, params=None):
        self.call_log.append(params)
        return _FakeResp({
            "daily": {
                "time": ["2024-06-15"],
                "sunrise": ["2024-06-15T09:30"],
                "sunset": ["2024-06-15T23:50"],
            },
            "hourly": {
                "time": ["2024-06-15T10:00", "2024-06-15T16:00"],
                "temperature_2m": [18.4, 25.1],
                "precipitation": [0.0, 2.35],
                "weather_code": [0, 63],
            },
        })


def test_snap_grid_rounds_to_0_05():
    assert weather._snap_grid(42.444) == 42.45
    assert weather._snap_grid(-76.512) == -76.5


def test_enrich_weather_batches_month_and_detects_golden_hour(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(weather, "WEATHER_CACHE_PATH", tmp_path / "weather.json")
    monkeypatch.setattr(weather.httpx, "Client", lambda **kw: _FakeWeatherClient(calls))

    # 10:15 UTC is 45m after 09:30 sunrise -> golden hour = True
    a_sunrise = {
        "asset_id": uuid.uuid4(),
        "latitude": 42.444,
        "longitude": -76.501,
        "captured_at": datetime(2024, 6, 15, 10, 15, tzinfo=timezone.utc),
        "weather_key": None,
    }
    # 16:40 UTC is midday -> golden hour = False, Rain
    a_noon = {
        "asset_id": uuid.uuid4(),
        "latitude": 42.446,
        "longitude": -76.499,
        "captured_at": datetime(2024, 6, 15, 16, 40, tzinfo=timezone.utc),
        "weather_key": None,
    }
    # Today's date is inside Open-Meteo's 5-day archive lag -> safely skipped
    a_today = {
        "asset_id": uuid.uuid4(),
        "latitude": 42.444,
        "longitude": -76.501,
        "captured_at": datetime.now(timezone.utc),
        "weather_key": None,
    }

    observations = weather.enrich_weather([a_sunrise, a_noon, a_today])

    assert len(calls) == 1  # Both 2024-06-15 assets batched into 1 HTTP request
    assert len(observations) == 2
    by_key = {o["weather_key"]: o for o in observations}

    obs_sun = by_key[a_sunrise["weather_key"]]
    assert obs_sun["is_golden_hour"] is True
    assert obs_sun["condition_label"] == "Clear"
    assert obs_sun["temp_celsius"] == 18.4

    obs_noon = by_key[a_noon["weather_key"]]
    assert obs_noon["is_golden_hour"] is False
    assert obs_noon["condition_label"] == "Rain"
    assert obs_noon["precipitation_mm"] == 2.35

    assert a_today["weather_key"] is None
import calendar
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

from etl.config import CACHE_DIR

WEATHER_CACHE_PATH = CACHE_DIR / "open_meteo_cache.json"

WMO_LABELS = {
    0: "Clear",
    1: "Mainly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime Fog",
    51: "Light Drizzle",
    53: "Drizzle",
    55: "Heavy Drizzle",
    61: "Light Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Light Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Rain Showers",
    81: "Rain Showers",
    82: "Heavy Showers",
    95: "Thunderstorm",
    96: "Thunderstorm Hail",
    99: "Severe Thunderstorm",
}

GOLDEN_HOUR_WMO_CODES = {0, 1, 2}  # Clear, Mainly Clear, Partly Cloudy
GOLDEN_HOUR_LABELS = {"Clear", "Mainly Clear", "Partly Cloudy"}


def _snap_grid(coord: float) -> float:
    """Rounds to 0.05° (~5.5 km) grid, fitting NUMERIC(5, 2)."""
    return round(round(coord * 20) / 20, 2)


def _load_cache() -> dict:
    if WEATHER_CACHE_PATH.exists():
        return json.loads(WEATHER_CACHE_PATH.read_text(encoding="utf-8"))
    return {}


def _save_cache(cache: dict) -> None:
    WEATHER_CACHE_PATH.write_text(json.dumps(cache), encoding="utf-8")


def _fetch_month_grid(
    client: httpx.Client,
    grid_lat: float,
    grid_lon: float,
    year: int,
    month: int,
    cache: dict,
) -> dict:
    batch_key = f"{grid_lat:.2f},{grid_lon:.2f},{year:04d}-{month:02d}"
    if batch_key in cache:
        return cache[batch_key]

    last_day = calendar.monthrange(year, month)[1]
    start_date = f"{year:04d}-{month:02d}-01"
    # Open-Meteo archive lags ~5 days behind today
    max_archive_date = (datetime.now(timezone.utc) - timedelta(days=5)).date()
    end_dt = min(datetime(year, month, last_day).date(), max_archive_date)
    if end_dt < datetime(year, month, 1).date():
        return {}

    try:
        resp = client.get(
            "https://archive-api.open-meteo.com/v1/archive",
            params={
                "latitude": grid_lat,
                "longitude": grid_lon,
                "start_date": start_date,
                "end_date": end_dt.isoformat(),
                "hourly": "temperature_2m,precipitation,weather_code",
                "daily": "sunrise,sunset",
                "timezone": "UTC",
            },
        )
        if resp.status_code == 200:
            data = resp.json()
            hourly = data.get("hourly") or {}
            daily = data.get("daily") or {}

            sun_by_day: dict[str, tuple[datetime | None, datetime | None]] = {}
            for d_str, sr, ss in zip(
                daily.get("time") or [],
                daily.get("sunrise") or [],
                daily.get("sunset") or [],
            ):
                sr_dt = datetime.fromisoformat(sr).replace(tzinfo=timezone.utc) if sr else None
                ss_dt = datetime.fromisoformat(ss).replace(tzinfo=timezone.utc) if ss else None
                sun_by_day[d_str] = (sr_dt, ss_dt)

            hours_map = {}
            for ts, temp, precip, code in zip(
                hourly.get("time") or [],
                hourly.get("temperature_2m") or [],
                hourly.get("precipitation") or [],
                hourly.get("weather_code") or [],
            ):
                hour_dt = datetime.fromisoformat(ts).replace(tzinfo=timezone.utc)
                sr_dt, ss_dt = sun_by_day.get(ts[:10], (None, None))
                is_clear_sky = (
                        code in GOLDEN_HOUR_WMO_CODES
                        and (precip is None or float(precip) == 0.0)
                )
                is_golden = False
                if is_clear_sky:
                    if sr_dt and abs((hour_dt - sr_dt).total_seconds()) <= 3600:
                        is_golden = True
                    elif ss_dt and abs((hour_dt - ss_dt).total_seconds()) <= 3600:
                        is_golden = True
                hours_map[ts] = {
                    "condition_label": WMO_LABELS.get(code, "Other") if code is not None else None,
                    "temp_celsius": round(float(temp), 1) if temp is not None else None,
                    "precipitation_mm": max(0.0, round(float(precip), 2)) if precip is not None else None,
                    "is_golden_hour": is_golden,
                }

            cache[batch_key] = hours_map
            return hours_map
    except httpx.HTTPError:
        pass

    return {}


def enrich_weather(assets: list[dict], on_progress=None) -> list[dict]:
    """
    Fetches deduplicated hourly weather observations and stamps weather_key onto assets.
    """
    cache = _load_cache()
    batches: dict[tuple[float, float, int, int], list[dict]] = defaultdict(list)

    for asset in assets:
        if asset["latitude"] is None or asset["longitude"] is None:
            continue
        utc_dt = asset["captured_at"].astimezone(timezone.utc)
        grid_lat = _snap_grid(asset["latitude"])
        grid_lon = _snap_grid(asset["longitude"])
        batches[(grid_lat, grid_lon, utc_dt.year, utc_dt.month)].append(asset)

    observations_by_key: dict[tuple, dict] = {}
    total_batches = len(batches)

    if on_progress:
        on_progress(0, max(total_batches, 1), f"Fetching {total_batches} monthly weather grids...")

    with httpx.Client(timeout=20.0) as client:
        for idx, ((grid_lat, grid_lon, year, month), group) in enumerate(batches.items(), start=1):
            hours_map = _fetch_month_grid(client, grid_lat, grid_lon, year, month, cache)

            if idx % 10 == 0:
                _save_cache(cache)

            if on_progress:
                on_progress(
                    idx,
                    total_batches,
                    f"Weather batch {idx}/{total_batches} ({year}-{month:02d} @ {grid_lat},{grid_lon})",
                )

            if not hours_map:
                continue

            for asset in group:
                utc_hour = asset["captured_at"].astimezone(timezone.utc).replace(
                    minute=0, second=0, microsecond=0
                )
                iso_key = utc_hour.strftime("%Y-%m-%dT%H:00")
                obs = hours_map.get(iso_key)
                if not obs:
                    continue

                w_key = (utc_hour, grid_lat, grid_lon)
                is_golden = (
                        bool(obs["is_golden_hour"])
                        and obs["condition_label"] in GOLDEN_HOUR_LABELS
                        and (obs["precipitation_mm"] or 0.0) == 0.0
                )
                if w_key not in observations_by_key:
                    observations_by_key[w_key] = {
                        "weather_key": w_key,
                        "observed_hour": utc_hour,
                        "grid_lat": grid_lat,
                        "grid_lon": grid_lon,
                        "condition_label": obs["condition_label"],
                        "temp_celsius": obs["temp_celsius"],
                        "precipitation_mm": obs["precipitation_mm"],
                        "is_golden_hour": is_golden,
                    }
                asset["weather_key"] = w_key

    _save_cache(cache)
    return list(observations_by_key.values())
from etl.enrich.core import enrich_core_entities
from etl.enrich.geo_trips import enrich_places_and_trips
from etl.enrich.ocr import enrich_ocr
from etl.enrich.weather import enrich_weather


def enrich_all(
    snapshot: dict[str, list[dict]],
    *,
    skip_external_apis: bool = False,
    skip_ocr: bool = False,
) -> dict[str, list[dict]]:
    """
    Transforms a raw extract_all() snapshot into schema-ready payloads for all 15 tables.
    Set skip_external_apis=True for fast dry-runs without hitting Nominatim/Open-Meteo.
    """
    data = enrich_core_entities(snapshot)
    assets = data["assets"]

    if skip_external_apis:
        data["cities"] = []
        data["places"] = []
        data["trips"] = []
        data["weather_observations"] = []
    else:
        cities, places, trips = enrich_places_and_trips(
            assets, data["asset_tags"], data["tags"]
        )
        data["cities"] = cities
        data["places"] = places
        data["trips"] = trips
        data["weather_observations"] = enrich_weather(assets)

    if skip_ocr:
        data["ocr_entities"] = []
        data["asset_ocr_mentions"] = []
    else:
        valid_ids = {a["asset_id"] for a in assets}
        entities, mentions = enrich_ocr(snapshot["ocr"], valid_ids)
        data["ocr_entities"] = entities
        data["asset_ocr_mentions"] = mentions

    # Strip internal _exif_* helper keys before passing to load.py
    for a in assets:
        a.pop("_exif_city", None)
        a.pop("_exif_state", None)
        a.pop("_exif_country", None)

    return data
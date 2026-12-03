from etl.enrich.core import enrich_core_entities
from etl.enrich.geo_trips import enrich_places_and_trips
from etl.enrich.ocr import enrich_ocr
from etl.enrich.weather import enrich_weather


def enrich_all(
    snapshot: dict[str, list[dict]],
    *,
    skip_external_apis: bool = False,
    skip_ocr: bool = False,
    on_core_done=None,
    on_geo_progress=None,
    on_weather_progress=None,
    on_ocr_progress=None,
) -> dict[str, list[dict]]:
    """
    Transforms a raw extract_all() snapshot into schema-ready payloads for all 15 tables.
    """
    data = enrich_core_entities(snapshot)
    assets = data["assets"]
    if on_core_done:
        on_core_done(data)

    if skip_external_apis:
        data["cities"] = []
        data["places"] = []
        data["trips"] = []
        data["weather_observations"] = []
    else:
        cities, places, trips = enrich_places_and_trips(
            assets, data["asset_tags"], data["tags"], on_progress=on_geo_progress
        )
        data["cities"] = cities
        data["places"] = places
        data["trips"] = trips
        data["weather_observations"] = enrich_weather(assets, on_progress=on_weather_progress)

    if skip_ocr:
        data["ocr_entities"] = []
        data["asset_ocr_mentions"] = []
    else:
        valid_ids = {a["asset_id"] for a in assets}
        entities, mentions = enrich_ocr(snapshot["ocr"], valid_ids, on_progress=on_ocr_progress)
        data["ocr_entities"] = entities
        data["asset_ocr_mentions"] = mentions

    for a in assets:
        a.pop("_exif_city", None)
        a.pop("_exif_state", None)
        a.pop("_exif_country", None)

    return data
import uuid
from datetime import datetime, timezone
from etl import enrich


def _minimal_snapshot():
    return {
        "assets": [
            {
                "asset_id": uuid.uuid4(),
                "original_file_name": "IMG_1.jpg",
                "original_mime_type": "image/jpeg",
                "asset_type": "IMAGE",
                "file_created_at": datetime(2025, 1, 1, tzinfo=timezone.utc),
                "is_favorite": False,
                "visibility": "timeline",
                "file_size_bytes": 1024,
                "city": "Ithaca",
                "state": "NY",
                "country": "US",
            }
        ],
        "stacks": [],
        "people": [],
        "faces": [],
        "memories": [],
        "memory_assets": [],
        "tags": [],
        "asset_tags": [],
        "ocr": [],
    }


def test_enrich_all_skip_flags_and_strips_internal_exif_keys():
    res = enrich.enrich_all(_minimal_snapshot(), skip_external_apis=True, skip_ocr=True)

    expected_tables = {
        "cameras", "stacks", "cities", "places", "trips", "weather_observations",
        "assets", "people", "faces", "memories", "memory_assets",
        "tags", "asset_tags", "ocr_entities", "asset_ocr_mentions",
    }
    assert set(res.keys()) == expected_tables
    assert res["cities"] == []
    assert res["weather_observations"] == []
    assert res["ocr_entities"] == []

    asset = res["assets"][0]
    assert "_exif_city" not in asset
    assert "_exif_state" not in asset
    assert "_exif_country" not in asset
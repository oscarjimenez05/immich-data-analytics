import uuid
from datetime import datetime, timedelta, timezone
import pytest
from etl.enrich.core import (
    classify_device_category,
    classify_stack,
    enrich_core_entities,
    normalize_camera,
    parse_duration_ms,
    parse_exposure_seconds,
    sanitize_coords,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1/125", 0.008),
        ("1/1000s", 0.001),
        (0.5, 0.5),
        ("0", None),
        ("-0.1", None),
        ("1/0", None),
        ("not-a-number", None),
        (None, None),
    ],
)
def test_parse_exposure_seconds(raw, expected):
    assert parse_exposure_seconds(raw) == expected


def test_parse_duration_ms_enforces_video_only_check():
    assert parse_duration_ms("0:01:30.500", "video/mp4") == 90500
    assert parse_duration_ms("0:00:00.000", "video/mp4") is None
    # Non-video assets must return None to satisfy DDL CHECK constraint
    assert parse_duration_ms("0:00:05.000", "image/jpeg") is None
    assert parse_duration_ms("invalid", "video/mp4") is None


def test_sanitize_coords():
    assert sanitize_coords(42.4439614, -76.5018807) == (42.443961, -76.501881)
    assert sanitize_coords(0.0, 0.0) == (None, None)
    assert sanitize_coords(42.4, None) == (None, None)
    assert sanitize_coords(95.0, 10.0) == (None, None)


def test_camera_normalization_is_deterministic_and_categorized():
    c1 = normalize_camera("Apple", "iPhone 15 Pro")
    c2 = normalize_camera("  apple ", "iphone 15 pro")
    c3 = normalize_camera("Apple Computer Inc. ", "iphone 15 pro")
    assert c1["camera_id"] == c2["camera_id"] == c3["camera_id"]
    assert c1["device_category"] == "Smartphone"

    c4 = normalize_camera("Kodak", "DRAGON 13")
    c5 = normalize_camera("EASTMAN KODAK COMPANY", "DRAGON 13")
    c6 = normalize_camera("OLYMPUS", "DRAGON 13")
    c7 = normalize_camera("OLYMPUS CORPORATION", "DRAGON 13")
    c8 = normalize_camera("OLYMPUS IMAGING CORP.", "DRAGON 13")
    assert c4["camera_id"] == c5["camera_id"]
    assert c4["device_category"] == "Dedicated Camera"
    assert c6["camera_id"] == c7["camera_id"] == c8["camera_id"]

    assert normalize_camera(None, "   ") is None
    assert normalize_camera("Sony", None)["model"] == "Unknown"
    assert classify_device_category("DJI", "Mavic 3") == "Drone"
    assert classify_device_category("GoPro", "HERO12") == "Action Camera"


def test_classify_stack_variants():
    t0 = datetime(2025, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert classify_stack([
        {"mime_type": "image/x-adobe-dng", "original_file_name": "DSC01.DNG", "captured_at": t0},
        {"mime_type": "image/jpeg", "original_file_name": "DSC01.JPG", "captured_at": t0},
    ]) == "RAW_PLUS_JPEG"

    assert classify_stack([
        {"mime_type": "image/jpeg", "original_file_name": "IMG_1.jpg", "captured_at": t0},
        {"mime_type": "image/jpeg", "original_file_name": "IMG_1-edited.jpg", "captured_at": t0},
    ]) == "MOBILE_EDIT"

    assert classify_stack([
        {"mime_type": "image/jpeg", "original_file_name": f"IMG_{i}.jpg", "captured_at": t0 + timedelta(seconds=i)}
        for i in range(3)
    ]) == "BURST"

    assert classify_stack([
        {"mime_type": "image/jpeg", "original_file_name": "A.jpg", "captured_at": t0},
        {"mime_type": "image/jpeg", "original_file_name": "B.jpg", "captured_at": t0 + timedelta(minutes=10)},
    ]) == "MANUAL"

    assert classify_stack([
        {"mime_type": "image/jpeg", "original_file_name": "ONLY.jpg", "captured_at": t0},
    ]) == "OTHER"


def test_enrich_core_entities_end_to_end():
    a1, a2 = uuid.uuid4(), uuid.uuid4()
    s1, p1, f_big, f_zero = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    m1 = uuid.uuid4()
    t_naive = datetime(2025, 7, 4, 15, 0, 0)

    snapshot = {
        "assets": [
            {
                "asset_id": a1,
                "original_file_name": "photo1.jpg",
                "original_mime_type": "image/jpeg",
                "asset_type": "IMAGE",
                "file_created_at": t_naive,
                "is_favorite": True,
                "visibility": "timeline",
                "stack_id": s1,
                "duration": "0:00:05",
                "file_size_bytes": -10,
                "width": 1000,
                "height": 1000,
                "make": "Canon",
                "model": "EOS R6",
                "latitude": 42.44,
                "longitude": -76.50,
                "focal_length_mm": 50,
                "f_number": 1.8,
                "iso": 200,
                "exposure_time": "1/250",
            },
            {
                "asset_id": a2,
                "original_file_name": "photo1-edited.jpg",
                "original_mime_type": "image/jpeg",
                "asset_type": "IMAGE",
                "file_created_at": t_naive,
                "is_favorite": False,
                "visibility": "timeline",
                "stack_id": s1,
                "file_size_bytes": 5000,
            },
        ],
        "stacks": [{"stack_id": s1, "created_at": datetime(2025, 7, 4, tzinfo=timezone.utc)}],
        "people": [{"person_id": p1, "person_group_id": p1, "full_name": "Sam", "is_shared": True, "is_hidden": False}],
        "faces": [
            # 200x200 in 1000x1000 = 4% area >= 2.5% -> foreground True
            {"face_id": f_big, "asset_id": a1, "person_id": p1, "x1": 100, "y1": 100, "x2": 300, "y2": 300, "image_width": 1000, "image_height": 1000},
            # Zero-width box must be dropped (DDL CHECK box_width > 0)
            {"face_id": f_zero, "asset_id": a1, "person_id": p1, "x1": 10, "y1": 10, "x2": 10, "y2": 50, "image_width": 1000, "image_height": 1000},
        ],
        "memories": [
            {"memory_id": m1, "memory_type": "birthday", "data": {"personGroupId": str(p1)}, "memory_at": datetime(2025, 7, 4, tzinfo=timezone.utc), "is_saved": True},
        ],
        "memory_assets": [
            {"memory_id": m1, "asset_id": a1, "asset_created_at": datetime(2025, 7, 4, tzinfo=timezone.utc)},
            {"memory_id": m1, "asset_id": a2, "asset_created_at": datetime(2025, 7, 4, tzinfo=timezone.utc)},
            {"memory_id": m1, "asset_id": a1, "asset_created_at": datetime(2025, 7, 4, tzinfo=timezone.utc)},  # duplicate
        ],
        "tags": [{"source_tag_id": "t1", "value": "Trip/Japan", "parent_value": None}],
        "asset_tags": [{"source_tag_id": "t1", "asset_id": a1}],
    }

    res = enrich_core_entities(snapshot)

    assert len(res["cameras"]) == 1
    assert res["stacks"][0]["stack_type"] == "MOBILE_EDIT"
    assert res["assets"][0]["file_size_bytes"] == 0
    assert res["assets"][0]["duration_ms"] is None
    assert res["assets"][0]["captured_at"].tzinfo == timezone.utc
    assert len(res["faces"]) == 1
    assert res["faces"][0]["is_foreground"] is True
    assert res["memories"][0]["celebrated_person_id"] == p1
    assert sum(1 for ma in res["memory_assets"] if ma["is_cover_asset"]) == 1
    assert len(res["memory_assets"]) == 2
    assert res["tags"][0]["parent_category"] == "Trip"
    assert res["tags"][0]["tag_name"] == "Japan"
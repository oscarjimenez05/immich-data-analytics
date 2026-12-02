import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

CAMERA_NS = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def _clean_str(val: str | None, max_len: int, default: str | None = None) -> str | None:
    if val is None:
        return default
    cleaned = str(val).strip()
    if not cleaned:
        return default
    return cleaned[:max_len]


def _positive_int(val) -> int | None:
    try:
        n = int(val)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _positive_decimal(val, max_val: float, places: int) -> float | None:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num <= 0 or num >= max_val:
        return None
    return round(num, places)


def parse_exposure_seconds(raw: str | float | int | None) -> float | None:
    """Converts Immich exposure strings like '1/125' or '0.008' to NUMERIC(10,6)."""
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)):
        return _positive_decimal(raw, 9999.999999, 6)

    text = str(raw).strip().lower().removesuffix("s").strip()
    if "/" in text:
        parts = text.split("/", 1)
        try:
            num, den = float(parts[0]), float(parts[1])
            if den <= 0:
                return None
            return _positive_decimal(num / den, 9999.999999, 6)
        except ValueError:
            return None
    return _positive_decimal(text, 9999.999999, 6)


def parse_duration_ms(raw: str | None, mime_type: str) -> int | None:
    """
    Parses Immich duration ('H:MM:SS.fff') into positive milliseconds.
    Enforces DDL CHECK: (mime_type LIKE 'video/%' OR duration_ms IS NULL).
    """
    if not raw or not mime_type.startswith("video/"):
        return None
    match = re.match(r"^\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)\s*$", str(raw))
    if not match:
        return None
    hours, minutes, seconds = int(match.group(1)), int(match.group(2)), float(match.group(3))
    ms = int(round((hours * 3600 + minutes * 60 + seconds) * 1000))
    return ms if ms > 0 else None


def sanitize_coords(lat, lon) -> tuple[float | None, float | None]:
    """
    Enforces DDL CHECK ((latitude IS NULL) = (longitude IS NULL)) and bounds.
    Treats Null Island (0.0, 0.0) as missing GPS.
    """
    if lat is None or lon is None:
        return None, None
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, None
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
        return None, None
    if abs(lat_f) < 1e-6 and abs(lon_f) < 1e-6:
        return None, None
    return round(lat_f, 6), round(lon_f, 6)


# Canonical brand aliases (lowercase key -> clean display make)
MAKE_ALIASES = {
    "apple": "Apple",
    "apple computer": "Apple",
    "eastman kodak": "Kodak",
    "kodak": "Kodak",
    "nikon": "Nikon",
    "sony": "Sony",
    "canon": "Canon",
    "fujifilm": "Fujifilm",
    "fuji": "Fujifilm",
    "olympus": "Olympus",
    "om digital solutions": "OM System",
    "panasonic": "Panasonic",
    "leica": "Leica",
    "leica camera": "Leica",
    "ricoh imaging": "Ricoh",
    "pentax": "Pentax",
    "samsung": "Samsung",
    "google": "Google",
    "dji": "DJI",
    "gopro": "GoPro",
}

_CORP_SUFFIX_RE = re.compile(
    r"\b(?:computer|company|co|imaging|corporation|corp|inc|incorporated|ltd|limited|gmbh|ag)\b\.?",
    re.IGNORECASE,
)


def canonicalize_make(raw_make: str | None) -> str | None:
    cleaned = _clean_str(raw_make, 64)
    if not cleaned:
        return None
    # Strip corporate suffixes and collapse whitespace
    stripped = " ".join(_CORP_SUFFIX_RE.sub("", cleaned).split()).strip(" ,.-")
    lookup = stripped.lower()
    if lookup in MAKE_ALIASES:
        return MAKE_ALIASES[lookup]
    return (stripped or cleaned)[:64]

def classify_device_category(make: str, model: str) -> str:
    combined = f"{make} {model}".lower()
    if any(k in combined for k in ("iphone", "pixel", "galaxy", "sm-", "oneplus", "xiaomi", "huawei", "motorola", "oppo")):
        return "Smartphone"
    if any(k in combined for k in ("dji", "mavic", "mini ", "air ", "autel")):
        return "Drone"
    if any(k in combined for k in ("gopro", "insta360", "osmo", "hero")):
        return "Action Camera"
    if any(k in combined for k in (
            "sony", "ilce", "canon", "nikon", "fujifilm", "olympus", "om system",
            "panasonic", "leica", "lumix", "eos", "kodak", "ricoh", "pentax",)
    ):
        return "Dedicated Camera"
    if any(k in combined for k in ("ipad", "tablet")):
        return "Tablet"
    return "Other"


def normalize_camera(raw_make: str | None, raw_model: str | None) -> dict | None:
    """Returns a normalized camera dict with deterministic UUID, or None if no EXIF camera."""
    make = canonicalize_make(raw_make)
    model = _clean_str(raw_model, 64)
    if not make and not model:
        return None
    make = make or "Unknown"
    model = model or "Unknown"
    camera_id = uuid.uuid5(CAMERA_NS, f"{make.lower()}::{model.lower()}")
    return {
        "camera_id": camera_id,
        "make": make,
        "model": model,
        "device_category": classify_device_category(make, model),
    }


def classify_stack(member_assets: list[dict]) -> str:
    """Classifies stack_type into one of the 5 allowed DDL CHECK values."""
    if len(member_assets) < 2:
        return "OTHER"

    mimes = {a["mime_type"].lower() for a in member_assets}
    names = [a["original_file_name"].lower() for a in member_assets]

    has_raw = any("raw" in m or m.endswith(("dng", "arw", "cr2", "cr3", "nef", "rw2", "orf")) for m in mimes)
    has_compressed = any(m in ("image/jpeg", "image/heic", "image/heif") for m in mimes)
    if len(member_assets) == 2 and has_raw and has_compressed:
        return "RAW_PLUS_JPEG"

    if any(tag in n for n in names for tag in ("edit", "_e.", "-edited", "~2")):
        return "MOBILE_EDIT"

    timestamps = sorted(a["captured_at"] for a in member_assets if a["captured_at"])
    if any("burst" in n for n in names) or (
        len(timestamps) >= 3 and (timestamps[-1] - timestamps[0]).total_seconds() <= 5
    ):
        return "BURST"

    return "MANUAL"


def enrich_core_entities(snapshot: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Transforms core Immich tables to match local DDL constraints."""
    cameras_by_id: dict[uuid.UUID, dict] = {}
    enriched_assets: list[dict] = []
    assets_by_stack: dict[uuid.UUID, list[dict]] = defaultdict(list)

    for raw in snapshot["assets"]:
        mime = _clean_str(raw.get("original_mime_type"), 64)
        if not mime:
            mime = "video/mp4" if raw.get("asset_type") == "VIDEO" else "image/jpeg"

        cam = normalize_camera(raw.get("make"), raw.get("model"))
        camera_id = None
        if cam:
            cameras_by_id[cam["camera_id"]] = cam
            camera_id = cam["camera_id"]

        lat, lon = sanitize_coords(raw.get("latitude"), raw.get("longitude"))
        captured_at = raw.get("date_time_original") or raw.get("file_created_at") or raw.get("local_date_time")
        if captured_at.tzinfo is None:
            captured_at = captured_at.replace(tzinfo=timezone.utc)

        file_size = raw.get("file_size_bytes")
        file_size = max(0, int(file_size)) if file_size is not None else 0

        asset_row = {
            "asset_id": raw["asset_id"],
            "camera_id": camera_id,
            "stack_id": raw.get("stack_id"),
            "place_key": None,
            "trip_key": None,
            "weather_key": None,
            "original_file_name": _clean_str(raw.get("original_file_name"), 255, "unnamed"),
            "mime_type": mime,
            "file_size_bytes": file_size,
            "width": _positive_int(raw.get("width")),
            "height": _positive_int(raw.get("height")),
            "duration_ms": parse_duration_ms(raw.get("duration"), mime),
            "captured_at": captured_at,
            "latitude": lat,
            "longitude": lon,
            "focal_length_mm": _positive_decimal(raw.get("focal_length_mm"), 10000.0, 1),
            "f_number": _positive_decimal(raw.get("f_number"), 100.0, 2),
            "iso": _positive_int(raw.get("iso")),
            "exposure_time_sec": parse_exposure_seconds(raw.get("exposure_time")),
            "is_favorite": bool(raw.get("is_favorite")),
            "visibility": _clean_str(raw.get("visibility"), 16, "timeline"),
            # Transient EXIF fields used by geo_trips.py (not written to assets table)
            "_exif_city": raw.get("city"),
            "_exif_state": raw.get("state"),
            "_exif_country": raw.get("country"),
        }
        enriched_assets.append(asset_row)
        if asset_row["stack_id"]:
            assets_by_stack[asset_row["stack_id"]].append(asset_row)

    # Stacks
    enriched_stacks = []
    valid_stack_ids = set()
    for s in snapshot["stacks"]:
        members = assets_by_stack.get(s["stack_id"], [])
        if not members:
            continue
        valid_stack_ids.add(s["stack_id"])
        enriched_stacks.append({
            "stack_id": s["stack_id"],
            "stack_type": classify_stack(members),
            "created_at": s["created_at"],
        })
    for a in enriched_assets:
        if a["stack_id"] not in valid_stack_ids:
            a["stack_id"] = None

    # People
    valid_person_ids = set()
    enriched_people = []
    for p in snapshot["people"]:
        valid_person_ids.add(p["person_id"])
        enriched_people.append({
            "person_id": p["person_id"],
            "person_group_id": p.get("person_group_id"),
            "full_name": _clean_str(p.get("full_name"), 128),
            "birth_date": p.get("birth_date"),
            "relationship_tier": "Unclassified",
            "is_shared": bool(p.get("is_shared")),
            "is_hidden": bool(p.get("is_hidden")),
        })

    # Faces (compute box dimensions and foreground flag >= 2.5% of image area)
    valid_asset_ids = {a["asset_id"] for a in enriched_assets}
    enriched_faces = []
    for f in snapshot["faces"]:
        if f["asset_id"] not in valid_asset_ids:
            continue
        box_w = abs(int(f["x2"]) - int(f["x1"]))
        box_h = abs(int(f["y2"]) - int(f["y1"]))
        if box_w <= 0 or box_h <= 0:
            continue

        img_w = _positive_int(f.get("image_width"))
        img_h = _positive_int(f.get("image_height"))
        rel_area = (box_w * box_h) / (img_w * img_h) if (img_w and img_h) else 0.0

        pid = f.get("person_id")
        enriched_faces.append({
            "face_id": f["face_id"],
            "asset_id": f["asset_id"],
            "person_id": pid if pid in valid_person_ids else None,
            "box_width": box_w,
            "box_height": box_h,
            "is_foreground": rel_area >= 0.025,
        })

    # Memories & memory_assets (at most 1 cover asset per memory)
    enriched_memories = []
    valid_memory_ids = set()
    for m in snapshot["memories"]:
        data = m.get("data") or {}
        mem_type = _clean_str(m.get("memory_type"), 32, "other")
        mem_at = m["memory_at"]
        mem_date = mem_at.date() if isinstance(mem_at, datetime) else mem_at

        # Extract celebrated person for v3.3+ birthday memories if present in JSONB data
        raw_pid = data.get("personGroupId") or data.get("personId")
        celebrated_pid = None
        if raw_pid:
            try:
                candidate = uuid.UUID(str(raw_pid))
                if candidate in valid_person_ids:
                    celebrated_pid = candidate
            except ValueError:
                pass

        if "year" in data:
            title = f"On This Day {data['year']}"
        elif celebrated_pid:
            title = f"Birthday Memory ({mem_date.year})"
        else:
            title = mem_type.replace("_", " ").title()

        valid_memory_ids.add(m["memory_id"])
        enriched_memories.append({
            "memory_id": m["memory_id"],
            "celebrated_person_id": celebrated_pid,
            "memory_type": mem_type,
            "title": _clean_str(title, 128),
            "memory_date": mem_date,
            "is_saved": bool(m.get("is_saved")),
        })

    enriched_memory_assets = []
    seen_cover: set[uuid.UUID] = set()
    seen_ma_pairs: set[tuple] = set()
    for ma in snapshot["memory_assets"]:
        mid, aid = ma["memory_id"], ma["asset_id"]
        if mid not in valid_memory_ids or aid not in valid_asset_ids or (mid, aid) in seen_ma_pairs:
            continue
        seen_ma_pairs.add((mid, aid))
        is_cover = mid not in seen_cover
        if is_cover:
            seen_cover.add(mid)
        enriched_memory_assets.append({
            "memory_id": mid,
            "asset_id": aid,
            "is_cover_asset": is_cover,
            "added_at": ma.get("asset_created_at") or datetime.now(timezone.utc),
        })

    # Tags & asset_tags (splits hierarchical 'Parent/Child' Immich tags cleanly)
    source_tag_to_key: dict = {}
    tags_by_key: dict[tuple[str, str], dict] = {}
    for t in snapshot["tags"]:
        raw_val = (t.get("value") or "").strip()
        if not raw_val:
            continue
        if "/" in raw_val:
            parent_cat, leaf = raw_val.rsplit("/", 1)
        else:
            parent_cat, leaf = t.get("parent_value"), raw_val

        tag_name = _clean_str(leaf, 64, raw_val[:64])
        parent_category = _clean_str(parent_cat, 64)
        tag_key = (tag_name, "USER")
        source_tag_to_key[t["source_tag_id"]] = tag_key
        tags_by_key[tag_key] = {
            "tag_name": tag_name,
            "parent_category": parent_category,
            "tag_source": "USER",
        }

    enriched_asset_tags = []
    seen_at_pairs: set[tuple] = set()
    now_utc = datetime.now(timezone.utc)
    for ta in snapshot["asset_tags"]:
        aid = ta["asset_id"]
        tkey = source_tag_to_key.get(ta["source_tag_id"])
        if aid not in valid_asset_ids or not tkey or (aid, tkey) in seen_at_pairs:
            continue
        seen_at_pairs.add((aid, tkey))
        enriched_asset_tags.append({
            "asset_id": aid,
            "tag_key": tkey,
            "confidence_score": None,  # Native Immich user tags have no ML confidence
            "tagged_at": now_utc,
        })

    return {
        "cameras": list(cameras_by_id.values()),
        "stacks": enriched_stacks,
        "assets": enriched_assets,
        "people": enriched_people,
        "faces": enriched_faces,
        "memories": enriched_memories,
        "memory_assets": enriched_memory_assets,
        "tags": list(tags_by_key.values()),
        "asset_tags": enriched_asset_tags,
    }
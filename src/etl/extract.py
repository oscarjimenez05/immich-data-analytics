from etl.config import IMMICH_OWNER_EMAIL
from etl.db import get_source_conn


def _table_columns(conn, table_name: str) -> set[str]:
    """Introspects actual columns on the source Immich instance."""
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %(table)s
        """,
        {"table": table_name},
    ).fetchall()
    return {r["column_name"] for r in rows}


def fetch_user_assets(conn) -> list[dict]:
    asset_cols = _table_columns(conn, "asset")
    if "originalMimeType" in asset_cols:
        mime_expr = 'a."originalMimeType" AS original_mime_type'
    elif "mimeType" in asset_cols:
        mime_expr = 'a."mimeType" AS original_mime_type'
    else:
        mime_expr = "NULL::varchar AS original_mime_type"

    query = f"""
        SELECT
            a.id AS asset_id,
            a."originalFileName" AS original_file_name,
            {mime_expr},
            a.type AS asset_type,
            a."fileCreatedAt" AS file_created_at,
            a."localDateTime" AS local_date_time,
            a."isFavorite" AS is_favorite,
            a.visibility,
            a."stackId" AS stack_id,
            a.duration,
            ex."fileSizeInByte" AS file_size_bytes,
            ex."exifImageWidth" AS width,
            ex."exifImageHeight" AS height,
            ex.make,
            ex.model,
            ex.latitude,
            ex.longitude,
            ex."focalLength" AS focal_length_mm,
            ex."fNumber" AS f_number,
            ex.iso,
            ex."exposureTime" AS exposure_time,
            ex."dateTimeOriginal" AS date_time_original,
            ex.city,
            ex.state,
            ex.country
        FROM asset a
        JOIN "user" u ON a."ownerId" = u.id
        LEFT JOIN asset_exif ex ON a.id = ex."assetId"
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL
        ORDER BY a."fileCreatedAt" ASC;
    """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()


def fetch_user_stacks(conn) -> list[dict]:
    """
    tables: stack <> asset <> "user"
    description: Fetches DISTINCT stacks that contain at least one non-deleted asset belonging to user.
    """
    query = """
        SELECT DISTINCT
            s.id AS stack_id,
            s."primaryAssetId" AS primary_asset_id,
            s."createdAt" AS created_at
        FROM stack s
        JOIN asset a ON a."stackId" = s.id
        JOIN "user" u ON a."ownerId" = u.id
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL;
    """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()


def fetch_user_people(conn) -> list[dict]:
    """
    tables: person <> "user" (+ self-EXISTS subquery)
    description: Pulls your recognized people and checks EXISTS (... WHERE p2."ownerId" <> p."ownerId") on personGroupId
    to populate is_shared.
    """
    person_cols = _table_columns(conn, "person")
    has_group = "personGroupId" in person_cols
    has_id = "id" in person_cols

    if has_group and not has_id:
        # Immich v3.2+ (person keyed on ownerId + personGroupId)
        query = """
            SELECT
                p."personGroupId" AS person_id,
                p."personGroupId" AS person_group_id,
                p.name AS full_name,
                p."birthDate" AS birth_date,
                p."isHidden" AS is_hidden,
                EXISTS (
                    SELECT 1 FROM person p2
                    WHERE p2."personGroupId" = p."personGroupId"
                      AND p2."ownerId" <> p."ownerId"
                ) AS is_shared
            FROM person p
            JOIN "user" u ON p."ownerId" = u.id
            WHERE u.email = %(owner_email)s;
        """
    elif has_group and has_id:
        query = """
            SELECT
                p.id AS person_id,
                p."personGroupId" AS person_group_id,
                p.name AS full_name,
                p."birthDate" AS birth_date,
                p."isHidden" AS is_hidden,
                EXISTS (
                    SELECT 1 FROM person p2
                    WHERE p2."personGroupId" = p."personGroupId"
                      AND p2."ownerId" <> p."ownerId"
                ) AS is_shared
            FROM person p
            JOIN "user" u ON p."ownerId" = u.id
            WHERE u.email = %(owner_email)s;
        """
    else:
        # Legacy pre-v3.2 fallback
        query = """
            SELECT
                p.id AS person_id,
                NULL::uuid AS person_group_id,
                p.name AS full_name,
                p."birthDate" AS birth_date,
                p."isHidden" AS is_hidden,
                FALSE AS is_shared
            FROM person p
            JOIN "user" u ON p."ownerId" = u.id
            WHERE u.email = %(owner_email)s;
        """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()


def fetch_user_faces(conn) -> list[dict]:
    """
    tables: asset_face <> asset <> "user" <> person
    description: Extracts face bounding box coordinates and image dimensions, resolving the person link via
    personGroupId (v3.2+) or personId (legacy).
    """
    face_cols = _table_columns(conn, "asset_face")
    person_cols = _table_columns(conn, "person")

    if "personGroupId" in face_cols:
        person_pk_expr = 'p."personGroupId"' if "id" not in person_cols else "p.id"
        join_clause = """
            LEFT JOIN person p
                ON af."personGroupId" = p."personGroupId"
                AND p."ownerId" = u.id
        """
    else:
        person_pk_expr = "p.id"
        join_clause = """
            LEFT JOIN person p
                ON af."personId" = p.id
                AND p."ownerId" = u.id
        """

    query = f"""
        SELECT
            af.id AS face_id,
            af."assetId" AS asset_id,
            {person_pk_expr} AS person_id,
            af."boundingBoxX1" AS x1,
            af."boundingBoxY1" AS y1,
            af."boundingBoxX2" AS x2,
            af."boundingBoxY2" AS y2,
            af."imageWidth" AS image_width,
            af."imageHeight" AS image_height
        FROM asset_face af
        JOIN asset a ON af."assetId" = a.id
        JOIN "user" u ON a."ownerId" = u.id
        {join_clause}
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL;
    """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()


def fetch_user_memories(conn) -> dict[str, list[dict]]:
    """
    tables: memory <> "user" & memory_asset <> memory <> asset
    description: Two queries: one for memory metadata (type, JSONB data, memoryAt), and one for the M:N junction ordered
    by fileCreatedAt ASC so enrich can pick the earliest photo as the cover asset.
    """
    memories_query = """
        SELECT
            m.id AS memory_id,
            m.type AS memory_type,
            m.data,
            m."memoryAt" AS memory_at,
            m."isSaved" AS is_saved
        FROM memory m
        JOIN "user" u ON m."ownerId" = u.id
        WHERE u.email = %(owner_email)s
          AND m."deletedAt" IS NULL;
    """
    junction_query = """
        SELECT
            ma."memoriesId" AS memory_id,
            ma."assetId" AS asset_id,
            a."fileCreatedAt" AS asset_created_at
        FROM memory_asset ma
        JOIN memory m ON ma."memoriesId" = m.id
        JOIN asset a ON ma."assetId" = a.id
        JOIN "user" u ON m."ownerId" = u.id
        WHERE u.email = %(owner_email)s
          AND m."deletedAt" IS NULL
          AND a."deletedAt" IS NULL
        ORDER BY ma."memoriesId", a."fileCreatedAt" ASC;
    """
    params = {"owner_email": IMMICH_OWNER_EMAIL}
    return {
        "memories": conn.execute(memories_query, params).fetchall(),
        "memory_assets": conn.execute(junction_query, params).fetchall(),
    }


def fetch_user_tags(conn) -> dict[str, list[dict]]:
    """
    tables: tag <> "user" <> tag (parent) & tag_asset <> tag <> asset
    description: Two queries: one resolving hierarchical parent/child tag names, and one pulling the M:N asset-to-tag
    links.
    """
    tags_query = """
        SELECT
            t.id AS source_tag_id,
            t.value,
            pt.value AS parent_value
        FROM tag t
        JOIN "user" u ON t."userId" = u.id
        LEFT JOIN tag pt ON t."parentId" = pt.id
        WHERE u.email = %(owner_email)s;
    """
    junction_query = """
        SELECT
            ta."tagId" AS source_tag_id,
            ta."assetId" AS asset_id
        FROM tag_asset ta
        JOIN tag t ON ta."tagId" = t.id
        JOIN asset a ON ta."assetId" = a.id
        JOIN "user" u ON t."userId" = u.id
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL;
    """
    params = {"owner_email": IMMICH_OWNER_EMAIL}
    return {
        "tags": conn.execute(tags_query, params).fetchall(),
        "asset_tags": conn.execute(junction_query, params).fetchall(),
    }


def fetch_user_ocr(conn) -> list[dict]:
    """
    tables: asset_ocr <> asset <> "user"
    description: Because Immich stores one row per detected text box, this query uses GROUP BY ocr."assetId" with
    STRING_AGG(ocr.text, E'\n') and AVG("textScore") so each photo's text is analyzed as a single document.
    """
    ocr_cols = _table_columns(conn, "asset_ocr")
    if not ocr_cols:
        return []

    score_col = '"textScore"' if "textScore" in ocr_cols else "NULL::double precision"
    query = f"""
        SELECT
            ocr."assetId" AS asset_id,
            STRING_AGG(ocr.text, E'\\n') AS full_text,
            AVG({score_col}) AS avg_confidence
        FROM asset_ocr ocr
        JOIN asset a ON ocr."assetId" = a.id
        JOIN "user" u ON a."ownerId" = u.id
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL
          AND ocr.text IS NOT NULL
          AND BTRIM(ocr.text) <> ''
        GROUP BY ocr."assetId";
    """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()


def extract_all() -> dict[str, list[dict]]:
    """Pulls a complete, user-scoped read-only snapshot from Immich."""
    with get_source_conn() as conn:
        memories_data = fetch_user_memories(conn)
        tags_data = fetch_user_tags(conn)
        return {
            "assets": fetch_user_assets(conn),
            "stacks": fetch_user_stacks(conn),
            "people": fetch_user_people(conn),
            "faces": fetch_user_faces(conn),
            "memories": memories_data["memories"],
            "memory_assets": memories_data["memory_assets"],
            "tags": tags_data["tags"],
            "asset_tags": tags_data["asset_tags"],
            "ocr": fetch_user_ocr(conn),
        }


if __name__ == "__main__":
    snapshot = extract_all()
    for name, rows in snapshot.items():
        print(f"{name:15s}: {len(rows):>6,d} rows")
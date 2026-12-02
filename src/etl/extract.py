import psycopg
from psycopg.rows import dict_row
from src.etl.config import IMMICH_SOURCE_URI, TARGET_COURSE_URI, IMMICH_OWNER_EMAIL

def get_source_conn():
    """Read-only connection to production Immich container."""
    return psycopg.connect(IMMICH_SOURCE_URI, row_factory=dict_row)

def get_target_conn():
    """Write connection to your coursework analytics sandbox."""
    return psycopg.connect(TARGET_COURSE_URI, row_factory=dict_row)

def fetch_user_assets(conn):
    query = """
        SELECT 
            a.id,
            a."originalFileName",
            a.type,
            a."fileCreatedAt",
            a."isFavorite",
            a.visibility,
            a."stackId",
            ex."fileSizeInByte",
            ex."exifImageWidth",
            ex."exifImageHeight",
            ex.make,
            ex.model,
            ex."lensModel",
            ex.latitude,
            ex.longitude,
            ex."focalLength",
            ex."fNumber",
            ex.iso,
            ex."exposureTime"
        FROM asset a
        JOIN "user" u ON a."ownerId" = u.id
        LEFT JOIN asset_exif ex ON a.id = ex."assetId"
        WHERE u.email = %(owner_email)s
          AND a."deletedAt" IS NULL;
    """
    return conn.execute(query, {"owner_email": IMMICH_OWNER_EMAIL}).fetchall()
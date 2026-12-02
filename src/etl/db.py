import psycopg
from psycopg.rows import dict_row
from etl.config import IMMICH_SOURCE_URI, TARGET_COURSE_URI


def get_source_conn() -> psycopg.Connection:
    """Read-only connection to production Immich PostgreSQL."""
    return psycopg.connect(IMMICH_SOURCE_URI, row_factory=dict_row)


def get_target_conn() -> psycopg.Connection:
    """Write connection to local coursework analytics PostgreSQL."""
    return psycopg.connect(TARGET_COURSE_URI, row_factory=dict_row)
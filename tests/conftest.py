import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

# Only fill in dummy defaults if .env is missing (e.g., CI or fresh clone)
_TEST_ENV_DEFAULTS = {
    "IMMICH_DB_HOST": "127.0.0.1",
    "IMMICH_DB_PORT": "5432",
    "IMMICH_DB_NAME": "immich_test",
    "IMMICH_DB_USER": "postgres",
    "IMMICH_DB_PASSWORD": "test_password",
    "IMMICH_OWNER_EMAIL": "owner@example.com",
    "TARGET_DB_HOST": "localhost",
    "TARGET_DB_PORT": "6543",
    "TARGET_DB_NAME": "immich_analytics_test",
    "TARGET_DB_USER": "course_admin",
    "TARGET_DB_PASSWORD": "target_password",
    "HOME_LATITUDE": "42.4439",
    "HOME_LONGITUDE": "-76.5019",
    "TRIP_DISTANCE_THRESHOLD_KM": "50",
    "OSM_USER_AGENT": "ImmichAnalyticsTest/1.0 (test@example.com)",
}

for _k, _v in _TEST_ENV_DEFAULTS.items():
    os.environ.setdefault(_k, _v)
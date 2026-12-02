import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / ".cache"
CACHE_DIR.mkdir(exist_ok=True)

load_dotenv(ROOT_DIR / ".env")


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise ValueError(
            f"Missing required environment variable '{key}'. "
            "Check your .env file against .env.example."
        )
    return val.strip()


# Source Immich PostgreSQL
IMMICH_DB_HOST = _require("IMMICH_DB_HOST")
IMMICH_DB_PORT = int(os.getenv("IMMICH_DB_PORT", "5432").strip())
IMMICH_DB_NAME = os.getenv("IMMICH_DB_NAME", "immich").strip()
IMMICH_DB_USER = os.getenv("IMMICH_DB_USER", "postgres").strip()
IMMICH_DB_PASSWORD = _require("IMMICH_DB_PASSWORD")
IMMICH_OWNER_EMAIL = _require("IMMICH_OWNER_EMAIL")

# Target PostgreSQL
TARGET_DB_HOST = os.getenv("TARGET_DB_HOST", "localhost").strip()
TARGET_DB_PORT = int(os.getenv("TARGET_DB_PORT", "6543").strip())
TARGET_DB_NAME = os.getenv("TARGET_DB_NAME", "immich_analytics").strip()
TARGET_DB_USER = os.getenv("TARGET_DB_USER", "course_admin").strip()
TARGET_DB_PASSWORD = _require("TARGET_DB_PASSWORD")

# Enrichment & External APIs
HOME_LATITUDE = float(_require("HOME_LATITUDE"))
HOME_LONGITUDE = float(_require("HOME_LONGITUDE"))
TRIP_DISTANCE_THRESHOLD_KM = float(os.getenv("TRIP_DISTANCE_THRESHOLD_KM", "50").strip())
OSM_USER_AGENT = _require("OSM_USER_AGENT")

# Connection URIs
IMMICH_SOURCE_URI = (
    f"postgresql://{IMMICH_DB_USER}:{IMMICH_DB_PASSWORD}@"
    f"{IMMICH_DB_HOST}:{IMMICH_DB_PORT}/{IMMICH_DB_NAME}"
)
TARGET_COURSE_URI = (
    f"postgresql://{TARGET_DB_USER}:{TARGET_DB_PASSWORD}@"
    f"{TARGET_DB_HOST}:{TARGET_DB_PORT}/{TARGET_DB_NAME}"
)
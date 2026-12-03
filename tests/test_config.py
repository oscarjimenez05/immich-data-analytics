import importlib
from pathlib import Path
import pytest
from etl import config


def test_root_dir_points_to_repo_root():
    expected_root = Path(__file__).resolve().parent.parent
    assert config.ROOT_DIR == expected_root
    assert config.CACHE_DIR == expected_root / ".cache"


def test_require_raises_when_missing(monkeypatch):
    monkeypatch.delenv("NON_EXISTENT_IMMICH_VAR", raising=False)
    with pytest.raises(ValueError, match="NON_EXISTENT_IMMICH_VAR"):
        config._require("NON_EXISTENT_IMMICH_VAR")


def test_connection_uris_reflect_env(monkeypatch):
    with monkeypatch.context() as m:
        m.setenv("IMMICH_DB_HOST", "10.0.0.5")
        m.setenv("IMMICH_DB_PORT", "5433")
        m.setenv("IMMICH_DB_USER", "reader")
        m.setenv("IMMICH_DB_PASSWORD", "pw123")
        m.setenv("IMMICH_DB_NAME", "immich_prod")
        m.setenv("TARGET_DB_PORT", "6543")

        reloaded = importlib.reload(config)
        assert reloaded.IMMICH_SOURCE_URI == "postgresql://reader:pw123@10.0.0.5:5433/immich_prod"
        assert reloaded.TARGET_DB_PORT == 6543

    importlib.reload(config)
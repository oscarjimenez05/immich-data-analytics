from psycopg.rows import dict_row
from etl import config, db


def test_get_source_conn_uses_source_uri_and_dict_row(monkeypatch):
    captured = {}
    monkeypatch.setattr(config, "IMMICH_SOURCE_URI", "postgresql://test_src/db")

    def fake_connect(uri, row_factory=None):
        captured["uri"] = uri
        captured["row_factory"] = row_factory
        return "SOURCE_CONN"

    monkeypatch.setattr(db.psycopg, "connect", fake_connect)
    assert db.get_source_conn() == "SOURCE_CONN"
    assert captured["uri"] == "postgresql://test_src/db"
    assert captured["row_factory"] is dict_row


def test_get_target_conn_uses_target_uri_and_dict_row(monkeypatch):
    captured = {}
    monkeypatch.setattr(config, "TARGET_COURSE_URI", "postgresql://test_tgt/db")

    def fake_connect(uri, row_factory=None):
        captured["uri"] = uri
        captured["row_factory"] = row_factory
        return "TARGET_CONN"

    monkeypatch.setattr(db.psycopg, "connect", fake_connect)
    assert db.get_target_conn() == "TARGET_CONN"
    assert captured["uri"] == "postgresql://test_tgt/db"
    assert captured["row_factory"] is dict_row
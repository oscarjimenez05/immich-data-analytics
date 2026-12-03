from etl import extract


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, responses: list[list[dict]]):
        self.responses = list(responses)
        self.calls: list[tuple[str, dict | None]] = []

    def execute(self, query: str, params=None):
        self.calls.append((query, params))
        rows = self.responses.pop(0) if self.responses else []
        return FakeCursor(rows)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_fetch_user_assets_filters_owner_and_deleted():
    conn = FakeConn([
        [{"column_name": "originalMimeType"}],
        [{"asset_id": "a1"}],
    ])
    rows = extract.fetch_user_assets(conn)

    assert rows == [{"asset_id": "a1"}]
    sql, params = conn.calls[1]
    assert 'a."deletedAt" IS NULL' in sql
    assert params == {"owner_email": extract.IMMICH_OWNER_EMAIL}


def test_fetch_user_people_v32_schema_branch():
    # First call: information_schema (has personGroupId, no id). Second call: people rows.
    conn = FakeConn([
        [{"column_name": "ownerId"}, {"column_name": "personGroupId"}, {"column_name": "name"}],
        [{"person_id": "pg-1", "person_group_id": "pg-1", "full_name": "Alex"}],
    ])
    rows = extract.fetch_user_people(conn)

    assert rows[0]["person_id"] == "pg-1"
    people_sql = conn.calls[1][0]
    assert 'p."personGroupId" AS person_id' in people_sql


def test_fetch_user_people_legacy_schema_branch():
    conn = FakeConn([
        [{"column_name": "id"}, {"column_name": "ownerId"}, {"column_name": "name"}],
        [{"person_id": "p-1", "person_group_id": None, "full_name": "Alex"}],
    ])
    rows = extract.fetch_user_people(conn)

    assert rows[0]["person_id"] == "p-1"
    assert "FALSE AS is_shared" in conn.calls[1][0]


def test_fetch_user_faces_adapts_to_person_group_id():
    conn = FakeConn([
        [{"column_name": "id"}, {"column_name": "personGroupId"}],  # asset_face cols
        [{"column_name": "ownerId"}, {"column_name": "personGroupId"}],  # person cols
        [{"face_id": "f1", "asset_id": "a1", "person_id": "pg-1"}],
    ])
    rows = extract.fetch_user_faces(conn)

    assert rows == [{"face_id": "f1", "asset_id": "a1", "person_id": "pg-1"}]
    face_sql = conn.calls[2][0]
    assert 'af."personGroupId" = p."personGroupId"' in face_sql


def test_fetch_user_ocr_returns_empty_when_table_missing():
    conn = FakeConn([[]])  # information_schema returns no columns
    assert extract.fetch_user_ocr(conn) == []
    assert len(conn.calls) == 1


def test_fetch_user_ocr_uses_text_score_when_present():
    conn = FakeConn([
        [{"column_name": "assetId"}, {"column_name": "text"}, {"column_name": "textScore"}],
        [{"asset_id": "a1", "full_text": "Hello", "avg_confidence": 0.95}],
    ])
    rows = extract.fetch_user_ocr(conn)

    assert rows[0]["full_text"] == "Hello"
    assert 'AVG("textScore")' in conn.calls[1][0]


def test_extract_all_returns_all_nine_keys(monkeypatch):
    monkeypatch.setattr(extract, "get_source_conn", lambda: FakeConn([]))
    monkeypatch.setattr(extract, "fetch_user_assets", lambda c: [{"asset_id": "a1"}])
    monkeypatch.setattr(extract, "fetch_user_stacks", lambda c: [])
    monkeypatch.setattr(extract, "fetch_user_people", lambda c: [])
    monkeypatch.setattr(extract, "fetch_user_faces", lambda c: [])
    monkeypatch.setattr(extract, "fetch_user_memories", lambda c: {"memories": [], "memory_assets": []})
    monkeypatch.setattr(extract, "fetch_user_tags", lambda c: {"tags": [], "asset_tags": []})
    monkeypatch.setattr(extract, "fetch_user_ocr", lambda c: [])

    snap = extract.extract_all()
    assert set(snap.keys()) == {
        "assets", "stacks", "people", "faces",
        "memories", "memory_assets", "tags", "asset_tags", "ocr",
    }
    assert len(snap["assets"]) == 1
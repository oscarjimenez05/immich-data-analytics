import uuid
from types import SimpleNamespace
from etl.enrich import ocr


def _fake_nlp(text: str):
    ents = [
        SimpleNamespace(text="Cornell University", label_="ORG", sent=SimpleNamespace(text="Visited Cornell University")),
        SimpleNamespace(text="Ithaca", label_="GPE", sent=SimpleNamespace(text="In Ithaca")),
        SimpleNamespace(text="42", label_="CARDINAL", sent=None),  # Ignored label
    ]
    return SimpleNamespace(ents=ents)


def test_enrich_ocr_extracts_regex_and_ner(monkeypatch):
    monkeypatch.setattr(ocr, "_get_nlp", lambda: _fake_nlp)

    valid_id = uuid.uuid4()
    orphan_id = uuid.uuid4()

    rows = [
        {
            "asset_id": valid_id,
            "avg_confidence": 1.25,  # Should clamp to 1.0
            "full_text": (
                "Subtotal: $19.99\n"
                "Total: $21.59\n"
                "ISBN 9780134190440\n"
                "Visit https://immich.app/docs.\n"
                "123 College Ave\n"
                "Cornell University in Ithaca"
            ),
        },
        {
            "asset_id": orphan_id,
            "avg_confidence": 0.9,
            "full_text": "Total: $5.00",
        },
    ]

    entities, mentions = ocr.enrich_ocr(rows, {valid_id})
    found = {(e["entity_type"], e["entity_text"]) for e in entities}

    assert ("FINANCIAL_TOTAL", "$21.59") in found
    assert ("BOOK_ISBN", "9780134190440") in found
    assert ("URL", "https://immich.app/docs") in found  # Trailing period stripped
    assert ("STREET_SIGN", "123 College Ave") in found
    assert ("ORGANIZATION", "Cornell University") in found
    assert ("LOCATION_TEXT", "Ithaca") in found
    assert all(m["asset_id"] == valid_id for m in mentions)
    assert all(m["ocr_confidence"] == 1.0 for m in mentions)
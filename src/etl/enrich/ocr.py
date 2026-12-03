import re
import spacy

_NLP = None

NER_LABEL_MAP = {
    "ORG": "ORGANIZATION",
    "GPE": "LOCATION_TEXT",
    "LOC": "LOCATION_TEXT",
    "EVENT": "EVENT",
}


def _get_nlp():
    global _NLP
    if _NLP is None:
        _NLP = spacy.load("en_core_web_sm")
    return _NLP


def _extract_entities_from_text(raw_text: str) -> list[tuple[str, str, str]]:
    """Returns deduplicated (entity_text, entity_type, raw_snippet) tuples for one asset."""
    if not raw_text or len(raw_text.strip()) < 3:
        return []

    results: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(text: str, etype: str, snippet: str) -> None:
        clean = " ".join(text.split())[:255]
        if len(clean) < 2:
            return
        dedup_key = (clean.lower(), etype)
        if dedup_key not in seen:
            seen.add(dedup_key)
            results.append((clean, etype[:32], " ".join(snippet.split())[:300]))

    # 1. Financial totals
    for m in re.finditer(r"(?:total|subtotal|balance|amount\s+due)[:\s]*(\$?[0-9]+\.[0-9]{2})", raw_text, re.I):
        add(m.group(1), "FINANCIAL_TOTAL", m.group(0))

    # 2. Book ISBN-10 / ISBN-13
    for m in re.finditer(r"\b(97[89][0-9]{10}|[0-9]{9}[0-9Xx])\b", raw_text):
        add(m.group(1), "BOOK_ISBN", m.group(0))

    # 3. URLs
    for m in re.finditer(r"\b(?:https?://|www\.)[^\s<>\"']+", raw_text, re.I):
        url = m.group(0).rstrip(".,);:")
        add(url, "URL", m.group(0))

    # 4. Street addresses / signs
    for m in re.finditer(
        r"\b\d{1,5}\s+[A-Z][a-zA-Z0-9.\- ]{1,30}\s+(?:St|Ave|Blvd|Rd|Dr|Ln|Way|Pkwy)\b",
        raw_text,
    ):
        add(m.group(0), "STREET_SIGN", m.group(0))

    # 5. spaCy NER (capped at 2000 chars per photo for throughput)
    nlp = _get_nlp()
    doc = nlp(raw_text[:2000])
    for ent in doc.ents:
        mapped = NER_LABEL_MAP.get(ent.label_)
        if mapped and len(ent.text.strip()) >= 3:
            snippet = ent.sent.text if ent.sent else ent.text
            add(ent.text, mapped, snippet)

    return results


def enrich_ocr(
    ocr_rows: list[dict],
    valid_asset_ids: set,
    on_progress=None,
) -> tuple[list[dict], list[dict]]:
    """Builds deduplicated ocr_entities and M:N asset_ocr_mentions."""
    entities_by_key: dict[tuple[str, str], dict] = {}
    mentions: list[dict] = []
    total_rows = len(ocr_rows)

    if on_progress:
        on_progress(0, max(total_rows, 1), "Loading spaCy en_core_web_sm...")

    for idx, row in enumerate(ocr_rows, start=1):
        aid = row["asset_id"]
        if aid not in valid_asset_ids:
            continue

        raw_conf = row.get("avg_confidence")
        confidence = None
        if raw_conf is not None:
            confidence = round(min(1.0, max(0.0, float(raw_conf))), 3)

        for entity_text, entity_type, snippet in _extract_entities_from_text(row.get("full_text") or ""):
            key = (entity_text, entity_type)
            if key not in entities_by_key:
                entities_by_key[key] = {
                    "entity_text": entity_text,
                    "entity_type": entity_type,
                }
            mentions.append({
                "asset_id": aid,
                "ocr_key": key,
                "raw_snippet": snippet,
                "ocr_confidence": confidence,
            })

        if on_progress and (idx % 25 == 0 or idx == total_rows):
            on_progress(
                idx,
                total_rows,
                f"OCR: {idx}/{total_rows} docs ({len(entities_by_key)} unique entities)",
            )

    return list(entities_by_key.values()), mentions
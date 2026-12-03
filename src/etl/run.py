import argparse
import time
from etl.extract import extract_all
from etl.enrich import enrich_all
from etl.load import load_all


def main():
    parser = argparse.ArgumentParser(description="Migrate and enrich Immich data into local analytics Postgres.")
    parser.add_argument(
        "--skip-external",
        action="store_true",
        help="Skip Nominatim geocoding and Open-Meteo weather API calls (fast core migration).",
    )
    parser.add_argument(
        "--skip-ocr",
        action="store_true",
        help="Skip spaCy/regex OCR entity extraction.",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("1/3 Extracting user-scoped snapshot from NAS Immich Postgres...")
    snapshot = extract_all()
    print(f"    Extracted {len(snapshot['assets'])} assets.")

    print("2/3 Enriching metadata, geo/trips, weather, and OCR entities...")
    enriched = enrich_all(
        snapshot,
        skip_external_apis=args.skip_external,
        skip_ocr=args.skip_ocr,
    )

    print("3/3 Loading all 15 tables into local analytics Postgres...")
    counts = load_all(enriched)

    elapsed = time.perf_counter() - t0
    print(f"\nMigration complete in {elapsed:.1f}s:")
    for table, count in counts.items():
        print(f"  - {table}: {count} rows")


if __name__ == "__main__":
    main()
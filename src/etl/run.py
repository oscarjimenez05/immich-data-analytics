import sys
sys.stdout.reconfigure(line_buffering=True)
import argparse
import time
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table

from etl.db import get_source_conn
from etl.enrich import enrich_all
from etl.extract import (
    fetch_user_assets,
    fetch_user_faces,
    fetch_user_memories,
    fetch_user_ocr,
    fetch_user_people,
    fetch_user_stacks,
    fetch_user_tags,
)
from etl.load import load_all

console = Console(width=140, force_terminal=True)


def extract_with_progress(progress: Progress) -> dict[str, list[dict]]:
    task = progress.add_task("[cyan]1/3 Extract[/cyan] Connecting to NAS Immich...", total=7)
    with get_source_conn() as conn:
        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching assets & EXIF...")
        assets = fetch_user_assets(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching stacks...")
        stacks = fetch_user_stacks(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching people...")
        people = fetch_user_people(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching face boxes...")
        faces = fetch_user_faces(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching memories...")
        memories_data = fetch_user_memories(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching tags...")
        tags_data = fetch_user_tags(conn)
        progress.advance(task)

        progress.update(task, description="[cyan]1/3 Extract[/cyan] Fetching OCR text...")
        ocr = fetch_user_ocr(conn)
        progress.advance(task)

    progress.update(
        task,
        description=f"[green]1/3 Extract[/green] Done ({len(assets):,} assets, {len(ocr):,} OCR docs)",
    )
    return {
        "assets": assets,
        "stacks": stacks,
        "people": people,
        "faces": faces,
        "memories": memories_data["memories"],
        "memory_assets": memories_data["memory_assets"],
        "tags": tags_data["tags"],
        "asset_tags": tags_data["asset_tags"],
        "ocr": ocr,
    }


def main():
    parser = argparse.ArgumentParser(description="Migrate and enrich Immich data into local analytics Postgres.")
    parser.add_argument(
        "--skip-external",
        action="store_true",
        help="Skip Nominatim geocoding and Open-Meteo weather API calls.",
    )
    parser.add_argument(
        "--skip-ocr",
        action="store_true",
        help="Skip spaCy/regex OCR entity extraction.",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    console.rule("[bold blue]Immich Analytics ETL Pipeline[/bold blue]")

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=20),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=console,
        expand=True,
    )

    with progress:
        # Stage 1: Extract
        snapshot = extract_with_progress(progress)

        # Stage 2: Enrich (create tasks upfront so user sees full pipeline plan)
        core_task = progress.add_task("[cyan]2a. Enrich Core[/cyan] Normalizing EXIF, stacks, faces...", total=1)

        if args.skip_external:
            geo_task = progress.add_task("[dim]2b. Enrich Geo/Trips[/dim] Skipped (--skip-external)", total=1, completed=1)
            weather_task = progress.add_task("[dim]2c. Enrich Weather[/dim] Skipped (--skip-external)", total=1, completed=1)
        else:
            gps_count = sum(1 for a in snapshot["assets"] if a.get("latitude") is not None and a.get("longitude") is not None)
            geo_task = progress.add_task(
                "[cyan]2b. Enrich Geo/Trips[/cyan] Waiting...",
                total=max(gps_count, 1),
            )
            weather_task = progress.add_task(
                "[cyan]2c. Enrich Weather[/cyan] Waiting...",
                total=1,
            )

        if args.skip_ocr:
            ocr_task = progress.add_task("[dim]2d. Enrich OCR[/dim] Skipped (--skip-ocr)", total=1, completed=1)
        else:
            ocr_task = progress.add_task(
                "[cyan]2d. Enrich OCR[/cyan] Waiting...",
                total=max(len(snapshot["ocr"]), 1),
            )

        def on_core_done(data):
            progress.update(
                core_task,
                completed=1,
                description=(
                    f"[green]2a. Enrich Core[/green] "
                    f"{len(data['cameras'])} cameras, {len(data['stacks'])} stacks, {len(data['faces']):,} faces"
                ),
            )
            progress.refresh()

        def on_geo_progress(current, total, msg):
            is_done = current >= total
            prefix = "[green]2b. Enrich Geo/Trips[/green]" if is_done else "[cyan]2b. Enrich Geo/Trips[/cyan]"
            progress.update(geo_task, completed=current, total=max(total, 1), description=f"{prefix} {msg}")
            progress.refresh()

        def on_weather_progress(current, total, msg):
            is_done = current >= total
            prefix = "[green]2c. Enrich Weather[/green]" if is_done else "[cyan]2c. Enrich Weather[/cyan]"
            progress.update(weather_task, completed=current, total=max(total, 1), description=f"{prefix} {msg}")
            progress.refresh()

        def on_ocr_progress(current, total, msg):
            is_done = current >= total
            prefix = "[green]2d. Enrich OCR[/green]" if is_done else "[cyan]2d. Enrich OCR[/cyan]"
            progress.update(ocr_task, completed=current, total=max(total, 1), description=f"{prefix} {msg}")
            progress.refresh()

        enriched = enrich_all(
            snapshot,
            skip_external_apis=args.skip_external,
            skip_ocr=args.skip_ocr,
            on_core_done=on_core_done,
            on_geo_progress=on_geo_progress,
            on_weather_progress=on_weather_progress,
            on_ocr_progress=on_ocr_progress,
        )

        # Ensure external/OCR tasks mark green at 100% if there were 0 GPS or 0 OCR rows
        if not args.skip_external:
            progress.update(
                geo_task,
                completed=progress.tasks[geo_task].total,
                description=f"[green]2b. Enrich Geo/Trips[/green] {len(enriched['cities'])} cities, {len(enriched['places'])} places, {len(enriched['trips'])} trips",
            )
            progress.update(
                weather_task,
                completed=progress.tasks[weather_task].total,
                description=f"[green]2c. Enrich Weather[/green] {len(enriched['weather_observations']):,} hourly grid records",
            )
            progress.refresh()
        if not args.skip_ocr:
            progress.update(
                ocr_task,
                completed=progress.tasks[ocr_task].total,
                description=f"[green]2d. Enrich OCR[/green] {len(enriched['ocr_entities']):,} entities, {len(enriched['asset_ocr_mentions']):,} mentions",
            )
            progress.refresh()

        # Stage 3: Load
        load_task = progress.add_task("[cyan]3/3 Load Postgres[/cyan] Upserting all 15 tables...", total=1)
        counts = load_all(enriched)
        progress.update(load_task, completed=1, description="[green]3/3 Load Postgres[/green] Committed all 15 tables")
        progress.refresh()

    elapsed = time.perf_counter() - t0

    summary = Table(title=f"Migration Summary ({elapsed:.1f}s)", show_header=True, header_style="bold magenta")
    summary.add_column("Table", style="cyan")
    summary.add_column("Rows Upserted", justify="right", style="green")
    for table, count in counts.items():
        summary.add_row(table, f"{count:,}")
    console.print(summary)


if __name__ == "__main__":
    main()
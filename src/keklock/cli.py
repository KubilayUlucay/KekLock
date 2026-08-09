from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from keklock.config import settings
from keklock.ingest import matches as ingest
from keklock.sources.deadlock_api import DeadlockAPI

app = typer.Typer(help="Deadlock post-game analysis.", no_args_is_help=True)
console = Console()


@app.command()
def history(limit: int = 20) -> None:
    """List recent matches for the configured account."""
    with DeadlockAPI() as api:
        df = ingest.match_history(api)

    table = Table(title=f"Account {settings.account_id} — {df.height} matches")
    for col in ("match_id", "hero_id", "player_kills", "player_deaths", "player_assists",
                "net_worth", "match_duration_s", "player_match_outcome"):
        table.add_column(col)
    for row in df.head(limit).iter_rows(named=True):
        table.add_row(*(str(row.get(c, "")) for c in (
            "match_id", "hero_id", "player_kills", "player_deaths", "player_assists",
            "net_worth", "match_duration_s", "player_match_outcome")))
    console.print(table)


@app.command()
def ingest_match(match_id: int, refresh: bool = False) -> None:
    """Fetch one match and write its derived parquet tables."""
    with DeadlockAPI() as api:
        counts = ingest.ingest_match(api, match_id, refresh=refresh)
    for name, n in counts.items():
        console.print(f"  {name:<12} {n:>7,} rows")


@app.command()
def ingest_recent(limit: int = 10) -> None:
    """Fetch the N most recent matches."""
    ok = skipped = failed = 0
    with DeadlockAPI() as api:
        df = ingest.match_history(api)
        for match_id in df.head(limit)["match_id"].to_list():
            try:
                counts = ingest.ingest_match(api, int(match_id))
            except Exception as exc:  # noqa: BLE001 - one bad match must not stop a backfill
                failed += 1
                console.print(f"[red]{match_id}  failed: {type(exc).__name__}: {exc}[/red]")
                continue
            if counts.get("timeline", 0) == 0:
                skipped += 1
                console.print(f"[yellow]{match_id}  no match_paths, coarse tables only[/yellow]")
            else:
                ok += 1
                console.print(f"{match_id}  " + "  ".join(f"{k}={v}" for k, v in counts.items()))
    console.print(f"\n[bold]{ok} with timeline, {skipped} without, {failed} failed[/bold]")


@app.command()
def snapshot() -> None:
    """Capture a patch-versioned snapshot of heroes, items and game constants."""
    from keklock.meta import snapshot as snap

    with DeadlockAPI() as api:
        out = snap.capture(api)
    s = snap.load()
    console.print(f"captured client_version [bold]{s.client_version}[/bold] ({s.captured_at})")
    console.print(f"  {len(s.heroes)} heroes, {len(s.items)} items -> {out}")


if __name__ == "__main__":
    app()

"""Fetch matches and write derived tables to parquet."""

from __future__ import annotations

from typing import Any

import polars as pl

from keklock.config import settings
from keklock.derive import paths as derive
from keklock.sources.deadlock_api import DeadlockAPI

TABLES = {
    "timeline": derive.timeline,
    "deaths": derive.deaths,
    "stats": derive.stats,
    "objectives": derive.objectives,
}


def ingest_match(api: DeadlockAPI, match_id: int, *, refresh: bool = False) -> dict[str, int]:
    """Fetch one match and write its derived tables. Returns row counts."""
    settings.ensure_dirs()
    metadata = api.match_metadata(match_id, refresh=refresh)

    counts: dict[str, int] = {}
    for name, fn in TABLES.items():
        df = fn(metadata)
        out_dir = settings.parquet_dir / name
        out_dir.mkdir(parents=True, exist_ok=True)
        if df.is_empty():
            counts[name] = 0
            continue
        df.write_parquet(out_dir / f"{match_id}.parquet")
        counts[name] = df.height
    return counts


def match_history(api: DeadlockAPI, account_id: int | None = None) -> pl.DataFrame:
    rows: list[dict[str, Any]] = api.match_history(account_id)
    df = pl.DataFrame(rows, infer_schema_length=None).sort("start_time", descending=True)
    settings.ensure_dirs()
    df.write_parquet(settings.parquet_dir / "match_history.parquet")
    return df

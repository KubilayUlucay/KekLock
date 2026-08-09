"""Compute our own high-rank item baselines from the public DuckLake snapshot.

deadlock-api's analytics endpoints are key-gated, but the underlying database
is published openly as Parquet. Computing the baseline ourselves is actually
preferable: we choose the cohort, the recency window and the confounders we
control for, rather than inheriting someone else's choices.

Cost control matters here - match_player is ~279 GB across 99 shards. Every
query below prunes columns (Parquet reads only what is selected) and filters on
hero, badge and a recent match_id floor.
"""

from __future__ import annotations

import duckdb
import polars as pl

from keklock.config import settings

DUCKLAKE_URL = "ducklake:https://s3-cache.deadlock-api.com/fast/db_snapshot.ducklake"

#: Matches above this id are recent. Keeps the scan small and the meta current.
RECENT_MATCH_ID = 94_000_000


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""
        INSTALL ducklake; LOAD ducklake;
        INSTALL httpfs; LOAD httpfs;
        CREATE OR REPLACE SECRET deadlock_s3 (
            TYPE S3, KEY_ID '', SECRET '',
            ENDPOINT 's3-cache.deadlock-api.com', URL_STYLE 'path', USE_SSL true
        );
    """)
    con.execute(f"ATTACH '{DUCKLAKE_URL}' AS db (READ_ONLY)")
    con.execute("USE db.main")
    return con


def item_baseline(
    con: duckdb.DuckDBPyConnection,
    hero_id: int,
    min_badge: int,
    max_badge: int | None = None,
) -> pl.DataFrame:
    """Pick rate, win rate and buy timing per item for one hero in one bracket."""
    badge_clause = f"AND average_badge >= {min_badge}"
    if max_badge is not None:
        badge_clause += f" AND average_badge <= {max_badge}"

    sql = f"""
    WITH pool AS (
        SELECT match_id, won,
               "items.item_id"     AS item_ids,
               "items.game_time_s" AS buy_times,
               "items.sold_time_s" AS sell_times
        FROM match_player
        WHERE hero_id = {hero_id}
          AND match_id > {RECENT_MATCH_ID}
          AND average_badge IS NOT NULL
          {badge_clause}
    ),
    total AS (SELECT count(*) AS n, sum(won::INT) AS wins FROM pool),
    flat AS (
        SELECT
            match_id,
            won,
            unnest(item_ids)   AS item_id,
            unnest(buy_times)  AS bought_s,
            unnest(sell_times) AS sold_s
        FROM pool
    ),
    first_buy AS (
        SELECT match_id, won, item_id,
               min(bought_s) AS bought_s,
               max(sold_s)   AS sold_s
        FROM flat
        GROUP BY match_id, won, item_id
    )
    SELECT
        f.item_id,
        count(*)                                          AS matches,
        (SELECT n FROM total)                             AS pool_matches,
        round(count(*) * 100.0 / (SELECT n FROM total), 1) AS pick_rate,
        round(avg(f.won::INT) * 100, 1)                   AS win_rate,
        round((SELECT wins * 100.0 / n FROM total), 1)     AS pool_win_rate,
        round(median(f.bought_s))                          AS median_buy_s,
        round(avg(CASE WHEN f.sold_s > f.bought_s THEN 1 ELSE 0 END) * 100, 1) AS sold_pct
    FROM first_buy f
    GROUP BY f.item_id
    HAVING count(*) >= 30
    ORDER BY matches DESC
    """
    return pl.from_arrow(con.sql(sql).arrow())


def cache_baseline(hero_id: int, min_badge: int, df: pl.DataFrame) -> None:
    out = settings.parquet_dir / "baselines"
    out.mkdir(parents=True, exist_ok=True)
    df.write_parquet(out / f"items_hero{hero_id}_badge{min_badge}.parquet")

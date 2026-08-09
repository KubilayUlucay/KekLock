"""Critique buying decisions against a self-computed high-rank baseline.

Reference cohort: badge 91+ (Phantom and above), recent matches only, taken
from the public DuckLake snapshot. Item and hero names resolve against the
captured patch snapshot, so nothing that no longer exists can be recommended.

Two things this is careful about:

* Abilities are filtered out. They appear in the same array as purchases and
  show ~100% "pick rate", which would swamp the comparison with noise.
* Win rate is reported as a delta against the cohort's own win rate. Infernus
  wins 46.2% of games at this bracket, so a 49% item is good, not bad. Raw win
  rate would invert that judgement.
"""

from __future__ import annotations

import gzip
import json

import polars as pl

from keklock.config import settings
from keklock.derive.items import purchases
from keklock.meta import snapshot as snap

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(40)
pl.Config.set_tbl_width_chars(170)

ME = 176980248
HERO_ID = 1  # Infernus, most played
MIN_BADGE = 91

s = snap.load()
print(f"snapshot client_version {s.client_version} ({s.captured_at})\n")

# ------------------------------------------------------------- baseline ---
base = pl.read_parquet(settings.parquet_dir / "baselines" / f"items_hero{HERO_ID}_badge{MIN_BADGE}.parquet")
pool_n = int(base["pool_matches"][0])
pool_wr = float(base["pool_win_rate"][0])

base = (
    base.filter(pl.col("item_id").map_elements(s.is_shop_item, return_dtype=pl.Boolean))
    .with_columns(
        item=pl.col("item_id").map_elements(s.item_name, return_dtype=pl.String),
        wr_delta=(pl.col("win_rate") - pool_wr).round(1),
    )
    .rename({"pick_rate": "ref_pick", "median_buy_s": "ref_buy_s", "sold_pct": "ref_sold_pct"})
)
print(f"reference: {pool_n:,} {s.hero_name(HERO_ID)} matches at badge {MIN_BADGE}+, "
      f"cohort win rate {pool_wr}%")
print(f"           {base.height} shop items after removing abilities\n")

# ------------------------------------------------------------------ mine ---
rows = []
for path in sorted(settings.raw_dir.glob("metadata_*.json.gz")):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        md = json.load(fh)
    p = purchases(md, s)
    if not p.is_empty():
        rows.append(p)

mine = pl.concat(rows).filter((pl.col("account_id") == ME) & (pl.col("hero_id") == HERO_ID))
my_n = mine["match_id"].n_unique()
print(f"mine: {mine.height} purchases over {my_n} {s.hero_name(HERO_ID)} matches\n")

my_items = mine.group_by("item_id").agg(
    bought_in=pl.col("match_id").n_unique(),
    my_buy_s=pl.col("bought_s").median().round(0),
    my_sold_pct=(pl.col("was_sold").mean() * 100).round(0),
).with_columns(my_pick=(pl.col("bought_in") / my_n * 100).round(0))

m = base.join(my_items, on="item_id", how="full", coalesce=True).with_columns(
    item=pl.coalesce(pl.col("item")),
    my_pick=pl.col("my_pick").fill_null(0),
    ref_pick=pl.col("ref_pick").fill_null(0),
)

print("=" * 104)
print("1. STAPLES YOU ARE MISSING  (they buy it, you mostly do not)")
print("=" * 104)
print(
    m.filter((pl.col("ref_pick") >= 40) & (pl.col("my_pick") <= 40))
    .sort("ref_pick", descending=True)
    .select("item", "ref_pick", "my_pick", "wr_delta", "ref_buy_s", "ref_sold_pct")
    .head(14)
)

print("\n" + "=" * 104)
print("2. ITEMS YOU BUY THAT THEY DO NOT")
print("=" * 104)
print(
    m.filter((pl.col("my_pick") >= 35) & (pl.col("ref_pick") < 25))
    .sort("my_pick", descending=True)
    .select("item", "my_pick", "ref_pick", "wr_delta", "my_buy_s", "ref_buy_s")
    .head(14)
)

print("\n" + "=" * 104)
print("3. TIMING  (both buy it, but you are late)")
print("=" * 104)
print(
    m.filter((pl.col("my_pick") >= 35) & (pl.col("ref_pick") >= 35))
    .with_columns(late_s=(pl.col("my_buy_s") - pl.col("ref_buy_s")).round(0))
    .sort("late_s", descending=True)
    .select("item", "my_buy_s", "ref_buy_s", "late_s", "my_pick", "ref_pick", "wr_delta")
    .head(14)
)

print("\n" + "=" * 104)
print("4. SELLING  (they sell these, do you?)")
print("=" * 104)
print(
    m.filter((pl.col("ref_sold_pct") >= 40) & (pl.col("my_pick") >= 25))
    .with_columns(sell_gap=(pl.col("ref_sold_pct") - pl.col("my_sold_pct")).round(0))
    .sort("ref_sold_pct", descending=True)
    .select("item", "ref_sold_pct", "my_sold_pct", "sell_gap", "ref_buy_s", "my_buy_s")
    .head(14)
)

print("\n" + "=" * 104)
print("5. HIGHEST-VALUE ITEMS IN THE BRACKET  (win-rate delta, min 20% pick)")
print("=" * 104)
print(
    m.filter((pl.col("ref_pick") >= 20) & pl.col("wr_delta").is_not_null())
    .sort("wr_delta", descending=True)
    .select("item", "wr_delta", "ref_pick", "my_pick", "ref_buy_s")
    .head(14)
)

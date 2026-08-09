"""Critique buying decisions against what high-rated players do.

Every claim here resolves against the captured patch snapshot, so an item that
no longer exists cannot be recommended. The reference population is pulled live
from deadlock-api analytics rather than from anything I remember about the
game, because the game changes every couple of weeks and my memory of it does
not.

Reference bracket is Phantom+ (badge 91+). Two endpoints do the work:
  item-stats      average buy/sell timing per item
  item-flow-stats per-phase pick and win rates, carrying `adjusted_win_rate`,
                  which re-weights win rate across net-worth-at-buy buckets.
                  Raw win rate is badly confounded: players who are already
                  ahead buy more items and buy them sooner, so expensive items
                  look better than they are.
"""

from __future__ import annotations

import gzip
import json

import polars as pl

from keklock.config import settings
from keklock.derive.items import purchases
from keklock.meta import snapshot as snap
from keklock.sources.deadlock_api import DeadlockAPI

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(50)
pl.Config.set_tbl_width_chars(170)

ME = 176980248
HIGH_BADGE = 91  # Phantom I and above
MIN_MATCHES = 5  # below this, "his pick rate" is noise

s = snap.load()
print(f"snapshot: client_version {s.client_version} ({s.captured_at})")
print(f"          {len(s.heroes)} heroes, {len(s.items)} items\n")

# ---------------------------------------------------------------- mine ----
rows = []
for path in sorted(settings.raw_dir.glob("metadata_*.json.gz")):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        md = json.load(fh)
    p = purchases(md, s)
    if not p.is_empty():
        rows.append(p)

allp = pl.concat(rows)
mine = allp.filter(pl.col("account_id") == ME)
print(f"my purchases: {mine.height} across {mine['match_id'].n_unique()} matches")

by_hero = (
    mine.group_by("hero_id")
    .agg(matches=pl.col("match_id").n_unique(), buys=pl.len())
    .with_columns(hero=pl.col("hero_id").map_elements(s.hero_name, return_dtype=pl.String))
    .sort("matches", descending=True)
)
print(by_hero)

HERO_ID = int(by_hero.filter(pl.col("matches") >= MIN_MATCHES)["hero_id"][0])
print(f"\nreviewing most-played hero: {s.hero_name(HERO_ID)} (id {HERO_ID})\n")

my_hero = mine.filter(pl.col("hero_id") == HERO_ID)
n_my_matches = my_hero["match_id"].n_unique()
print(f"{my_hero.height} purchases over {n_my_matches} matches\n")

my_items = (
    my_hero.group_by("item_id", "item_name", "slot_type", "tier")
    .agg(
        bought_in=pl.col("match_id").n_unique(),
        median_buy_s=pl.col("bought_s").median().round(0),
        sold_pct=(pl.col("was_sold").mean() * 100).round(0),
    )
    .with_columns(my_pick_rate=(pl.col("bought_in") / n_my_matches * 100).round(0))
)

# ------------------------------------------------------------ reference ---
with DeadlockAPI() as api:
    flow = api.item_flow_stats(hero_ids=str(HERO_ID), min_average_badge=HIGH_BADGE, min_matches=20)
    istats = api.item_stats(
        hero_ids=str(HERO_ID), min_average_badge=HIGH_BADGE, min_matches=50
    )

baseline_matches = flow["baseline"]["matches"]
print(f"reference: {baseline_matches:,} {s.hero_name(HERO_ID)} matches at badge {HIGH_BADGE}+\n")

nodes = pl.DataFrame(flow["nodes"]).with_columns(
    item_name=pl.col("item_id").map_elements(s.item_name, return_dtype=pl.String)
)

# collapse phases -> overall pick rate and adjusted win rate per item
ref = (
    nodes.group_by("item_id", "item_name")
    .agg(
        ref_matches=pl.col("matches").sum(),
        ref_adj_wr=(pl.col("adjusted_win_rate") * pl.col("matches")).sum() / pl.col("matches").sum(),
        first_phase=pl.col("column").min(),
    )
    .with_columns(ref_pick_rate=(pl.col("ref_matches") / baseline_matches * 100).round(0))
)

timing = (
    pl.DataFrame(istats).group_by("item_id").agg(ref_buy_s=pl.col("avg_buy_time_s").mean().round(0))
    if istats
    else pl.DataFrame()
)

merged = ref.join(my_items, on="item_id", how="full", coalesce=True)
if not timing.is_empty():
    merged = merged.join(timing.select("item_id", "ref_buy_s"), on="item_id", how="left")

merged = merged.with_columns(
    item=pl.coalesce(pl.col("item_name"), pl.col("item_name_right")),
    my_pick_rate=pl.col("my_pick_rate").fill_null(0),
    ref_pick_rate=pl.col("ref_pick_rate").fill_null(0),
).with_columns(gap=pl.col("ref_pick_rate") - pl.col("my_pick_rate"))

print("=" * 100)
print(f"WHAT HIGH-RATED {s.hero_name(HERO_ID).upper()} PLAYERS BUY THAT YOU DO NOT")
print("=" * 100)
print(
    merged.filter((pl.col("ref_pick_rate") >= 25) & (pl.col("my_pick_rate") < 25))
    .sort("ref_pick_rate", descending=True)
    .select(
        "item", "ref_pick_rate", "my_pick_rate", "gap",
        ref_adj_wr=(pl.col("ref_adj_wr") * 100).round(1),
        ref_buy_s=pl.col("ref_buy_s"),
    )
    .head(15)
)

print("\n" + "=" * 100)
print("WHAT YOU BUY THAT THEY DO NOT")
print("=" * 100)
print(
    merged.filter((pl.col("my_pick_rate") >= 30) & (pl.col("ref_pick_rate") < 20))
    .sort("my_pick_rate", descending=True)
    .select(
        "item", "my_pick_rate", "ref_pick_rate",
        ref_adj_wr=(pl.col("ref_adj_wr") * 100).round(1),
        my_median_buy_s=pl.col("median_buy_s"),
    )
    .head(15)
)

print("\n" + "=" * 100)
print("TIMING: items you both buy, but you buy late")
print("=" * 100)
print(
    merged.filter(
        (pl.col("my_pick_rate") >= 30)
        & (pl.col("ref_pick_rate") >= 30)
        & pl.col("ref_buy_s").is_not_null()
        & pl.col("median_buy_s").is_not_null()
    )
    .with_columns(delay_s=(pl.col("median_buy_s") - pl.col("ref_buy_s")).round(0))
    .sort("delay_s", descending=True)
    .select(
        "item",
        my_buy_s=pl.col("median_buy_s"),
        ref_buy_s=pl.col("ref_buy_s"),
        delay_s=pl.col("delay_s"),
        my_pick_rate=pl.col("my_pick_rate"),
        ref_pick_rate=pl.col("ref_pick_rate"),
    )
    .head(15)
)

"""Throwaway: work out what combat_type / move_type / health actually encode.

We know the columns exist but not their semantics, and guessing would poison
every downstream conclusion. So: correlate them against events we *do* know the
ground truth for (deaths), and look at the shape of the distributions.
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings

# The console here is cp1254; polars' default box drawing blows up on it.
pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(30)
pl.Config.set_tbl_width_chars(120)

MATCH_ID = 98047070

tl = pl.read_parquet(settings.parquet_dir / "timeline" / f"{MATCH_ID}.parquet")
deaths = pl.read_parquet(settings.parquet_dir / "deaths" / f"{MATCH_ID}.parquet")

print("=" * 70)
print("COORDINATE RANGE (dequantised world units)")
print(tl.select(
    x_min=pl.col("x").min(), x_max=pl.col("x").max(),
    y_min=pl.col("y").min(), y_max=pl.col("y").max(),
))

print("=" * 70)
print("HEALTH distribution")
print(tl.select("health").describe())

print("=" * 70)
print("MOVE_TYPE frequency")
print(tl.group_by("move_type").len().sort("move_type"))

print("=" * 70)
print("COMBAT_TYPE frequency")
print(tl.group_by("combat_type").len().sort("combat_type"))

# --- ground truth: what does state look like during a known death? ---------
print("=" * 70)
print("STATE AROUND KNOWN DEATHS (victim, t = death time)")

samples = []
for row in deaths.head(40).iter_rows(named=True):
    t, slot = row["t_s"], row["victim_slot"]
    if t is None:
        continue
    window = tl.filter(
        (pl.col("player_slot") == slot)
        & (pl.col("t_s") >= t - 2)
        & (pl.col("t_s") <= t + int(row["death_duration_s"] or 10))
    ).with_columns(offset=pl.col("t_s") - t)
    samples.append(window.select("offset", "health", "move_type", "combat_type"))

if samples:
    allw = pl.concat(samples)
    print("\nmean health / modal move_type by seconds relative to death:")
    print(
        allw.group_by("offset")
        .agg(
            n=pl.len(),
            mean_health=pl.col("health").mean().round(1),
            move_modes=pl.col("move_type").mode().sort().head(3),
            combat_modes=pl.col("combat_type").mode().sort().head(3),
        )
        .sort("offset")
        .head(20)
    )

# --- is there a move_type that only ever appears at 0 health? --------------
print("=" * 70)
print("move_type vs health == 0")
print(
    tl.with_columns(dead=(pl.col("health") == 0))
    .group_by("move_type", "dead")
    .len()
    .sort("move_type", "dead")
)

print("=" * 70)
print("combat_type vs mean health (is it a danger/engagement flag?)")
print(
    tl.group_by("combat_type")
    .agg(n=pl.len(), mean_health=pl.col("health").mean().round(1))
    .sort("combat_type")
)

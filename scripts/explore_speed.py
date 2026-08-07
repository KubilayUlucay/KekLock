"""Identify move_type by how fast the player is travelling in each state.

Speed is the giveaway: ziplines are far faster than sprinting, dead players
don't move at all. Combined with the death ground truth, this pins the enum
down without guessing.
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(40)
pl.Config.set_tbl_width_chars(140)

MATCH_ID = 98047070

tl = pl.read_parquet(settings.parquet_dir / "timeline" / f"{MATCH_ID}.parquet")
deaths = pl.read_parquet(settings.parquet_dir / "deaths" / f"{MATCH_ID}.parquet")

# --- 1. does health == 0 line up with death_details? ----------------------
tl = tl.with_columns(dead=(pl.col("health") == 0))

frac = []
for off in range(-3, 12):
    joined = deaths.select(
        pl.col("victim_slot").alias("player_slot"),
        (pl.col("t_s") + off).alias("t_s"),
    ).join(tl, on=["player_slot", "t_s"], how="inner")
    if joined.height:
        frac.append({"offset": off, "n": joined.height,
                     "pct_dead": round(joined["dead"].mean() * 100, 1)})
print("DEATH ALIGNMENT: % of victims showing health==0 at t+offset")
print(pl.DataFrame(frac))

print("\ntotal dead player-seconds:", tl["dead"].sum())
print("deaths x mean death_duration_s:",
      round(deaths.height * deaths["death_duration_s"].mean(), 0))

# --- 2. speed per move_type ----------------------------------------------
sp = (
    tl.sort("player_slot", "t_s")
    .with_columns(
        dx=pl.col("x").diff().over("player_slot"),
        dy=pl.col("y").diff().over("player_slot"),
        dt=pl.col("t_s").diff().over("player_slot"),
    )
    .with_columns(speed=((pl.col("dx") ** 2 + pl.col("dy") ** 2).sqrt() / pl.col("dt")))
    .filter(pl.col("speed").is_not_null() & (pl.col("dt") == 1))
)

print("\nSPEED (world units/sec) BY MOVE_TYPE")
print(
    sp.group_by("move_type")
    .agg(
        n=pl.len(),
        pct_dead=(pl.col("dead").mean() * 100).round(1),
        median_speed=pl.col("speed").median().round(0),
        p90_speed=pl.col("speed").quantile(0.9).round(0),
        max_speed=pl.col("speed").max().round(0),
        mean_health=pl.col("health").mean().round(0),
    )
    .sort("median_speed")
)

print("\nSPEED BY COMBAT_TYPE")
print(
    sp.group_by("combat_type")
    .agg(
        n=pl.len(),
        pct_dead=(pl.col("dead").mean() * 100).round(1),
        median_speed=pl.col("speed").median().round(0),
        mean_health=pl.col("health").mean().round(0),
    )
    .sort("combat_type")
)

# --- 3. is combat_type 1 really PvP? -------------------------------------
# Ground truth: at the moment of a kill, both the victim and the killer must
# be in player combat. If combat_type 1 dominates for both, that settles it.
print("\nCOMBAT_TYPE at the moment of a kill, victim vs killer")


def state_at(slot_col: str) -> pl.DataFrame:
    return (
        deaths.filter(pl.col(slot_col).is_not_null())
        .select(
            pl.col(slot_col).cast(pl.Int32).alias("player_slot"),
            pl.col("t_s").cast(pl.Int64),
        )
        .join(tl.with_columns(pl.col("t_s").cast(pl.Int64)), on=["player_slot", "t_s"], how="inner")
    )


for label, col in (("victims", "victim_slot"), ("killers", "killer_slot")):
    df = state_at(col)
    dist = df.group_by("combat_type").len().sort("combat_type")
    total = dist["len"].sum()
    pretty = ", ".join(
        f"type {r['combat_type']}: {r['len']} ({round(r['len'] / total * 100)}%)"
        for r in dist.iter_rows(named=True)
    )
    print(f"  {label:<8} n={total}  {pretty}")

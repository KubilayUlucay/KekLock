"""Sanity-check the zone model, then take a first real look at qubiq's habits.

The validation that matters: during the laning phase, a player should be found
in the lane they were assigned to. If the lane geometry were wrong this would
collapse, so it doubles as a test of the whole coordinate pipeline.
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings
from keklock.derive.enums import CombatType
from keklock.derive.zones import with_zones

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(40)
pl.Config.set_tbl_width_chars(150)

ME = 176980248
LANING_END_S = 480

tl = with_zones(pl.read_parquet(settings.parquet_dir / "timeline" / "*.parquet"))
alive = tl.filter(pl.col("health") > 0)

print("VALIDATION - are players in their assigned lane during laning?")
laning = alive.filter(pl.col("t_s") <= LANING_END_S)
print(
    laning.group_by("assigned_lane")
    .agg(
        n=pl.len(),
        pct_on_assigned_lane=((pl.col("lane") == pl.col("assigned_lane")).mean() * 100).round(1),
        pct_in_any_lane=(pl.col("lane").is_not_null().mean() * 100).round(1),
        pct_own_half=((pl.col("forward_y") < 0).mean() * 100).round(1),
    )
    .sort("assigned_lane")
)

print("\nZONE MIX BY PHASE (all players, all matches)")
phased = alive.with_columns(
    phase=pl.when(pl.col("t_s") <= 480).then(pl.lit("1 laning"))
    .when(pl.col("t_s") <= 1200).then(pl.lit("2 mid"))
    .otherwise(pl.lit("3 late"))
)
print(
    phased.group_by("phase", "zone")
    .len()
    .with_columns(pct=(pl.col("len") / pl.col("len").sum().over("phase") * 100).round(1))
    .sort("phase", "zone")
)

# ---------------------------------------------------------------- qubiq ---
print("\n" + "=" * 78)
print("QUBIQ vs EVERYONE ELSE")
print("=" * 78)

me_flag = pl.when(pl.col("account_id") == ME).then(pl.lit("qubiq")).otherwise(pl.lit("others"))
tagged = alive.with_columns(who=me_flag)

print("\nShare of alive time spent in each zone")
print(
    tagged.group_by("who", "zone")
    .len()
    .with_columns(pct=(pl.col("len") / pl.col("len").sum().over("who") * 100).round(1))
    .pivot(on="zone", index="who", values="pct")
)

print("\nCombat state mix (share of alive time)")
print(
    tagged.group_by("who", "combat_type")
    .len()
    .with_columns(pct=(pl.col("len") / pl.col("len").sum().over("who") * 100).round(1))
    .pivot(on="combat_type", index="who", values="pct")
)

print("\nAggression / risk profile")
print(
    tagged.group_by("who").agg(
        n=pl.len(),
        pct_enemy_half=((pl.col("forward_y") > 0).mean() * 100).round(1),
        pct_fighting_heroes=((pl.col("combat_type") == CombatType.PLAYER).mean() * 100).round(1),
        median_health=pl.col("health").median(),
        pct_below_30hp=((pl.col("health") < 30).mean() * 100).round(1),
    )
)

print("\nDeath rate: dead player-seconds as a share of match time")
print(
    tl.with_columns(who=me_flag)
    .group_by("who")
    .agg(pct_dead=((pl.col("health") == 0).mean() * 100).round(1))
)

"""Which fights did qubiq miss, and what was he doing instead?

"Low kill participation" is a symptom. This asks the diagnostic question: at
the moment a real fight was happening, where was he on the map, how far away,
and was he farming, rotating, dead, or already engaged elsewhere?
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings
from keklock.derive.enums import CombatType
from keklock.derive.fights import detect_fights, locate_player
from keklock.derive.zones import with_zones

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(30)
pl.Config.set_tbl_width_chars(160)

ME = 176980248

tl = with_zones(pl.read_parquet(settings.parquet_dir / "timeline" / "*.parquet"))
print(f"timeline: {tl.height:,} rows, {tl['match_id'].n_unique()} matches")

fights, fight_seconds = detect_fights(tl)
print(f"detected {fights.height:,} fights\n")

print("FIGHT SIZE DISTRIBUTION")
print(
    fights.group_by("peak_fighters")
    .agg(n=pl.len(), median_duration_s=pl.col("duration_s").median())
    .sort("peak_fighters")
)

# Only fights involving his team are his to join.
my_team = (
    tl.filter(pl.col("account_id") == ME)
    .select("match_id", my_team=pl.col("team"))
    .unique()
)

located = locate_player(fights, fight_seconds, tl, ME).join(my_team, on="match_id", how="left")
located = located.filter(pl.col("secs_observed").is_not_null())

# A fight he could plausibly have joined: at least 4 players, lasting 4s+
real = located.filter((pl.col("peak_fighters") >= 4) & (pl.col("duration_s") >= 4))
print(f"\nfights with 4+ players lasting 4s+: {real.height}")

print("\nHIS INVOLVEMENT")
involved = real.with_columns(
    status=pl.when(pl.col("pct_dead") > 50)
    .then(pl.lit("dead for most of it"))
    .when(pl.col("pct_in_fight") >= 50)
    .then(pl.lit("in the fight"))
    .when(pl.col("pct_in_fight") > 0)
    .then(pl.lit("joined partially"))
    .otherwise(pl.lit("absent"))
)
print(
    involved.group_by("status")
    .agg(
        n=pl.len(),
        pct=(pl.len() / involved.height * 100).round(1),
        median_dist=pl.col("median_dist").median(),
    )
    .sort("n", descending=True)
)

print("\nWHEN ABSENT: how far away, and doing what?")
absent = involved.filter(pl.col("status") == "absent")
print(
    absent.group_by("modal_combat")
    .agg(n=pl.len(), median_dist=pl.col("median_dist").median(), min_dist=pl.col("min_dist").median())
    .sort("n", descending=True)
)

print("\nWHEN ABSENT: distance bands")
banded = absent.with_columns(
    band=pl.when(pl.col("median_dist") < 3000)
    .then(pl.lit("a. <3k  (right there)"))
    .when(pl.col("median_dist") < 6000)
    .then(pl.lit("b. 3-6k (one rotation)"))
    .when(pl.col("median_dist") < 10000)
    .then(pl.lit("c. 6-10k (far)"))
    .otherwise(pl.lit("d. >10k (other side of map)"))
)
print(
    banded.group_by("band")
    .agg(
        n=pl.len(),
        pct=(pl.len() / banded.height * 100).round(1),
        pct_farming=(
            pl.col("modal_combat").is_in([int(CombatType.NPC), int(CombatType.NPC_STATIONARY)]).mean() * 100
        ).round(0),
    )
    .sort("band")
)

print("\nSAME QUESTION, PER HERO")
print(
    involved.group_by("hero_id")
    .agg(
        fights=pl.len(),
        pct_present=((pl.col("status") == "in the fight").mean() * 100).round(1),
        pct_absent=((pl.col("status") == "absent").mean() * 100).round(1),
        median_dist_when_absent=pl.col("median_dist")
        .filter(pl.col("status") == "absent")
        .median()
        .round(0),
    )
    .sort("fights", descending=True)
)

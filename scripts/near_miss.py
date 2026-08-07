"""Drill into the fights he was standing next to and still did not join.

19.5% of the fights he missed happened within 3000 units of him. That is not a
rotation problem - he was already there. This asks what he was doing instead,
whether he had a good reason (low health, mid-rotation, just respawned), and
what those fights cost.
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings
from keklock.derive.enums import CombatType
from keklock.derive.fights import detect_fights, locate_player
from keklock.derive.zones import with_zones

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(30)
pl.Config.set_tbl_width_chars(165)

ME = 176980248
NEAR = 3000.0

tl = with_zones(pl.read_parquet(settings.parquet_dir / "timeline" / "*.parquet"))
deaths = pl.read_parquet(settings.parquet_dir / "deaths" / "*.parquet")

fights, fight_seconds = detect_fights(tl)
located = locate_player(fights, fight_seconds, tl, ME)
real = located.filter(
    (pl.col("peak_fighters") >= 4)
    & (pl.col("duration_s") >= 4)
    & pl.col("secs_observed").is_not_null()
)

near_miss = real.filter(
    (pl.col("pct_in_fight") == 0) & (pl.col("pct_dead") <= 50) & (pl.col("median_dist") < NEAR)
)
print(f"fights he was within {NEAR:.0f} units of and never joined: {near_miss.height}")

# --- what was his state during those? ------------------------------------
me_tl = tl.filter(pl.col("account_id") == ME)
windows = []
for f in near_miss.iter_rows(named=True):
    w = me_tl.filter(
        (pl.col("match_id") == f["match_id"])
        & (pl.col("t_s") >= f["start_s"])
        & (pl.col("t_s") <= f["end_s"])
    ).with_columns(fight_id=pl.lit(f["fight_id"]))
    windows.append(w)

if windows:
    ws = pl.concat(windows)
    print("\nHIS STATE while standing next to a fight he did not join")
    print(
        ws.group_by("fight_id")
        .agg(
            secs=pl.len(),
            median_hp=pl.col("health").median(),
            min_hp=pl.col("health").min(),
            modal_zone=pl.col("zone").drop_nulls().mode().first(),
            pct_npc_combat=(
                pl.col("combat_type")
                .is_in([int(CombatType.NPC), int(CombatType.NPC_STATIONARY)])
                .mean()
                * 100
            ).round(0),
            pct_idle=((pl.col("combat_type") == int(CombatType.NONE)).mean() * 100).round(0),
        )
        .select(
            median_hp_overall=pl.col("median_hp").median(),
            pct_of_cases_healthy=(pl.col("median_hp") >= 60).mean().round(3) * 100,
            pct_of_cases_farming=(pl.col("pct_npc_combat") >= 50).mean().round(3) * 100,
            pct_of_cases_idle=(pl.col("pct_idle") >= 50).mean().round(3) * 100,
        )
    )

    print("\nHealth band while nearby and not fighting")
    per = ws.group_by("fight_id").agg(median_hp=pl.col("health").median())
    print(
        per.with_columns(
            band=pl.when(pl.col("median_hp") < 30)
            .then(pl.lit("a. <30  (justified retreat)"))
            .when(pl.col("median_hp") < 60)
            .then(pl.lit("b. 30-60 (arguable)"))
            .otherwise(pl.lit("c. 60+  (no excuse)"))
        )
        .group_by("band")
        .agg(n=pl.len(), pct=(pl.len() / per.height * 100).round(1))
        .sort("band")
    )

# --- what did presence vs absence cost? ----------------------------------
print("\n" + "=" * 78)
print("FIGHT OUTCOMES: does his presence change the result?")
print("=" * 78)

my_team = tl.filter(pl.col("account_id") == ME).select("match_id", mine=pl.col("team")).unique()
slot_team = tl.select("match_id", "player_slot", "team").unique()

d = (
    deaths.join(
        slot_team.rename({"player_slot": "victim_slot", "team": "victim_team"}),
        on=["match_id", "victim_slot"],
        how="left",
    )
    .join(my_team, on="match_id", how="left")
    .select("match_id", "t_s", "victim_team", "mine")
)

rows = []
for f in real.iter_rows(named=True):
    k = d.filter(
        (pl.col("match_id") == f["match_id"])
        & (pl.col("t_s") >= f["start_s"] - 2)
        & (pl.col("t_s") <= f["end_s"] + 2)
    )
    if k.is_empty():
        continue
    mine = k["mine"][0]
    lost = k.filter(pl.col("victim_team") == mine).height
    killed = k.filter(pl.col("victim_team") != mine).height
    rows.append(
        {
            "fight_id": f["fight_id"],
            "present": (f["pct_in_fight"] or 0) >= 50,
            "kills_for": killed,
            "kills_against": lost,
            "net": killed - lost,
        }
    )

if rows:
    out = pl.DataFrame(rows)
    print(
        out.group_by("present")
        .agg(
            fights=pl.len(),
            mean_net_kills=pl.col("net").mean().round(2),
            pct_fights_won=((pl.col("net") > 0).mean() * 100).round(1),
            pct_fights_lost=((pl.col("net") < 0).mean() * 100).round(1),
        )
        .sort("present", descending=True)
    )

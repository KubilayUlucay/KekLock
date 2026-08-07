"""Control for hero role.

The naive "qubiq vs everyone" comparison is confounded: he mostly plays ranged
backline heroes, which position differently to a brawler by design. So compare
him only against other players on the same heroes, drawn from the same matches
(which means the same patch, lobby quality and map).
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

tl = with_zones(pl.read_parquet(settings.parquet_dir / "timeline" / "*.parquet"))

my_heroes = (
    tl.filter(pl.col("account_id") == ME)
    .group_by("match_id", "hero_id")
    .len()
    .group_by("hero_id")
    .agg(matches=pl.len())
    .sort("matches", descending=True)
)
print("HEROES QUBIQ PLAYED in this sample")
print(my_heroes)

hero_ids = my_heroes["hero_id"].to_list()

alive = tl.filter(pl.col("health") > 0)


def profile(df: pl.DataFrame, label: str) -> dict:
    return {
        "group": label,
        "player_secs": df.height,
        "pct_lane": round(df.filter(pl.col("zone") == "lane").height / df.height * 100, 1),
        "pct_jungle": round(df.filter(pl.col("zone") == "jungle").height / df.height * 100, 1),
        "pct_past_midline": round((df["forward_y"] > 0).mean() * 100, 1),
        "pct_fighting_heroes": round(
            (df["combat_type"] == CombatType.PLAYER).mean() * 100, 1
        ),
        "median_hp": df["health"].median(),
    }


print("\nSAME-HERO COMPARISON (only heroes qubiq played, same matches)")
rows = []
for hid in hero_ids:
    mine = alive.filter((pl.col("hero_id") == hid) & (pl.col("account_id") == ME))
    theirs = alive.filter((pl.col("hero_id") == hid) & (pl.col("account_id") != ME))
    if mine.height < 500 or theirs.height < 500:
        continue
    rows.append({"hero_id": hid, **profile(mine, "qubiq")})
    rows.append({"hero_id": hid, **profile(theirs, "same hero, others")})

if rows:
    print(pl.DataFrame(rows).sort("hero_id", "group", descending=[False, True]))

print("\nPOOLED across all heroes qubiq played")
mine = alive.filter(pl.col("account_id") == ME)
peers = alive.filter((pl.col("hero_id").is_in(hero_ids)) & (pl.col("account_id") != ME))
print(pl.DataFrame([profile(mine, "qubiq"), profile(peers, "same heroes, others")]))

# --- the kill-participation question -------------------------------------
# When a hero fight is happening somewhere, is he in it?
print("\nFIGHT PRESENCE: when >=2 players are fighting heroes, is he one of them?")
fight_secs = (
    alive.filter(pl.col("combat_type") == CombatType.PLAYER)
    .group_by("match_id", "t_s")
    .agg(fighters=pl.len())
    .filter(pl.col("fighters") >= 4)
)
print(f"  seconds with a 4+ player fight: {fight_secs.height:,}")

me_state = alive.filter(pl.col("account_id") == ME).select(
    "match_id", "t_s", "combat_type", "zone", "forward_y"
)
joined = fight_secs.join(me_state, on=["match_id", "t_s"], how="inner")
print(f"  of those, seconds where he was alive: {joined.height:,}")
print(
    joined.group_by("combat_type")
    .len()
    .with_columns(pct=(pl.col("len") / pl.col("len").sum() * 100).round(1))
    .sort("combat_type")
)

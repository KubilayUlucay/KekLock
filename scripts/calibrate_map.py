"""Calibrate map geometry without guessing.

The assets API gives objective positions as minimap-relative CSS values
(left/top in 0..1), not world units. Converting them requires knowing the
image orientation and aspect, which is not stated anywhere.

Instead of assuming, we calibrate against ground truth we already hold: during
the laning phase every player is, by definition, in their assigned lane. So the
observed positions of lane-1/3/4 players tell us where those lanes actually are
in world space, and we can then solve for the transform.
"""

from __future__ import annotations

import polars as pl

from keklock.config import settings
from keklock.sources.deadlock_api import DeadlockAPI

pl.Config.set_ascii_tables(True)
pl.Config.set_tbl_rows(40)
pl.Config.set_tbl_width_chars(140)

LANING_END_S = 480  # first 8 minutes

tl = pl.read_parquet(settings.parquet_dir / "timeline" / "*.parquet")
print(f"loaded {tl.height:,} timeline rows from {tl['match_id'].n_unique()} matches\n")

alive_laning = tl.filter(
    (pl.col("t_s") <= LANING_END_S) & (pl.col("health") > 0)
)

print("OBSERVED LANE POSITIONS during laning (median world coords)")
lanes = (
    alive_laning.group_by("team", "assigned_lane")
    .agg(
        n=pl.len(),
        med_x=pl.col("x").median().round(0),
        med_y=pl.col("y").median().round(0),
    )
    .sort("team", "assigned_lane")
)
print(lanes)

print("\nOBSERVED EXTENT (all samples, all matches)")
print(
    tl.select(
        x_min=pl.col("x").min().round(0), x_max=pl.col("x").max().round(0),
        y_min=pl.col("y").min().round(0), y_max=pl.col("y").max().round(0),
    )
)

# --- where do players spend time when they are NOT laning? ----------------
# Bases should show up as a dense cluster per team at the extremes of y.
print("\nTEAM SPAWN / BASE ANCHOR (median position in first 30 s)")
print(
    tl.filter(pl.col("t_s") <= 30)
    .group_by("team")
    .agg(n=pl.len(), med_x=pl.col("x").median().round(0), med_y=pl.col("y").median().round(0))
    .sort("team")
)

# --- reference geometry from the assets API -------------------------------
with DeadlockAPI() as api:
    mp = api.map_data()

radius = mp["radius"]
print(f"\nmap radius from assets API: {radius}")

print("\nZIPLINE ORIGINS (true 3D world coords)")
for i, z in enumerate(mp["zipline_paths"]):
    print(f"  path {i}: origin={[round(v) for v in z['origin']]}  color={z['color']}  "
          f"points={len(z['P0_points'])}")

print("\nOBJECTIVE MARKERS converted with x=(L*2-1)*r, y=(1-T*2)*r")
rows = []
for name, pos in mp["objective_positions"].items():
    L, T = pos["left_relative"], pos["top_relative"]
    rows.append({
        "objective": name,
        "L": L, "T": T,
        "world_x": round((L * 2 - 1) * radius),
        "world_y": round((1 - T * 2) * radius),
    })
print(pl.DataFrame(rows).sort("objective"))

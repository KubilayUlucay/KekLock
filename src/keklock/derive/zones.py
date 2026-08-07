"""Map geometry and zone classification.

Deliberately built from measured positions rather than the assets API's
objective markers. Those markers are minimap-relative CSS values (left/top in
0..1) whose conversion to world units needs an image aspect ratio that is not
documented anywhere; converting them naively puts the lanes ~1000 units off
centre and compresses their spacing by a third, which does not match where
players are actually observed to stand.

What we use instead:

* **Lane centres** measured from `assigned_lane` during the laning phase. Every
  player is in their assigned lane then, by definition, so their median
  position *is* the lane position. Calibrated over 15 matches / 446k samples.
* **Base anchors** from the zip-line spline origins in `/v1/assets/map`, which
  are true 3D world coordinates and sit at y = -/+11520.

Re-derive with: scripts/calibrate_map.py
"""

from __future__ import annotations

import polars as pl

#: Half-extent of the playable map in world units, from /v1/assets/map.
MAP_RADIUS = 10752

#: Bases sit at these y values; taken from the zip-line spline origins, which
#: are reported in world coordinates. Team 0 defends negative y.
BASE_Y = 11520

#: Lane centres on the x axis, measured over 15 matches.
#: NOTE: `assigned_lane` uses the ids 1/4/6, which are NOT the 1/3/4 suffixes
#: used in the objective marker names. Do not conflate the two schemes.
LANE_CENTRE_X: dict[int, float] = {
    1: -7449.0,  # observed: team0 -7687, team1 -7210
    4: -10.0,  # observed: team0     5, team1   -24
    6: 7398.0,  # observed: team0  7196, team1  7599
}

#: Half-width of a lane corridor. Lanes are ~7400 units apart, so half that
#: distance is the point at which "in lane" stops being meaningful.
LANE_HALF_WIDTH = 2600.0

#: Beyond this distance from the midline a player is in someone's base.
BASE_THRESHOLD_Y = 8000.0


def with_zones(timeline: pl.DataFrame) -> pl.DataFrame:
    """Annotate a 1 Hz timeline with map-relative position features.

    Adds:
      forward_y      signed depth, positive = towards the enemy core
      in_enemy_half  forward_y > 0
      lane           nearest lane id (1/4/6), or null when off-lane
      off_lane_dist  distance from that lane's centre line
      zone           coarse label: own_base / enemy_base / lane / jungle
      dist_enemy_core / dist_own_core
    """
    if timeline.is_empty():
        return timeline

    # Team 0 attacks towards +y, team 1 towards -y. Normalising by team makes
    # every downstream question symmetric.
    direction = pl.when(pl.col("team") == 0).then(1.0).otherwise(-1.0)

    nearest_lane = pl.lit(None, dtype=pl.Int32)
    nearest_dist = pl.lit(float("inf"))
    for lane_id, centre in LANE_CENTRE_X.items():
        d = (pl.col("x") - centre).abs()
        nearest_lane = pl.when(d < nearest_dist).then(pl.lit(lane_id, dtype=pl.Int32)).otherwise(nearest_lane)
        nearest_dist = pl.min_horizontal(d, nearest_dist)

    out = timeline.with_columns(
        forward_y=(pl.col("y") * direction),
        _lane=nearest_lane,
        off_lane_dist=nearest_dist,
    ).with_columns(
        in_enemy_half=pl.col("forward_y") > 0,
        lane=pl.when(pl.col("off_lane_dist") <= LANE_HALF_WIDTH)
        .then(pl.col("_lane"))
        .otherwise(None),
        dist_enemy_core=(
            pl.col("x") ** 2 + (pl.col("forward_y") - BASE_Y) ** 2
        ).sqrt(),
        dist_own_core=(
            pl.col("x") ** 2 + (pl.col("forward_y") + BASE_Y) ** 2
        ).sqrt(),
    ).with_columns(
        zone=pl.when(pl.col("forward_y") <= -BASE_THRESHOLD_Y)
        .then(pl.lit("own_base"))
        .when(pl.col("forward_y") >= BASE_THRESHOLD_Y)
        .then(pl.lit("enemy_base"))
        .when(pl.col("lane").is_not_null())
        .then(pl.lit("lane"))
        .otherwise(pl.lit("jungle"))
    )
    return out.drop("_lane")


def on_assigned_lane(timeline_with_zones: pl.DataFrame) -> pl.Expr:
    """True where the player is in the lane they were assigned to."""
    return pl.col("lane") == pl.col("assigned_lane")

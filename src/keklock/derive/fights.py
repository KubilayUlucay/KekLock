"""Detect teamfights from the 1 Hz timeline, and place the player relative to them.

A "fight" is a spatially coherent cluster of players who are simultaneously in
hero combat, tracked across time. Clustering matters: two skirmishes can run at
opposite ends of the map in the same second, and treating them as one event
would put the fight centroid in the middle of nowhere and make every distance
measurement meaningless.

Approach, per second:
  1. take everyone in CombatType.PLAYER who is alive
  2. single-linkage cluster them by proximity
  3. keep clusters with enough players and both teams represented
then stitch clusters across consecutive seconds into episodes.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import polars as pl

from keklock.derive.enums import CombatType

#: Minimum players in a cluster for it to count as a fight.
MIN_PLAYERS = 3

#: Two fighting players within this distance are in the same fight.
LINK_RADIUS = 2500.0

#: A fight survives this many seconds of nobody being in hero combat.
MERGE_GAP_S = 6

#: ...provided the fight has not also moved further than this.
MERGE_RADIUS = 4500.0


def _single_linkage(points: list[tuple[int, float, float]], radius: float) -> list[list[int]]:
    """Group indices whose points are transitively within `radius`."""
    n = len(points)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    r2 = radius * radius
    for i in range(n):
        _, xi, yi = points[i]
        for j in range(i + 1, n):
            _, xj, yj = points[j]
            if (xi - xj) ** 2 + (yi - yj) ** 2 <= r2:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return list(groups.values())


def detect_fights(timeline: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return (fights, fight_seconds).

    fights        one row per fight episode
    fight_seconds one row per (fight, second), carrying the moving centroid
    """
    fighters = timeline.filter(
        (pl.col("combat_type") == int(CombatType.PLAYER)) & (pl.col("health") > 0)
    ).select("match_id", "t_s", "player_slot", "team", "x", "y")

    if fighters.is_empty():
        return pl.DataFrame(), pl.DataFrame()

    # active[match] -> list of open fights
    seconds: list[dict[str, Any]] = []
    active: dict[int, list[dict[str, Any]]] = defaultdict(list)
    next_id = 0

    for (match_id, t_s), grp in fighters.sort("match_id", "t_s").group_by(
        ["match_id", "t_s"], maintain_order=True
    ):
        rows = grp.rows(named=True)
        if len(rows) < MIN_PLAYERS:
            continue

        pts = [(i, r["x"], r["y"]) for i, r in enumerate(rows)]
        for cluster in _single_linkage(pts, LINK_RADIUS):
            members = [rows[i] for i in cluster]
            if len(members) < MIN_PLAYERS:
                continue
            teams = {m["team"] for m in members}
            if len(teams) < 2:  # a gank in progress still needs both sides
                continue

            cx = sum(m["x"] for m in members) / len(members)
            cy = sum(m["y"] for m in members) / len(members)
            slots = {m["player_slot"] for m in members}

            # attach to an open fight if it is recent, close, and overlapping
            attached = None
            for f in active[match_id]:
                if t_s - f["last_s"] > MERGE_GAP_S:
                    continue
                if (cx - f["cx"]) ** 2 + (cy - f["cy"]) ** 2 > MERGE_RADIUS**2:
                    continue
                if not (slots & f["slots"]):
                    continue
                attached = f
                break

            if attached is None:
                attached = {
                    "fight_id": next_id,
                    "match_id": match_id,
                    "start_s": t_s,
                    "last_s": t_s,
                    "cx": cx,
                    "cy": cy,
                    "slots": set(slots),
                    "team_slots": defaultdict(set),
                }
                next_id += 1
                active[match_id].append(attached)

            attached["last_s"] = t_s
            attached["cx"] = cx
            attached["cy"] = cy
            attached["slots"] |= slots
            for m in members:
                attached["team_slots"][m["team"]].add(m["player_slot"])

            seconds.append(
                {
                    "fight_id": attached["fight_id"],
                    "match_id": match_id,
                    "t_s": t_s,
                    "centre_x": cx,
                    "centre_y": cy,
                    "n_fighting": len(members),
                }
            )

        # retire fights that have gone quiet
        active[match_id] = [f for f in active[match_id] if t_s - f["last_s"] <= MERGE_GAP_S]

    sec_df = pl.DataFrame(seconds)
    if sec_df.is_empty():
        return pl.DataFrame(), sec_df

    fight_df = (
        sec_df.group_by("fight_id", "match_id")
        .agg(
            start_s=pl.col("t_s").min(),
            end_s=pl.col("t_s").max(),
            centre_x=pl.col("centre_x").mean(),
            centre_y=pl.col("centre_y").mean(),
            peak_fighters=pl.col("n_fighting").max(),
            active_s=pl.len(),
        )
        .with_columns(duration_s=pl.col("end_s") - pl.col("start_s") + 1)
        .sort("match_id", "start_s")
    )
    return fight_df, sec_df


def locate_player(
    fights: pl.DataFrame,
    fight_seconds: pl.DataFrame,
    timeline: pl.DataFrame,
    account_id: int,
) -> pl.DataFrame:
    """For every fight, where was this player and what were they doing?"""
    me = timeline.filter(pl.col("account_id") == account_id).select(
        "match_id", "t_s", "x", "y", "health", "combat_type", "zone", "hero_id"
    )

    # one centroid per (fight, second), averaged if a second produced several
    centres = fight_seconds.group_by("fight_id", "match_id", "t_s").agg(
        centre_x=pl.col("centre_x").mean(), centre_y=pl.col("centre_y").mean()
    )

    joined = centres.join(me, on=["match_id", "t_s"], how="inner").with_columns(
        dist=((pl.col("x") - pl.col("centre_x")) ** 2 + (pl.col("y") - pl.col("centre_y")) ** 2).sqrt(),
        dead=pl.col("health") == 0,
        in_fight=pl.col("combat_type") == int(CombatType.PLAYER),
    )

    per_fight = joined.group_by("fight_id").agg(
        secs_observed=pl.len(),
        median_dist=pl.col("dist").median().round(0),
        min_dist=pl.col("dist").min().round(0),
        pct_dead=(pl.col("dead").mean() * 100).round(0),
        pct_in_fight=(pl.col("in_fight").mean() * 100).round(0),
        modal_zone=pl.col("zone").drop_nulls().mode().first(),
        modal_combat=pl.col("combat_type").mode().first(),
        hero_id=pl.col("hero_id").first(),
    )

    return fights.join(per_fight, on="fight_id", how="left")

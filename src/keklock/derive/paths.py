"""Turn raw match metadata into tidy tables.

The centrepiece is `timeline()`: match_paths carries one sample per second for
all 12 players (position, health, combat state, move state). That is the
substrate for every "what was happening at this moment" question.
"""

from __future__ import annotations

from typing import Any

import polars as pl


def _players_index(match_info: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {p["player_slot"]: p for p in match_info.get("players", [])}


def timeline(metadata: dict[str, Any]) -> pl.DataFrame:
    """1 Hz per-player state for the whole match.

    Positions in match_paths are quantised to 0..resolution over the bounding
    box given by x_min/x_max/y_min/y_max, so they are dequantised back to world
    units here.
    """
    mi = metadata["match_info"]
    mp = mi.get("match_paths")
    # Not every match carries path data; older matches predate it and some are
    # simply missing it. Those degrade to the coarser stats/deaths tables.
    if not mp or not mp.get("paths"):
        return pl.DataFrame()

    interval = float(mp.get("interval_s") or 1.0)
    x_res = float(mp["x_resolution"])
    y_res = float(mp["y_resolution"])
    players = _players_index(mi)

    frames: list[pl.DataFrame] = []
    for path in mp["paths"]:
        slot = path["player_slot"]
        player = players.get(slot, {})
        n = len(path["x_pos"])

        x_min, x_max = float(path["x_min"]), float(path["x_max"])
        y_min, y_max = float(path["y_min"]), float(path["y_max"])

        frames.append(
            pl.DataFrame(
                {
                    "t_s": [round(i * interval) for i in range(n)],
                    "x_q": path["x_pos"],
                    "y_q": path["y_pos"],
                    "health": path["health"],
                    "combat_type": path["combat_type"],
                    "move_type": path["move_type"],
                }
            ).with_columns(
                match_id=pl.lit(mi["match_id"], dtype=pl.Int64),
                player_slot=pl.lit(slot, dtype=pl.Int32),
                account_id=pl.lit(player.get("account_id"), dtype=pl.Int64),
                hero_id=pl.lit(player.get("hero_id"), dtype=pl.Int32),
                team=pl.lit(player.get("team"), dtype=pl.Int32),
                assigned_lane=pl.lit(player.get("assigned_lane"), dtype=pl.Int32),
                x=x_min + (pl.col("x_q") / x_res) * (x_max - x_min),
                y=y_min + (pl.col("y_q") / y_res) * (y_max - y_min),
            )
        )

    return pl.concat(frames).select(
        "match_id",
        "t_s",
        "player_slot",
        "account_id",
        "hero_id",
        "team",
        "assigned_lane",
        "x",
        "y",
        "health",
        "combat_type",
        "move_type",
    ).sort("t_s", "player_slot")


def deaths(metadata: dict[str, Any]) -> pl.DataFrame:
    """Every death, with the position of both victim and killer."""
    mi = metadata["match_info"]
    rows: list[dict[str, Any]] = []
    for player in mi.get("players", []):
        for d in player.get("death_details") or []:
            death_pos = d.get("death_pos") or {}
            killer_pos = d.get("killer_pos") or {}
            rows.append(
                {
                    "match_id": mi["match_id"],
                    "victim_slot": player["player_slot"],
                    "victim_account_id": player.get("account_id"),
                    "victim_hero_id": player.get("hero_id"),
                    "killer_slot": d.get("killer_player_slot"),
                    "t_s": d.get("game_time_s"),
                    "time_to_kill_s": d.get("time_to_kill_s"),
                    "death_duration_s": d.get("death_duration_s"),
                    "death_x": death_pos.get("x"),
                    "death_y": death_pos.get("y"),
                    "death_z": death_pos.get("z"),
                    "killer_x": killer_pos.get("x"),
                    "killer_y": killer_pos.get("y"),
                    "killer_z": killer_pos.get("z"),
                }
            )
    if not rows:
        return pl.DataFrame()
    return pl.DataFrame(rows).sort("t_s")


def stats(metadata: dict[str, Any]) -> pl.DataFrame:
    """Coarse (~180 s) per-player stat samples, including gold by source."""
    mi = metadata["match_info"]
    rows: list[dict[str, Any]] = []
    for player in mi.get("players", []):
        for sample in player.get("stats") or []:
            row = {k: v for k, v in sample.items() if not isinstance(v, (list, dict))}
            row["match_id"] = mi["match_id"]
            row["player_slot"] = player["player_slot"]
            row["account_id"] = player.get("account_id")
            row["hero_id"] = player.get("hero_id")
            rows.append(row)
    if not rows:
        return pl.DataFrame()
    return pl.DataFrame(rows, infer_schema_length=None).sort("time_stamp_s", "player_slot")


def objectives(metadata: dict[str, Any]) -> pl.DataFrame:
    mi = metadata["match_info"]
    rows = mi.get("objectives") or []
    if not rows:
        return pl.DataFrame()
    return pl.DataFrame(rows, infer_schema_length=None).with_columns(
        match_id=pl.lit(mi["match_id"], dtype=pl.Int64)
    )

"""Extract shop purchases from match metadata.

The `items` array on a player mixes three different things: ability point
spends, ability upgrades, and actual shop purchases. Only the last of those is
a buying decision, so everything else is filtered out against the snapshot
before any critique happens.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from keklock.meta.snapshot import Snapshot


def purchases(metadata: dict[str, Any], snap: Snapshot) -> pl.DataFrame:
    """One row per shop purchase, with buy and sell timing.

    `upgrade_id` looks like it should distinguish a fresh purchase from an
    upgrade, but it does not: in current matches every shop entry carries
    `upgrade_id == 1`, while older matches use 0. Filtering on it silently
    drops real purchases. Instead we take the first entry per item per player,
    which is the moment that item entered the build.
    """
    mi = metadata["match_info"]
    rows: list[dict[str, Any]] = []

    for player in mi.get("players", []):
        for entry in player.get("items") or []:
            item_id = entry.get("item_id")
            if item_id is None or not snap.is_shop_item(item_id):
                continue

            sold = entry.get("sold_time_s") or 0
            bought = entry.get("game_time_s")
            rows.append(
                {
                    "match_id": mi["match_id"],
                    "player_slot": player["player_slot"],
                    "account_id": player.get("account_id"),
                    "hero_id": player.get("hero_id"),
                    "team": player.get("team"),
                    "item_id": item_id,
                    "item_name": snap.item_name(item_id),
                    "slot_type": snap.item_slot(item_id),
                    "tier": snap.item_tier(item_id),
                    "cost": snap.item_cost(item_id),
                    "bought_s": bought,
                    "sold_s": sold or None,
                    # Sold in the same second it was bought means the item was
                    # consumed by an upgrade, not a real sell decision.
                    "was_sold": bool(sold) and bought is not None and sold > bought,
                    "held_s": (sold - bought) if (sold and bought is not None and sold > bought) else None,
                    "imbued_ability_id": entry.get("imbued_ability_id") or None,
                }
            )

    if not rows:
        return pl.DataFrame()

    return (
        pl.DataFrame(rows)
        .sort("player_slot", "bought_s")
        .unique(subset=["match_id", "player_slot", "item_id"], keep="first", maintain_order=True)
    )


def build_order(purchases_df: pl.DataFrame, account_id: int) -> pl.DataFrame:
    """The player's own purchases in the order they were made."""
    return (
        purchases_df.filter(pl.col("account_id") == account_id)
        .sort("match_id", "bought_s")
        .with_columns(n=pl.col("bought_s").rank("ordinal").over("match_id").cast(pl.Int32))
    )

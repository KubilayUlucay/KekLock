"""Patch-versioned snapshots of what exists in the game right now.

This layer exists because a language model's training data goes stale and
Deadlock patches roughly every two weeks. Items get renamed, reworked and
removed; heroes get added. Coaching that cites an item which no longer exists
is worse than no coaching, because it is wrong with confidence.

So: before any analysis that touches items, heroes or abilities, we pull the
definitions for a specific `client_version`, store them under `snapshots/`, and
require every downstream claim to resolve against that snapshot. If a name is
not in the snapshot, it does not exist and must not be mentioned.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from keklock.config import ROOT
from keklock.sources.deadlock_api import DeadlockAPI

SNAPSHOT_DIR = ROOT / "snapshots"


@dataclass(frozen=True)
class Snapshot:
    client_version: int
    captured_at: str
    heroes: dict[int, dict[str, Any]]
    items: dict[int, dict[str, Any]]
    item_price_per_tier: list[int]

    # -- lookups ----------------------------------------------------------

    def hero_name(self, hero_id: int) -> str:
        h = self.heroes.get(hero_id)
        return h["name"] if h else f"hero:{hero_id}"

    def item_name(self, item_id: int) -> str:
        i = self.items.get(item_id)
        return i["name"] if i else f"item:{item_id}"

    def is_shop_item(self, item_id: int) -> bool:
        """Shop upgrades only. The match `items` array also contains ability
        upgrades, which are not purchases and must not be critiqued as such."""
        i = self.items.get(item_id)
        return bool(i and i.get("type") == "upgrade")

    def item_tier(self, item_id: int) -> int | None:
        i = self.items.get(item_id)
        return i.get("item_tier") if i else None

    def item_cost(self, item_id: int) -> int | None:
        tier = self.item_tier(item_id)
        if tier is None or not self.item_price_per_tier:
            return None
        idx = tier - 1 if tier > 0 else 0
        if 0 <= idx < len(self.item_price_per_tier):
            return self.item_price_per_tier[idx]
        return None

    def item_slot(self, item_id: int) -> str | None:
        i = self.items.get(item_id)
        return i.get("item_slot_type") if i else None


def capture(api: DeadlockAPI, client_version: int | None = None) -> Path:
    """Fetch and store a snapshot. Returns the directory written."""
    info = api.steam_info(client_version)
    version = int(info["client_version"])

    heroes = api.heroes(version)
    items = api.items(version)
    generic = api.generic_data(version)

    out = SNAPSHOT_DIR / str(version)
    out.mkdir(parents=True, exist_ok=True)
    (out / "steam_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    (out / "heroes.json").write_text(json.dumps(heroes), encoding="utf-8")
    (out / "items.json").write_text(json.dumps(items), encoding="utf-8")
    (out / "generic_data.json").write_text(json.dumps(generic), encoding="utf-8")
    return out


def latest_version() -> int | None:
    if not SNAPSHOT_DIR.exists():
        return None
    versions = [int(p.name) for p in SNAPSHOT_DIR.iterdir() if p.is_dir() and p.name.isdigit()]
    return max(versions) if versions else None


def load(client_version: int | None = None) -> Snapshot:
    version = client_version or latest_version()
    if version is None:
        raise FileNotFoundError(
            "No snapshot captured yet. Run `keklock snapshot` before any "
            "item or hero analysis."
        )
    d = SNAPSHOT_DIR / str(version)
    info = json.loads((d / "steam_info.json").read_text(encoding="utf-8"))
    heroes = json.loads((d / "heroes.json").read_text(encoding="utf-8"))
    items = json.loads((d / "items.json").read_text(encoding="utf-8"))
    generic = json.loads((d / "generic_data.json").read_text(encoding="utf-8"))

    return Snapshot(
        client_version=version,
        captured_at=info.get("version_datetime", ""),
        heroes={h["id"]: h for h in heroes},
        items={i["id"]: i for i in items},
        item_price_per_tier=generic.get("item_price_per_tier") or [],
    )

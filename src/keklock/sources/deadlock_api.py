"""Client for api.deadlock-api.com with an on-disk cache.

Match data is immutable, so anything keyed by match id is fetched exactly once
and then served from disk forever. This keeps us far inside the rate limits and
makes re-analysis free.
"""

from __future__ import annotations

import gzip
import json
import time
from typing import Any

import httpx

from keklock.config import settings

BASE = "https://api.deadlock-api.com"

#: Minimum seconds between requests. deadlock-api is a free community service
#: and a match that has to fall through to Steam is limited to 3 requests/hour
#: per IP. An unthrottled backfill earned us a run of 403s, so we pace
#: ourselves rather than rely on their patience.
MIN_REQUEST_INTERVAL_S = 1.0


class DeadlockAPI:
    def __init__(self, timeout: float = 60.0, min_interval_s: float = MIN_REQUEST_INTERVAL_S) -> None:
        headers = {"User-Agent": "keklock/0.1 (personal match analysis)"}
        if settings.deadlock_api_key:
            headers["X-API-KEY"] = settings.deadlock_api_key
        self._client = httpx.Client(base_url=BASE, headers=headers, timeout=timeout)
        self._min_interval = min_interval_s
        self._last_request = 0.0

    def __enter__(self) -> DeadlockAPI:
        return self

    def __exit__(self, *exc: object) -> None:
        self._client.close()

    def _get(self, path: str, **params: Any) -> Any:
        wait = self._min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        params = {k: v for k, v in params.items() if v is not None}
        resp = self._client.get(path, params=params)
        self._last_request = time.monotonic()
        resp.raise_for_status()
        return resp.json()

    # -- cached, immutable ------------------------------------------------

    def match_metadata(self, match_id: int, *, refresh: bool = False) -> dict[str, Any]:
        """Full parsed match metadata, including the 1 Hz match_paths block."""
        settings.ensure_dirs()
        cache = settings.raw_dir / f"metadata_{match_id}.json.gz"
        if cache.exists() and not refresh:
            with gzip.open(cache, "rt", encoding="utf-8") as fh:
                return json.load(fh)

        data = self._get(f"/v1/matches/{match_id}/metadata")
        with gzip.open(cache, "wt", encoding="utf-8") as fh:
            json.dump(data, fh)
        return data

    def salts(self, match_id: int, *, disable_steam: bool = True) -> dict[str, Any]:
        return self._get(f"/v1/matches/{match_id}/salts", disable_steam=disable_steam)

    # -- live / mutable ---------------------------------------------------

    def match_history(self, account_id: int | None = None) -> list[dict[str, Any]]:
        account_id = account_id or settings.account_id
        return self._get(f"/v1/players/{account_id}/match-history")

    def player_rank(self, account_id: int | None = None) -> dict[str, Any]:
        account_id = account_id or settings.account_id
        return self._get(f"/v1/players/{account_id}/rank")

    # -- assets (patch-versioned reference data) ---------------------------

    def client_versions(self) -> list[int]:
        return self._get("/v1/assets/client-versions")

    def steam_info(self, client_version: int | None = None) -> dict[str, Any]:
        return self._get("/v1/assets/steam-info", client_version=client_version)

    def heroes(self, client_version: int | None = None) -> list[dict[str, Any]]:
        return self._get("/v1/assets/heroes", client_version=client_version, only_active=True)

    def items(self, client_version: int | None = None) -> list[dict[str, Any]]:
        return self._get("/v1/assets/items", client_version=client_version)

    def generic_data(self, client_version: int | None = None) -> dict[str, Any]:
        return self._get("/v1/assets/generic-data", client_version=client_version)

    def map_data(self, client_version: int | None = None) -> dict[str, Any]:
        return self._get("/v1/assets/map", client_version=client_version)

    def patches(self) -> list[dict[str, Any]]:
        """Unified forum changelog + Steam news feed."""
        return self._get("/v2/patches")

    # -- analytics (population baselines) ----------------------------------

    def item_stats(
        self,
        *,
        hero_ids: str | None = None,
        min_average_badge: int | None = None,
        max_average_badge: int | None = None,
        min_matches: int = 50,
        bucket: str | None = None,
        min_unix_timestamp: int | None = None,
    ) -> list[dict[str, Any]]:
        """Win/pick rate and average buy time per item, filterable by rank."""
        return self._get(
            "/v1/analytics/item-stats",
            hero_ids=hero_ids,
            min_average_badge=min_average_badge,
            max_average_badge=max_average_badge,
            min_matches=min_matches,
            bucket=bucket,
            min_unix_timestamp=min_unix_timestamp,
        )

    def item_flow_stats(
        self,
        *,
        hero_ids: str | None = None,
        min_average_badge: int | None = None,
        max_average_badge: int | None = None,
        min_matches: int = 20,
        min_unix_timestamp: int | None = None,
    ) -> dict[str, Any]:
        """Build-flow graph: per-phase item win rates and transitions.

        Carries `adjusted_win_rate`, which re-weights each item's win rate
        across net-worth-at-buy buckets. Raw win rate is badly confounded by
        wealth, since players who are already ahead buy more and buy sooner.
        """
        return self._get(
            "/v1/analytics/item-flow-stats",
            hero_ids=hero_ids,
            min_average_badge=min_average_badge,
            max_average_badge=max_average_badge,
            min_matches=min_matches,
            min_unix_timestamp=min_unix_timestamp,
        )

    def player_stats_metrics(
        self,
        *,
        hero_ids: str | None = None,
        min_average_badge: int | None = None,
        max_average_badge: int | None = None,
    ) -> dict[str, Any]:
        """Percentile distributions (p1..p99) for ~35 per-player metrics."""
        return self._get(
            "/v1/analytics/player-stats/metrics",
            hero_ids=hero_ids,
            min_average_badge=min_average_badge,
            max_average_badge=max_average_badge,
        )

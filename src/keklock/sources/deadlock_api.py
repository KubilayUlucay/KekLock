"""Client for api.deadlock-api.com with an on-disk cache.

Match data is immutable, so anything keyed by match id is fetched exactly once
and then served from disk forever. This keeps us far inside the rate limits and
makes re-analysis free.
"""

from __future__ import annotations

import gzip
import json
from typing import Any

import httpx

from keklock.config import settings

BASE = "https://api.deadlock-api.com"


class DeadlockAPI:
    def __init__(self, timeout: float = 60.0) -> None:
        headers = {"User-Agent": "keklock/0.1 (personal match analysis)"}
        if settings.deadlock_api_key:
            headers["X-API-KEY"] = settings.deadlock_api_key
        self._client = httpx.Client(base_url=BASE, headers=headers, timeout=timeout)

    def __enter__(self) -> DeadlockAPI:
        return self

    def __exit__(self, *exc: object) -> None:
        self._client.close()

    def _get(self, path: str, **params: Any) -> Any:
        params = {k: v for k, v in params.items() if v is not None}
        resp = self._client.get(path, params=params)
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

    def heroes(self, client_version: int | None = None) -> list[dict[str, Any]]:
        return self._get("/v1/assets/heroes", client_version=client_version, only_active=True)

    def items(self, client_version: int | None = None) -> list[dict[str, Any]]:
        return self._get("/v1/assets/items", client_version=client_version)

    def map_data(self, client_version: int | None = None) -> dict[str, Any]:
        return self._get("/v1/assets/map", client_version=client_version)

# KekLock — project context

Deadlock post-game analysis and coaching tool. Personal, single-account, open source.

## Who this is for

- Steam3 account id `176980248`, persona **qubiq**, EU region.
- **Goal: play the game better overall. NOT to climb rank quickly.**
  Coach on decision quality and process, never on rank velocity.
  Do not recommend one-tricking a hero because its winrate is high.
- Wide hero pool is intentional. Treat each hero as teaching a different skill
  and look for whether skills transfer between them.

## Coaching rules

1. **Never rely on model training data for current Deadlock facts.** The game
   patches roughly every two weeks; items get reworked and renamed and heroes
   get added. Any claim about an item, hero, or ability must be grounded in the
   patch-versioned snapshot under `snapshots/`, fetched from
   `api.deadlock-api.com/v1/assets/*` and `/v2/patches`.
2. **Judge the decision, not the outcome.** A correct rotation that failed
   because of something the player could not see is still a correct rotation.
   Report decision quality and result separately.
3. **Deterministic maths in code, judgement in prose.** Never ask the model to
   compute averages or deltas. Precompute a compact brief; the model reasons
   over it.
4. **Explain the underlying principle**, so advice generalises past the specific
   game being reviewed.
5. Compare in this order of usefulness: direct lane opponent in the same match →
   the player's own baseline on that hero → bracket percentile for that hero →
   the player's own best games on that hero.

## Data sources

| Source | Auth | Used for |
|---|---|---|
| `api.deadlock-api.com` | none needed | Everything: match history, metadata, assets, patches, population baselines |
| `statlocker.gg/api` | key, hand-approved | PP score, MVP score, per-team lobby strength only |

### The important discovery

`GET /v1/matches/{match_id}/metadata` returns `match_info.match_paths`, which is
**one sample per second for all 12 players** for the entire match:

- `x_pos`, `y_pos` — quantised 0..`x_resolution` (16383) over the bounding box
  `x_min/x_max/y_min/y_max`. Dequantise before use.
- `health`, `combat_type` (0-3), `move_type` (0-8)
- `interval_s` is 1.0

This is what makes second-by-second analysis possible. **We do not need replay
demo files for it.** Replay salts are mostly absent for this account's history
anyway (`replay_salt` is null), so `/v1/matches/demo/query` is not available for
existing matches.

Also in metadata:
- `players[].stats` — ~180 s samples, ~50 fields including gold broken down by
  source (`gold_lane_creep`, `gold_neutral_creep`, `gold_player`, `gold_boss`,
  `gold_treasure`, `gold_denied`, `gold_death_loss`), shot accuracy, kill types.
- `players[].death_details` — `game_time_s`, `death_pos`, `killer_pos`,
  `killer_player_slot`, `time_to_kill_s`, `death_duration_s`.
- `objectives`, `mid_boss`, `damage_matrix`, `banned_hero_ids`, `assigned_lane`.

## Architecture

```
raw API json (gzipped, cached forever)  ->  polars  ->  parquet  ->  duckdb
                                                             |
                                    episode segmentation + value model
                                                             |
                                          compact brief  ->  agent  ->  report
```

Match data is immutable: fetch each match id exactly once, cache to
`data/raw/`, never refetch. All analysis re-runs offline against parquet.

## Layout

- `src/keklock/sources/` — API clients
- `src/keklock/ingest/` — fetch and write parquet
- `src/keklock/derive/` — timelines, zones, episodes, value model
- `data/` — gitignored cache
- `snapshots/` — committed, patch-tagged reference data
- `reports/` — committed markdown, one per analysed match

## Conventions

- Python 3.14, venv at `.venv`, install with `pip install -e .`
- polars for dataframes, duckdb for querying parquet, httpx for HTTP
- Secrets in `.env` only, never committed
- Run via `keklock <command>` or `python -m keklock.cli`

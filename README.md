# KekLock

Post-game analysis and coaching for [Deadlock](https://store.steampowered.com/app/1422450/Deadlock/).

> I am bad at deadlock and my games should be analyzed by ai since I do not have
> any communication with other good players.

Reconstructs a second-by-second picture of a match — where every player was,
what they were doing, and what it cost — then reviews the decisions rather than
the scoreboard.

## Why

Aggregate stats say *what* happened. They can't say whether a rotation at 18:40
was worth the two waves it cost, or whether a death was a positioning error or
an unwinnable trade. That needs the timeline.

`api.deadlock-api.com` exposes `match_paths` in match metadata: one sample per
second, for all twelve players, for the whole match — position, health, combat
state and movement state. That is the substrate this tool is built on.

The goal is to play better, not to climb faster. Advice is judged on decision
quality at the moment of the decision, with the result reported separately.

## Status

Early. Ingest and timeline reconstruction work; episode segmentation and the
value model are next.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Copy-Item .env.example .env   # then set KEKLOCK_ACCOUNT_ID
```

## Use

```powershell
keklock history                 # recent matches
keklock ingest-match 98047070   # fetch one match, write parquet
keklock ingest-recent --limit 10
```

Raw API responses are cached to `data/raw/` and never refetched — match data is
immutable. Derived tables land in `data/parquet/`.

## Data

- [deadlock-api.com](https://deadlock-api.com/) — match data, assets, patches,
  population baselines. Free and open source.
- [statlocker.gg](https://statlocker.gg/) — PP score and MVP scoring.
  Powered by Statlocker.

Neither is endorsed by Valve.

## Licence

MIT

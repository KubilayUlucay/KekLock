"""Probe the public DuckLake snapshot.

deadlock-api gates its analytics and SQL endpoints behind an API key (403 for
everyone else), but publishes the whole database as daily Parquet under an open
S3 bucket. DuckDB can query that in place with predicate pushdown, so we can
compute our own baselines instead of borrowing theirs - which is better anyway,
since we control the cohort definition.

Careful: match_player alone is ~279 GB across 99 shards. Every query here is
filtered and limited.
"""

from __future__ import annotations

import duckdb

DUCKLAKE_URL = "ducklake:https://s3-cache.deadlock-api.com/fast/db_snapshot.ducklake"

con = duckdb.connect()
con.execute("""
    INSTALL ducklake; LOAD ducklake;
    INSTALL httpfs; LOAD httpfs;
    CREATE OR REPLACE SECRET deadlock_s3 (
        TYPE S3, KEY_ID '', SECRET '',
        ENDPOINT 's3-cache.deadlock-api.com', URL_STYLE 'path', USE_SSL true
    );
""")
con.execute(f"ATTACH '{DUCKLAKE_URL}' AS db (READ_ONLY)")
con.execute("USE db.main")

print("TABLES")
tables = con.sql("SHOW TABLES").fetchall()
for (t,) in tables:
    print(" ", t)

for name in ("match_info", "match_player"):
    if (name,) in tables:
        print(f"\nSCHEMA {name}")
        for row in con.sql(f"DESCRIBE {name}").fetchall():
            print(f"   {row[0]:<34} {row[1]}")

"""Phase 3 — load scraped zameen plots into Postgres (ETL-DB).

Reads data/dha_plots.json, creates the `dha_plots` table if needed, and upserts
rows keyed on `external_id` (re-runs update in place instead of duplicating).

Connection defaults to the verified local ETL-DB; override with standard libpq
env vars (PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD).

Usage:
    python load_to_db.py
    python load_to_db.py --json data/dha_plots.json
"""
import argparse
import json
import os
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

def _load_dotenv(path=".env"):
    """Minimal .env loader (no dependency): KEY=VALUE lines, surrounding quotes stripped."""
    p = Path(__file__).parent / path
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]  # keep inner whitespace (e.g. a space-only password)
        os.environ.setdefault(key.strip(), val)


_load_dotenv()

# Connection — configured via .env / env vars (PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD).
# No secret is hard-coded; copy .env.example to .env and set PGPASSWORD locally.
DB = dict(
    host=os.getenv("PGHOST", "localhost"),
    port=int(os.getenv("PGPORT", "5422")),
    dbname=os.getenv("PGDATABASE", "ETL-DB"),
    user=os.getenv("PGUSER", "postgres"),
    password=os.getenv("PGPASSWORD", ""),
)

# Column order must match the scraper's output schema.
COLUMNS = [
    "external_id", "title", "price_pkr", "area_marla", "area_kanal", "purpose",
    "category", "city", "society", "phase", "block", "location_full",
    "latitude", "longitude", "agency_name", "product_tier", "is_verified",
    "photo_count", "cover_photo_url", "short_description",
    "created_at", "updated_at", "detail_url", "scraped_at",
]

DDL = """
CREATE TABLE IF NOT EXISTS dha_plots (
    external_id       TEXT PRIMARY KEY,
    title             TEXT,
    price_pkr         BIGINT,
    area_marla        DOUBLE PRECISION,
    area_kanal        DOUBLE PRECISION,
    purpose           TEXT,
    category          TEXT,
    city              TEXT,
    society           TEXT,
    phase             TEXT,
    block             TEXT,
    location_full     TEXT,
    latitude          DOUBLE PRECISION,
    longitude         DOUBLE PRECISION,
    agency_name       TEXT,
    product_tier      TEXT,
    is_verified       BOOLEAN,
    photo_count       INTEGER,
    cover_photo_url   TEXT,
    short_description TEXT,
    created_at        TIMESTAMPTZ,
    updated_at        TIMESTAMPTZ,
    detail_url        TEXT,
    scraped_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_dha_plots_price ON dha_plots (price_pkr);
CREATE INDEX IF NOT EXISTS idx_dha_plots_area  ON dha_plots (area_marla);
CREATE INDEX IF NOT EXISTS idx_dha_plots_loc   ON dha_plots (society, phase);
"""


def connect():
    return psycopg2.connect(connect_timeout=10, **DB)


def load(json_path: str) -> None:
    rows = json.load(open(json_path, encoding="utf-8"))
    if not rows:
        print(f"No rows in {json_path}; nothing to load.")
        return

    values = [[r.get(c) for c in COLUMNS] for r in rows]
    cols_sql = ", ".join(COLUMNS)
    update_sql = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c != "external_id")
    upsert = (
        f"INSERT INTO dha_plots ({cols_sql}) VALUES %s "
        f"ON CONFLICT (external_id) DO UPDATE SET {update_sql}"
    )

    print(f"Connecting to {DB['user']}@{DB['host']}:{DB['port']}/{DB['dbname']} ...")
    conn = connect()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(DDL)
            cur.execute("SELECT count(*) FROM dha_plots")
            before = cur.fetchone()[0]
            execute_values(cur, upsert, values, page_size=500)
            cur.execute("SELECT count(*) FROM dha_plots")
            after = cur.fetchone()[0]
        _report(conn, json_path, len(rows), before, after)
    finally:
        conn.close()


def _report(conn, json_path, sent, before, after):
    with conn.cursor() as cur:
        cur.execute("SELECT min(price_pkr), max(price_pkr), round(avg(area_marla)::numeric,1) "
                    "FROM dha_plots")
        pmin, pmax, avg_marla = cur.fetchone()
        cur.execute("SELECT phase, count(*) FROM dha_plots GROUP BY phase ORDER BY 2 DESC LIMIT 5")
        by_phase = cur.fetchall()

    print(f"\nUpserted {sent} rows from {json_path}")
    print(f"Table dha_plots: {before} rows before -> {after} rows after "
          f"(+{after - before} new, {sent - (after - before)} updated)")
    print(f"price_pkr range: {pmin:,} .. {pmax:,}   avg area: {avg_marla} Marla")
    print("top phases:")
    for phase, n in by_phase:
        print(f"   {n:4}  {phase}")


def main():
    ap = argparse.ArgumentParser(description="Load scraped plots into ETL-DB")
    ap.add_argument("--json", default="data/dha_plots.json", help="input JSON file")
    args = ap.parse_args()
    if not Path(args.json).exists():
        raise SystemExit(f"{args.json} not found — run scrape_zameen.py first.")
    load(args.json)


if __name__ == "__main__":
    main()

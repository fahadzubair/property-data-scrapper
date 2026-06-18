"""Phase 1 scraper for zameen.com — DHA Defence Lahore plots (configurable).

Scrapes the HTML listing pages (parsing the embedded `window.state` JSON the page
serves to a browser), cleans each listing to an agreed schema, prints a sample, and
writes data/dha_plots.csv + data/dha_plots.json.

Usage:
    python scrape_zameen.py --max-pages 2
    python scrape_zameen.py --location-slug Lahore_DHA_Defence-9 --category Plots --max-pages 0
"""
import argparse
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

BASE = "https://www.zameen.com"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}

# Area conversions (Lahore/modern: 1 Marla = 225 sq ft = 20.9032 m²; 1 Kanal = 20 Marla).
SQM_PER_MARLA = 20.9032
SQM_PER_KANAL = 418.064

# Final column order for the cleaned output.
COLUMNS = [
    "external_id", "title", "price_pkr", "area_marla", "area_kanal", "purpose",
    "category", "city", "society", "phase", "block", "location_full",
    "latitude", "longitude", "agency_name", "product_tier", "is_verified",
    "photo_count", "cover_photo_url", "short_description",
    "created_at", "updated_at", "detail_url", "scraped_at",
]


# --------------------------------------------------------------------------- #
# Fetch
# --------------------------------------------------------------------------- #
def page_url(location_slug: str, category: str, page: int) -> str:
    return f"{BASE}/{category}/{location_slug}-{page}.html"


def fetch_page(client: httpx.Client, url: str, retries: int = 3) -> str | None:
    """GET a listing page with retry/backoff. Returns HTML or None on failure."""
    for attempt in range(1, retries + 1):
        try:
            r = client.get(url, headers=HEADERS, timeout=30.0, follow_redirects=True)
            if r.status_code == 200:
                return r.text
            if r.status_code in (429, 500, 502, 503, 504):
                wait = 2 ** attempt + random.uniform(0, 1)
                print(f"  [{r.status_code}] {url} — backing off {wait:.1f}s "
                      f"(attempt {attempt}/{retries})", file=sys.stderr)
                time.sleep(wait)
                continue
            print(f"  [{r.status_code}] {url} — giving up", file=sys.stderr)
            return None
        except httpx.HTTPError as exc:
            wait = 2 ** attempt + random.uniform(0, 1)
            print(f"  error {exc!r} — retry in {wait:.1f}s", file=sys.stderr)
            time.sleep(wait)
    return None


# --------------------------------------------------------------------------- #
# Parse
# --------------------------------------------------------------------------- #
def extract_state(html: str) -> dict | None:
    """Pull the `window.state = {...}` JSON blob out of the page HTML."""
    m = re.search(r"window\.state\s*=\s*", html)
    if not m:
        return None
    try:
        start = html.index("{", m.end() - 1)
        obj, _ = json.JSONDecoder().raw_decode(html[start:])
        return obj
    except (ValueError, json.JSONDecodeError):
        return None


def extract_hits(state: dict) -> tuple[list[dict], int]:
    """Return (listing hits, nbPages) from the parsed window.state."""
    content = (state or {}).get("algolia", {}).get("content", {}) or {}
    hits = content.get("hits") or []
    nb_pages = content.get("nbPages") or 1
    return hits, nb_pages


def detail_url_map(html: str) -> dict[str, str]:
    """Map external_id -> full /Property/...html URL from the rendered anchors."""
    urls: dict[str, str] = {}
    for href in re.findall(r'href="(/Property/[^"]+?\.html)"', html):
        m = re.search(r"-(\d+)-\d+-\d+\.html$", href) or re.search(r"-(\d+)-", href)
        if m:
            urls.setdefault(m.group(1), BASE + href)
    return urls


# --------------------------------------------------------------------------- #
# Clean
# --------------------------------------------------------------------------- #
def _loc_by_level(location: list, level: int) -> str | None:
    for item in location or []:
        if isinstance(item, dict) and item.get("level") == level:
            return item.get("name")
    return None


def _unix_to_dt(ts) -> str | None:
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
    except (ValueError, OSError, TypeError):
        return None


def clean(hit: dict, urls: dict[str, str], scraped_at: str) -> dict:
    ext_id = str(hit.get("externalID", "")) or None
    area_m2 = hit.get("area")
    location = hit.get("location") or []
    category = hit.get("category") or []
    geo = hit.get("geography") or {}
    cover = hit.get("coverPhoto") or {}
    agency = hit.get("agency") or {}

    return {
        "external_id": ext_id,
        "title": (hit.get("title") or "").strip() or None,
        "price_pkr": hit.get("price"),
        "area_marla": round(area_m2 / SQM_PER_MARLA, 2) if isinstance(area_m2, (int, float)) else None,
        "area_kanal": round(area_m2 / SQM_PER_KANAL, 3) if isinstance(area_m2, (int, float)) else None,
        "purpose": hit.get("purpose"),
        "category": category[-1].get("name") if category else None,
        "city": _loc_by_level(location, 2),
        "society": _loc_by_level(location, 3),
        "phase": _loc_by_level(location, 4),
        "block": _loc_by_level(location, 5),
        "location_full": " > ".join(
            d.get("name", "") for d in location if isinstance(d, dict) and d.get("name")
        ) or None,
        "latitude": geo.get("lat"),
        "longitude": geo.get("lng"),
        "agency_name": agency.get("name"),
        "product_tier": hit.get("product"),
        "is_verified": hit.get("isVerified"),
        "photo_count": hit.get("photoCount"),
        "cover_photo_url": cover.get("url") or cover.get("nimaURL"),
        "short_description": (hit.get("shortDescription") or "").strip() or None,
        "created_at": _unix_to_dt(hit.get("createdAt")),
        "updated_at": _unix_to_dt(hit.get("updatedAt")),
        "detail_url": urls.get(ext_id),
        "scraped_at": scraped_at,
    }


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run(location_slug: str, category: str, max_pages: int, delay: float, out_dir: str,
        progress=None):
    scraped_at = datetime.now(timezone.utc).isoformat()
    rows: list[dict] = []
    seen: set[str] = set()

    with httpx.Client() as client:
        page = 1
        total_pages = None
        while True:
            url = page_url(location_slug, category, page)
            html = fetch_page(client, url)
            if html is None:
                print(f"page {page}: fetch failed, stopping.", file=sys.stderr)
                break

            state = extract_state(html)
            if state is None:
                print(f"page {page}: no window.state found, stopping.", file=sys.stderr)
                break

            hits, nb_pages = extract_hits(state)
            if total_pages is None:
                total_pages = nb_pages
            urls = detail_url_map(html)

            new = 0
            for hit in hits:
                row = clean(hit, urls, scraped_at)
                if row["external_id"] and row["external_id"] not in seen:
                    seen.add(row["external_id"])
                    rows.append(row)
                    new += 1
            print(f"page {page}/{total_pages}: {len(hits)} hits, +{new} new "
                  f"(total {len(rows)})")
            if progress:
                progress(page, total_pages, len(rows))

            page += 1
            last = nb_pages if max_pages == 0 else min(max_pages, nb_pages)
            if page > last:
                break
            time.sleep(delay + random.uniform(0, 1.0))  # polite jitter

    df = pd.DataFrame(rows, columns=COLUMNS)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path, json_path = out / "dha_plots.csv", out / "dha_plots.json"
    df.to_csv(csv_path, index=False)
    df.to_json(json_path, orient="records", indent=2, force_ascii=False)

    _report(df, csv_path, json_path)
    return df


def _report(df: pd.DataFrame, csv_path: Path, json_path: Path):
    print("\n" + "=" * 70)
    print(f"SCRAPED {len(df)} plots")
    print("=" * 70)
    print("\nFields:", ", ".join(df.columns))
    if not df.empty:
        print("\n=== Sample (first 8) ===")
        cols = ["external_id", "price_pkr", "area_marla", "area_kanal",
                "society", "phase", "agency_name"]
        with pd.option_context("display.max_columns", None, "display.width", 200):
            print(df[cols].head(8).to_string(index=False))
        print("\n=== price_pkr / area_marla summary ===")
        print(df[["price_pkr", "area_marla", "area_kanal"]].describe().to_string())
    print(f"\nWrote: {csv_path}\n       {json_path}")


def main():
    ap = argparse.ArgumentParser(description="Scrape zameen.com plot listings")
    ap.add_argument("--location-slug", default="Lahore_DHA_Defence-9",
                    help="zameen location slug+id (default DHA Defence Lahore)")
    ap.add_argument("--category", default="Plots",
                    help="Plots | Houses_Property | Commercial | ...")
    ap.add_argument("--max-pages", type=int, default=5,
                    help="pages to fetch; 0 = all (default 5)")
    ap.add_argument("--delay", type=float, default=3.0,
                    help="base seconds between page requests (default 3.0)")
    ap.add_argument("--out-dir", default="data")
    args = ap.parse_args()
    run(args.location_slug, args.category, args.max_pages, args.delay, args.out_dir)


if __name__ == "__main__":
    main()

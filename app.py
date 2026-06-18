"""Web UI backend.

- Serves the HTML page.
- POST /api/run   -> runs the scraper (with chosen params) in a background thread,
                     then loads results into ETL-DB.
- GET  /api/status-> progress of the current/last run (for polling).
- GET  /api/plots -> simplified plot rows from the DB (search / sort / limit).

Run: uvicorn app:app --reload   ->  http://localhost:8000
"""
import threading
import traceback
from pathlib import Path

import psycopg2
import psycopg2.extras
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import load_to_db
import scrape_zameen

BASE = Path(__file__).parent
app = FastAPI(title="Zameen DHA Plots")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))

# ---- single in-memory job (local, single-user) ----------------------------- #
JOB = {"state": "idle", "message": "", "page": 0, "total_pages": 0,
       "scraped": 0, "db_total": 0, "error": None}
LOCK = threading.Lock()


class RunParams(BaseModel):
    max_pages: int = 5
    delay: float = 3.0
    location_slug: str = "Lahore_DHA_Defence-9"
    category: str = "Plots"
    out_dir: str = "data"


def _set(**kw):
    with LOCK:
        JOB.update(kw)


def _do_run(p: RunParams):
    try:
        _set(state="scraping", message="Starting…", page=0, total_pages=0,
             scraped=0, error=None)

        def progress(page, total, count):
            _set(page=page, total_pages=total or 0, scraped=count,
                 message=f"Scraping page {page}/{total or '?'} — {count} plots so far")

        df = scrape_zameen.run(p.location_slug, p.category, p.max_pages, p.delay,
                               p.out_dir, progress=progress)
        _set(state="loading", scraped=len(df), message="Loading into database…")
        load_to_db.load(f"{p.out_dir}/dha_plots.json")
        total = _db_count()
        _set(state="done", db_total=total,
             message=f"Done — {len(df)} plots scraped, {total} total in DB")
    except Exception as exc:  # surface to the UI
        traceback.print_exc()
        _set(state="error", error=str(exc), message=f"Error: {exc}")


# ---- DB helpers ------------------------------------------------------------- #
def _query(sql, params=None, dict_rows=False):
    conn = psycopg2.connect(connect_timeout=10, **load_to_db.DB)
    try:
        factory = psycopg2.extras.RealDictCursor if dict_rows else None
        with conn.cursor(cursor_factory=factory) as cur:
            cur.execute(sql, params or {})
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()


def _db_count():
    try:
        return _query("SELECT count(*) FROM dha_plots")[0][0]
    except Exception:
        return 0


# ---- routes ----------------------------------------------------------------- #
@app.get("/")
def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/run")
def api_run(p: RunParams):
    with LOCK:
        if JOB["state"] in ("scraping", "loading"):
            return JSONResponse({"started": False,
                                 "message": "A run is already in progress."}, 409)
    threading.Thread(target=_do_run, args=(p,), daemon=True).start()
    return {"started": True}


@app.get("/api/status")
def api_status():
    with LOCK:
        return dict(JOB)


@app.get("/api/plots")
def api_plots(q: str = "", sort: str = "price_desc", limit: int = 60):
    sort_map = {
        "price_desc": "price_pkr DESC NULLS LAST",
        "price_asc": "price_pkr ASC NULLS LAST",
        "area_desc": "area_marla DESC NULLS LAST",
        "newest": "created_at DESC NULLS LAST",
    }
    order = sort_map.get(sort, sort_map["price_desc"])
    limit = max(1, min(int(limit), 500))

    where, params = "", {}
    if q:
        where = ("WHERE phase ILIKE %(q)s OR society ILIKE %(q)s OR block ILIKE %(q)s "
                 "OR agency_name ILIKE %(q)s OR title ILIKE %(q)s")
        params["q"] = f"%{q}%"

    cols = ("external_id, title, price_pkr, area_marla, area_kanal, phase, society, "
            "block, agency_name, location_full, cover_photo_url, detail_url, product_tier")
    try:
        rows = _query(f"SELECT {cols} FROM dha_plots {where} "
                      f"ORDER BY {order} LIMIT {limit}", params, dict_rows=True)
        total = _query(f"SELECT count(*) AS n FROM dha_plots {where}",
                       params, dict_rows=True)[0]["n"]
        return {"rows": rows, "total": total}
    except Exception as exc:
        return JSONResponse({"rows": [], "total": 0, "error": str(exc)}, 500)

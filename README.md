# Property Data Scraper — Zameen.com

Scrape real-estate listings from [zameen.com](https://www.zameen.com) (default: **DHA Defence, Lahore — Plots**), clean them to a tidy schema, store them in PostgreSQL, and browse/scrape them from a small web UI.

```
zameen.com ──scrape──▶ clean ──▶ data/*.csv,json ──load──▶ PostgreSQL ──serve──▶ Web UI
```

## How it works
The scraper fetches the public listing pages and parses the listing data the site embeds in each page (`window.state`) — no third-party API or keys. Listings are cleaned into 24 columns (price, area in Marla/Kanal, location hierarchy, coordinates, agency, dates, detail URL, …) and upserted into Postgres keyed on `external_id` (re-runs update in place, no duplicates).

## Components
| File | Role |
|---|---|
| `scrape_zameen.py` | Scrape + clean → write `data/dha_plots.csv` and `.json` |
| `load_to_db.py` | Create the `dha_plots` table and upsert the JSON into Postgres |
| `app.py` | FastAPI app: run scrapes with parameters and browse the stored plots |
| `templates/`, `static/` | The HTML/CSS/JS UI (param boxes with hover help + plot cards) |

## Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # then edit .env with your Postgres details
```

## Usage

**1. Scrape (CLI)**
```bash
python scrape_zameen.py --max-pages 5        # 0 = all pages
```
| Flag | Default | Description |
|---|---|---|
| `--max-pages N` | `5` | Pages to scrape. `0` = all |
| `--delay S` | `3.0` | Seconds between requests (politeness) |
| `--location-slug` | `Lahore_DHA_Defence-9` | Any zameen area, e.g. `Lahore_DHA_Defence_DHA_Phase_8-1451` |
| `--category` | `Plots` | `Plots`, `Houses_Property`, `Commercial`, … |
| `--out-dir` | `data` | Where CSV/JSON are written |

**2. Load into Postgres**
```bash
python load_to_db.py
```

**3. Web UI** (run scrapes + browse)
```bash
uvicorn app:app --port 8055      # then open http://localhost:8055
```

## Notes
- **Be polite:** the scraper sends a descriptive User-Agent, delays between pages, backs off on errors, and only requests listing paths that `robots.txt` allows. Use a reasonable `--delay` and avoid hammering the site.
- Respect zameen.com's Terms of Service; this project is for personal/educational use.
- Scraped output (`data/`) and your `.env` are gitignored.

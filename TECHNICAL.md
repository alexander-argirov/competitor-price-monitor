# Project 01: Competitor Price Monitor

## Client brief (portfolio simulation)
Inspired by a real Upwork listing, published December 1, 2026:
https://www.upwork.com/freelance-jobs/apply/Python-Developer-for-FastAPI-API-Integration-Web-Scraping_~022127767606267933264/

The listed fixed budget was $15. The exercise is not a paid commission and does not claim to meet undisclosed client requirements. The original scope includes monitoring three shops, historical price snapshots, a PostgreSQL database, a REST API, CSV/Excel reports, Docker, and documentation.

## Business objective
Help a small online retailer compare competitor prices and detect discounts, new products, and stock changes.

## Learning scope and assumptions
Phase 1 uses three fictional computer-component shop HTML fixtures, not live competitor websites. Prices are EUR and product IDs are stable across snapshots. No paid API or external access is required. Later real sources require authorization and validation of access rules.

## Parser setup and limitations
Python 3.10+ (tested with 3.12.10). The HTML parser itself uses only the standard library; report export requires openpyxl. Install dependencies once (`python -m pip install -r requirements.txt`); fixture execution then needs no network. Run `python -B -m unittest -v` from this project directory. The fixtures intentionally store the values in `article.product` data attributes. They are not representative of all real shop pages. Complete HTML documents must have a closing `html` tag. Each shop declares its numeric separators; currency is a separate EUR field. Prices must be positive and no greater than EUR 1 million. Identical duplicate rows are collapsed; every row for a conflicting or invalid duplicate ID is rejected. Rejections retain the original HTML start tag. A real-source adapter will need stronger page-completeness validation.

## Phase 1 (MVP)
- Parse product ID, product name, price, currency, shop and stock status from sample HTML.
- Normalize and validate values; report rejected records.
- Store products and dated observations in SQLite for a simple first iteration.
- Export a CSV with the latest prices and changes relative to the preceding snapshot.
- Test parsing, duplicate imports, malformed prices, missing values, and change detection.

### Run the demo (Windows PowerShell)

```powershell
python -B -m unittest -v
python monitor.py demo
```

The demo imports six dated fictional HTML files and produces `output/demo.db`, `output/price_changes.csv`, `output/rejected_records.csv` and `output/price_report.xlsx`. Rerunning the demo skips identical snapshots. To import a fixture individually, run `python monitor.py import byte-shop 2026-12-28T12:00:00Z fixtures/byte-shop.html`; run `python monitor.py export` to regenerate the reports for the regular `prices.db`. For the demo database, use `python monitor.py --db output/demo.db export`. Product identity is shop plus its own product ID; real cross-shop product matching requires a verified SKU/EAN mapping. The timestamp is explicit and converted to UTC. The first snapshot is a baseline; missing, returned, new, and unknown statuses are distinct. Invalid rows are logged separately. A price comparison can refer to an older valid observation if a price was rejected or missing; `comparison_at` identifies its time. CSV reports use semicolon-separated, quoted UTF-8 data with dot decimal notation. Import CSV with an explicit semicolon delimiter and text IDs; do not rely on double-click or regional auto-detection for untrusted CSV. Prefer the typed XLSX workbook for Excel.

## Phase 2 (closer to original listing)
- Migrate to PostgreSQL, add a FastAPI REST API, Docker setup and documentation.
- Add three authorized source adapters, scheduling and robust retries if needed.
- Optional dashboard to explore price history.

### Run the PostgreSQL and API demo with Docker

Start Docker Desktop, open PowerShell in this project folder, and create `.env` from `.env.example`. Set a unique local password in `.env`; do not commit it. The API binds only to localhost. Do not expose it directly on a public server; it has no authentication.

```powershell
Copy-Item .env.example .env
notepad .env
docker compose up -d --build
docker compose exec api python monitor.py demo --use-configured-db
```

Run the demo only against a fresh or dedicated demonstration database, not production data. See `http://localhost:8000/docs` for interactive API documentation, `/health` for health, `/changes` for the latest report, `/history/byte-shop/B-100` for price history and `/compare?name=RTX%205060` for an exact-name demo comparison. To copy the CSV outputs from the container: `docker compose cp api:/app/output/price_changes.csv ./output/price_changes-postgres.csv`. Ensure the local `output` directory exists first. Copy the Excel report using `docker compose cp api:/app/output/price_report.xlsx ./output/price_report-postgres.xlsx`. Stop the services with `docker compose down` (database volume is preserved).

Status: Docker Compose configuration was validated, then the owner launched the Docker demo locally. The API documentation rendered, the PostgreSQL CSV was exported, and its SHA-256 hash matched the SQLite CSV exactly. The smoke runner performs health, repeat-import, changes, history and comparison checks before copying that report. Live competitor URLs and scraping permission were not supplied. The fixture readers are deliberately not production scraping adapters.

Alternatively run `powershell -ExecutionPolicy Bypass -File .\Run-Docker-Demo.ps1` from this project directory to generate a local password only if missing, launch a separate smoke-test stack on port 8001, import the demo twice, perform API smoke checks, copy both reports and stop that stack after success. For a non-Docker API against the demo SQLite database, install the requirements and set `$env:DATABASE_URL='output/demo.db'` before running `python -m uvicorn api:app`. The current PostgreSQL report uses multiple queries; use it in the demo after import completes, not as a transactionally consistent concurrent production report.

## Daily job and partner APIs

Run an offline one-off test: `python daily_job.py --at 2026-12-30T08:00:00Z`. Repeat it to verify that completed shops are skipped. The default uses three fictional HTML files and a separate local database (`output/daily-demo.db`). An opt-in Docker service runs daily at 08:00 UTC and retries failed daily runs up to three attempts, with one hour between attempts. Start it only in the dedicated demo stack using `docker compose --profile schedule-demo up -d --build`. It reads the same fixture files (no live website access) and shares the demo PostgreSQL database. The schedule can be inspected with `docker compose logs scheduler`; stop it with `docker compose stop scheduler`. Copy daily output with `docker compose cp scheduler:/app/output/daily ./output/scheduled`. The default time is 10:00 Bulgaria in winter, 11:00 in summer.

Identified partner sources: JAR Computers (https://api.jarcomputers.com/), Defend.bg (https://defend.bg/partners), and Ingram Micro (https://bg.ingrammicro.eu/pcg/services/api-solution/multi-sku-price-and-stock). These are candidates, not verified usable retail feeds. Partner/reseller prices may not be comparable with consumer retail prices.

The JAR adapter in `daily_job.py` implements read-only documented product pagination, bounded retries, no redirects, response-size checks, and all-or-nothing page collection. It has been exercised against mocked JSON, never against a live account. `sources.partner.example.json` disables it by default. To enable later, obtain authorized credentials, confirm currency, confirm a category and the exact stock mapping, set `JAR_USER` and `JAR_PASSWORD` securely in the shell, copy and edit the example manifest, and pass `--config` to the job. Keep these credentials private. No order or write API is used. Defend and Ingram adapters require authorized documentation/samples and have not yet been implemented.

## Acceptance criteria
- A reproducible run on the bundled sample data without internet access after dependency installation.
- Duplicate imports do not create duplicate observations.
- A known price drop, a new product and an out-of-stock item are correctly detected in tests.
- Clear README, sample data, tests, CSV output and typed Excel workbook.

## Roles and workflow
- User: owner, learns each step and approves scope.
- Claude Code: independent technical review before implementation; no project edits unless assigned.
- Codex: coordinates implementation after the user approves the reviewed plan.

## Report delivery and acceptance checklist

- `price_changes.csv`: full latest-change rows; `rejected_records.csv`: invalid input audit, including raw HTML. `price_report.xlsx` contains the same information on **Price changes** and **Rejected records** tabs. It has filters, a frozen header, numeric prices in EUR, numeric percentage values formatted as percent, and text IDs/names (no formulas). Invalid XML characters are replaced and overlong cells are marked as truncated in XLSX; the database and CSV retain the audit detail. A missing price is blank, not zero.
- `captured_at` is the latest shop snapshot (UTC); `comparison_at` identifies an earlier observation used to compare prices. `previous_price`, `price_change`, `price_change_pct` are blank if no comparable earlier price exists. `listing_status` distinguishes baseline/existing/new/returned/missing/unknown. `missing` is reported for the first disappearance, not indefinitely. A rejected-only ID can have no known name. `stock_change` describes successive valid stock states.
- Local `python monitor.py demo` always defaults to a dedicated SQLite demo DB, even if `DATABASE_URL` is set. Use `--db` explicitly before `demo`, or `demo --use-configured-db` only for a dedicated configured demonstration database. This avoids silently inserting synthetic fixtures into another DB.
- Daily runs export reports only when all sources succeed; a partial failure logs `report: not_updated`. Existing files then represent the last successful export. The XLSX file is replaced atomically; the complete multi-file report set is not transactionally committed. Close an open workbook before refreshing.

| Acceptance item | Evidence / how to check |
| --- | --- |
| Three fictional stores and validated import | `test_price_parser.py`, `test_daily_job.py` |
| History, price and stock changes, repeated imports | `test_monitor.py` |
| CSV and Excel data parity, numeric types and safe text | `test_excel_report.py` |
| PostgreSQL / API / Docker | `Run-Docker-Demo.ps1`; existing demo already smoke-tested, new XLSX copy requires rebuilding and rerunning |
| Scheduled offline ingestion | `test_daily_job.py`; owner verified scheduler logs |
| Live sources | Not accepted: no authorized live feeds supplied; JAR adapter mock-tested only |

Run `powershell -ExecutionPolicy Bypass -File .\Run-Docker-Demo.ps1` from the project directory to smoke-test a separate Compose project (`price-monitor-smoke`) on port 8001 with its own PostgreSQL volume; no scheduler runs in that stack. It copies CSV and XLSX reports into `output/` and stops the smoke stack after success, retaining its volume. The existing project on port 8000 is untouched. Once verified, rebuild the normal demo stack with `docker compose --profile schedule-demo up -d --build`. The daily CLI also defaults to a dedicated local SQLite database unless `--db` or `--use-configured-db` is supplied explicitly (Compose scheduler uses the latter).

All portfolio claims must explicitly distinguish the working synthetic demonstration from a live client deployment.

## Phase 3: public real price observations (Open Prices)

Comparor was not used because signup was blocked. Open Prices provides an open,
read-only API without an account or API key:
https://prices.openfoodfacts.org/ and
https://openfoodfacts.github.io/documentation/docs/Open-prices/prices/prices_list/.
Data attribution: Open Prices / Open Food Facts (ODbL), location data © OpenStreetMap
contributors (ODbL); https://www.openstreetmap.org/copyright and
https://opendatacommons.org/licenses/odbl/1-0/.

On 2026-12-30 the public API returned 44 observations in France for Nutella 400 g
 (barcode 3017620422003) from 2026-01-01. The bundled
`fixtures/open-prices-sample.json` contains 18 selected, normalized real records
from that response, including one source-marked duplicate; no contributor names,
proofs, receipts or personal data are retained. The source query and retrieval date are
in the fixture. The sample is not a full API export or synthetic data.

**Run the real-data demonstration in Docker (no registration or email needed):**

```powershell
powershell -ExecutionPolicy Bypass -File .\Run-Open-Prices.ps1
```

**Fetch fresh API data directly** (the provider asks for a contact email in the
User-Agent; it is sent to Open Prices, not saved in project files):

```powershell
powershell -ExecutionPolicy Bypass -File .\Run-Open-Prices.ps1 -Live
```

The script requires the existing local PostgreSQL `.env` setup. With `-Live` it
rebuilds the API service and imports into dedicated tables in the existing PostgreSQL
database; fictional fixture tables are unchanged. It copies CSV and Excel files
into `output/open-prices-docker/` and checks the REST response. Without `-Live`,
the sample is now isolated in a separate SQLite database and copied to
`output/open-prices-sample-docker/`; it does not populate the live dashboard.
The normal API address is `http://localhost:8000/docs`; use
`GET /open-prices/observations` (optional barcode, country, since, latest_only, limit,
offset). The original /compare, /changes and /history routes remain fixture-only.
Local alternative after installing project requirements: `python -B open_prices.py sample`
uses the dedicated SQLite database in `output/open-prices-sample/`. For a live local run,
set `$env:OPEN_PRICES_CONTACT = Read-Host 'Public API contact email'` and run
`python -B open_prices.py collect`; remove the environment variable afterwards.
Both sample and direct imports are repeatable by source ID and honor newer source
corrections and duplicate-marking. Fetching is bounded to 20 pages at 100 records
each, paced, with no redirects; a rate limit stops further requests. If pagination
fails, nothing is imported. Large results need narrower dates. A row contradicting
the requested dimensions also fails the batch. Malformed individual records with
valid IDs are instead recorded in `rejected_observations.csv` (ID and fixed diagnostic,
no raw content); other valid records continue. Up to one day of date tolerance is
allowed for local dates across UTC midnight. An unidentifiable or repeated ID still
fails the batch. This is a pilot adapter: absences in later queries do not imply
deletion and saved historical observations may include prices the source later
withdraws or invalidates. Separate CSV/Excel exports are not an atomic multi-file
transaction. Close any open workbook before a report refresh. A malformed correction
with a valid source update timestamp now hides the old price until a newer valid
version arrives. Without a usable update timestamp, the earlier price may still be visible.

**Meaning of the reports:** historical crowdsourced prices, not current web-shop
offers, live inventory, or official retailer feeds. Stock is always unknown. Compare
exact barcode, currency and physical store ID, only within the same pricing basis
and discount flag across distinct observed dates. A missing pricing basis is
explicitly "unspecified"; this is not a verified unit-price measure. Conflicting
same-day prices are retained, and change calculations are withheld for ambiguous
consecutive days. The latest-per-location view may show several prices on the
same day; it is not a current-price ranking. Freshness depends on contributors.
The Excel workbook has Observed prices and Latest per location sheets, with dates,
numeric prices (up to three decimals), explicit stock uncertainty and source attribution.

## Phase 4: portfolio dashboard and opt-in daily refresh

The local dashboard is served by FastAPI at `http://localhost:8000/dashboard`.
It reads the saved real observations, with barcode, country, start-date, retailer,
pricing-basis and discount filters; summary metrics; trading-style daily median
price curve with shaded area, latest observed value, change over the selected
chart period, 30/90/180-day/all history controls anchored to the last observed
date, and crosshair showing daily observed range and count; historical
retailer price ranges; sortable and paginated table; and filtered semicolon CSV
export. It never fetches a retailer site from the browser. The reload button
reloads saved observations, not the upstream source. The date/price filters apply
to the entire dashboard; the latest-per-location and sort selectors affect only the
table and CSV export. Chart period controls affect only the curve. The line
connects actual observed days as a visual guide, not measured prices between them;
the daily median can combine different physical stores and is not a continuous
market-price or single-store series. Numeric price ranges are historical, not recommendations.
No CDN or third-party frontend assets are required. The initial interface is
English for international portfolio use.

If existing real observations have already been collected, rebuild the API without
accessing the upstream source or overwriting Excel reports:

```powershell
powershell -ExecutionPolicy Bypass -File .\Run-Open-Prices.ps1 -DashboardOnly
```

For automated daily collection of the current demonstration product (Nutella,
France), explicitly enable the separate live scheduler:

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-Open-Prices-Scheduler.ps1
```

The prompt asks for the public API contact email. This is visible in the scheduler
container configuration, not written to a project file by the script. It attempts
one collection per UTC day at/after 08:00 UTC (10:00 Bulgaria in winter, 11:00 in
summer), using a rolling 365-day query. A PostgreSQL claim prevents repeat requests
on the same UTC day, including after restarts; failure, rate limiting, or interruption
after a claim does not trigger same-day retries. Before a claim, temporary database
errors are retried every five minutes. HTTP 429 Retry-After deadlines are persisted
and honored across UTC days by the scheduler; manual live runs are not coordinated
with these claims, so do not run them during a rate-limit cooldown. The claim can remain in "running" status if the
process is interrupted. Docker and the computer must be running; missed days are
not replayed. The profile is not enabled by default. The scheduler stores reports
in its dedicated volume; Dashboard reads the same live PostgreSQL tables. The demo
scheduler is still separate and fixture-only.

```powershell
docker compose logs open-prices-scheduler
docker compose --profile schedule-open-prices stop open-prices-scheduler
```

After a Docker/PC restart, check the service and start it again if needed. No
scheduled live request is made until the owner runs the start script.

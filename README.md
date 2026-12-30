# Competitor Price Monitor

A portfolio implementation of a retailer price-observation pipeline: collect prices, validate and store historical observations, explore them through a dashboard, and export client-ready reports.

**Status:** working local portfolio project, tested with real public data. Not a paid client deployment.

## What it does

- Integrates a public read-only price API (Open Prices) and supports separate fictional HTML fixtures for reproducible parser and stock-transition demonstrations.
- Matches products by barcode and records observation date, physical retail location, price, currency, discount flag and pricing basis.
- Stores price history in PostgreSQL, with an isolated SQLite alternative for local demonstrations.
- Handles duplicate source records, corrections, rejected observations and incomplete API pagination.
- Offers a FastAPI REST API and a browser dashboard with retailer, country, date, pricing-basis and discount filters.
- Charts daily observed median prices on a time axis with period controls, crosshair, historical price ranges and filtered CSV export.
- Produces formatted Excel and CSV historical-price reports.
- Supports an opt-in Docker scheduler with persistent daily claims and rate-limit cooldown handling.

## Demonstrated results

The public Open Prices API was queried on 30 December 2026 for Nutella (barcode 3017620422003) in France, covering observations in 2026.

| Metric | Verified result |
|---|---:|
| Source observations returned | 44 |
| Accepted unique observations | 42 |
| Source duplicates skipped | 2 |
| Physical retail locations | 29 |
| Latest-date observations | 31 |
| Python tests passing | 41 |
| JavaScript chart-data tests passing | 4 |

The Docker/PostgreSQL live import, REST API, dashboard and daily scheduler completed successfully on the owner's machine. A same-day restart was reported to return the already-attempted status rather than repeating the scheduled request.

## Architecture

```mermaid
flowchart LR
    A[Open Prices API] --> B[Validation and normalization]
    B --> C[(PostgreSQL)]
    B --> D[Rejection audit]
    C --> E[FastAPI]
    E --> F[Interactive dashboard]
    C --> G[CSV and Excel exports]
    H[Opt-in daily scheduler] --> A
    H --> C
```

**Stack:** Python 3.12 · FastAPI · PostgreSQL · SQLite · Docker Compose · HTML/CSS/JavaScript · openpyxl · unittest · Node test runner.

## Try it locally

### Offline demonstration

Python 3.12 is recommended. Install the pinned requirements (internet required once for installation), then use the bundled public historical subset; it does not call the external API.

```powershell
python -m pip install -r requirements.txt
python -B open_prices.py sample
$env:DATABASE_URL = 'output/open-prices-sample/observations.db'
python -m uvicorn api:app --host 127.0.0.1 --port 8000
```

Visit [the dashboard](http://127.0.0.1:8000/dashboard) and [REST API docs](http://127.0.0.1:8000/docs). Stop Uvicorn with Ctrl+C, and remove the temporary environment variable with `Remove-Item Env:DATABASE_URL`. The offline sample has 18 selected records, 17 accepted after excluding one duplicate; it is not the full live example.

### Docker and live public observations

Start Docker Desktop. In PowerShell, create a local `.env` from the example and replace the placeholder password with a unique value. Never commit the local `.env`.

```powershell
Copy-Item .env.example .env
notepad .env
powershell -ExecutionPolicy Bypass -File .\Run-Open-Prices.ps1 -Live
```

The public API requires no account or API key. The script asks for a contact email to identify the API client; it is transmitted to Open Prices. Do not copy the command above over an existing production `.env`.

Open the dashboard at [localhost:8000/dashboard](http://localhost:8000/dashboard). Reports appear under `output/open-prices-docker/`. The available observations change over time, so the recorded demo counts are not guaranteed on a new run.

Enable the optional daily scheduler only if you intend to make recurring API requests:

```powershell
powershell -ExecutionPolicy Bypass -File .\Start-Open-Prices-Scheduler.ps1
docker compose logs open-prices-scheduler
```

The scheduler runs at or after 08:00 UTC, only when Docker and the computer are running. The email is visible in the scheduler container configuration. To stop the live job:

```powershell
docker compose --profile schedule-open-prices stop open-prices-scheduler
```

### Tests

```powershell
python -B -m unittest -v
node --test dashboard/chart-data.test.js
```

The unit tests use local samples or mocked network responses, not live API calls.

## Scope and limitations

- Public observations are historical and often irregular. They do not establish current offers, inventory or live retail availability.
- The daily median can combine different physical stores. The connected line shows observed dates, not measured prices between observations or a continuous retail index.
- The demonstrated scheduler tracks one configured barcode and country; it is not a general product-management service.
- The original three fictional retailer fixtures demonstrate stock changes; live Open Prices does not provide stock availability.
- API availability, coverage and terms depend on the upstream provider. No access protection is bypassed.
- Local application only: no production authentication, public hosting, notification service or multi-tenant access is configured.
- The code uses AI-assisted collaborative development and was tested by the project owner. No paid-client relationship or production SLA is claimed.

## Data attribution

Historical price data: [Open Prices / Open Food Facts](https://prices.openfoodfacts.org/) and [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/1-0/). The bundled subset includes its source query and retrieval date and excludes contributor names, receipt images and proof data. The data license does not determine the license for this project's application code.

For detailed setup, implementation and source semantics, see [technical documentation](TECHNICAL.md) in the export package (the working project has this documentation in README.md).

# Competitor Price Monitor

Portfolio simulation, not a paid or deployed client project. Setup, usage and limitations: [README.md](README.md).

## Architecture

| Area | Files |
| --- | --- |
| Fixture parsing and monitoring (SQLite, CSV) | `price_parser.py`, `monitor.py`, `fixtures/` |
| Excel export | `excel_report.py` |
| PostgreSQL storage | `postgres_backend.py` |
| REST API and dashboard serving | `api.py` (FastAPI) |
| Dashboard | `dashboard/` (HTML, CSS, JavaScript; no CDN) |
| Daily fixture/partner job | `daily_job.py`, `sources.*.json` |
| Real price observations (Open Prices) | `open_prices.py`, `open_prices_daily.py` |
| Containers | `Dockerfile`, `compose.yaml` |
| Owner-run scripts (PowerShell) | `Run-Docker-Demo.ps1`, `Run-Open-Prices.ps1`, `Start-Open-Prices-Scheduler.ps1` |

Compose services: `db`, `api`, `scheduler` (profile `schedule-demo`), `open-prices-scheduler` (profile `schedule-open-prices`).

API routes: `/health`, `/changes`, `/history/{shop}/{product_id}`, `/compare`, `/open-prices/observations`, `/dashboard`.

## Implemented features

- Import of three fictional shops with validation and a rejected-record audit.
- Price history; price, stock and listing-status changes; repeatable imports.
- CSV and typed XLSX reports.
- Opt-in daily jobs with duplicate-run protection.
- JAR Computers partner adapter: disabled, tested against mocks only.
- Open Prices pilot: bounded read-only collection, source corrections, separate tables.
- Dashboard: filters, median price curve, retailer ranges, table, CSV export.

## Constraints

- The API has no authentication; keep it bound to localhost.
- Fixture data is synthetic. Open Prices data is historical and crowdsourced (ODbL attribution required), not current offers or stock.
- `/changes`, `/history` and `/compare` cover fixture data only.

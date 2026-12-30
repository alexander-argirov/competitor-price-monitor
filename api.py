"""Read-only REST API for the price monitor."""
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from monitor import connect, latest_changes, money
from open_prices import observations, latest_observations, ATTRIBUTION, DEFAULT_BARCODE

app = FastAPI(title='Competitor Price Monitor', version='1.0.0')
dashboard_dir = Path(__file__).parent / 'dashboard'
app.mount('/dashboard-assets', StaticFiles(directory=dashboard_dir), name='dashboard-assets')


@app.get('/dashboard', include_in_schema=False)
def dashboard():
    return FileResponse(dashboard_dir / 'index.html')


@contextmanager
def database():
    target = os.environ.get('DATABASE_URL', 'output/prices.db')
    if not target.startswith(('postgresql://', 'postgres://')):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    db = connect(target)
    try:
        yield db
    finally:
        db.close()


@app.get('/health')
def health():
    with database() as db:
        db.execute('SELECT 1').fetchone()
    return {'status': 'ok'}


@app.get('/changes')
def changes(shop: str | None = None, limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0, le=1000000)):
    with database() as db:
        rows = [r for r in latest_changes(db) if shop is None or r['shop'] == shop]
    return {'total': len(rows), 'items': rows[offset:offset+limit]}


@app.get('/history/{shop}/{product_id:path}')
def history(shop: str, product_id: str, limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0, le=1000000)):
    with database() as db:
        records = db.execute('SELECT s.captured_at,o.name,o.price_cents,o.currency,o.stock_status FROM observations o JOIN snapshots s ON s.id=o.snapshot_id WHERE s.shop=? AND o.product_id=? ORDER BY s.captured_at DESC LIMIT ? OFFSET ?', (shop,product_id,limit,offset))
        items = [dict(r) for r in records]
    for item in items:
        item['price'] = money(item.pop('price_cents'))
    return {'items':items}


@app.get('/compare')
def compare(name: str = Query(min_length=1, max_length=200)):
    # Exact-name matching applies to deliberately standardized fixture names only.
    # Real adapters must provide verified SKU/EAN mapping.
    with database() as db:
        items = [r for r in latest_changes(db) if r['name'].casefold() == ' '.join(name.split()).casefold() and r['price'] and r['stock_status'] == 'in_stock']
    items.sort(key=lambda r: int(r['price'].replace('.', '')))
    return {'matching': 'exact normalized fixture name; not verified SKU', 'items':items}


@app.get('/open-prices/observations')
def real_observations(
    barcode: str = Query(DEFAULT_BARCODE, pattern=r'^[0-9]{8,14}$'),
    country: str = Query('FR', pattern=r'^[A-Z]{2}$'),
    since: date = Query(date(2026, 1, 1)),
    latest_only: bool = False,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0, le=1000000),
):
    with database() as db:
        rows = observations(db, barcode, country, since.isoformat())
    if latest_only:
        rows = latest_observations(rows)
    return {'attribution': ATTRIBUTION, 'note': 'Historical observations; stock and current prices unknown.',
            'total': len(rows), 'items': rows[offset:offset+limit]}

"""Import dated shop snapshots and export changes without external services."""

import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import os
from pathlib import Path
import sqlite3

from price_parser import parse_products

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY, shop TEXT NOT NULL, captured_at TEXT NOT NULL,
    content_sha256 TEXT NOT NULL, UNIQUE(shop, captured_at)
);
CREATE TABLE IF NOT EXISTS observations (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), product_id TEXT NOT NULL,
    name TEXT NOT NULL, price_cents INTEGER CHECK(price_cents > 0), currency TEXT NOT NULL CHECK(currency = 'EUR'),
    stock_status TEXT NOT NULL CHECK(stock_status IN ('in_stock','out_of_stock')),
    PRIMARY KEY(snapshot_id, product_id), CHECK(price_cents IS NOT NULL OR stock_status = 'out_of_stock')
);
CREATE TABLE IF NOT EXISTS rejections (
    id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES snapshots(id),
    product_id TEXT, reason TEXT NOT NULL, raw_text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS open_price_observations (
    source_id BIGINT PRIMARY KEY, product_code TEXT NOT NULL, name TEXT NOT NULL,
    shop TEXT NOT NULL, location_id BIGINT NOT NULL, city TEXT NOT NULL,
    country TEXT NOT NULL, observed_date TEXT NOT NULL,
    price_mills BIGINT NOT NULL CHECK(price_mills > 0),
    currency TEXT NOT NULL CHECK(currency = 'EUR'), price_basis TEXT NOT NULL,
    discounted INTEGER NOT NULL CHECK(discounted IN (0,1)),
    source_updated TEXT NOT NULL, retrieved_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS open_price_exclusions (
    source_id BIGINT PRIMARY KEY, source_updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS open_price_rejections (
    source_id BIGINT NOT NULL, product_code TEXT NOT NULL, country TEXT NOT NULL,
    retrieved_on TEXT NOT NULL, reason TEXT NOT NULL,
    PRIMARY KEY(source_id, product_code, country, retrieved_on, reason)
);
CREATE TABLE IF NOT EXISTS open_price_daily_runs (
    slot TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS open_price_lookup ON open_price_observations(product_code,country,observed_date);
"""
FIELDS = ['shop','product_id','name','captured_at','price','currency','stock_status','previous_price','comparison_at','price_change','price_change_pct','listing_status','stock_change']
REJECT_FIELDS = ['shop','captured_at','product_id','reason','raw_text']


def connect(path):
    if str(path).startswith(('postgresql://', 'postgres://')):
        from postgres_backend import PostgresConnection
        return PostgresConnection(str(path), SCHEMA)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript(SCHEMA)
    return db


def canonical_time(value):
    instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if instant.utcoffset() is None:
        raise ValueError('Snapshot time must include a timezone')
    return instant.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def import_snapshot(db, shop, captured_at, html_bytes):
    stamp = canonical_time(captured_at)
    if b'\x00' in html_bytes:
        raise ValueError('HTML contains a NUL byte')
    digest = hashlib.sha256(html_bytes).hexdigest()
    products, rejected = parse_products(html_bytes.decode('utf-8'), shop)
    with db:
        prior = db.execute('SELECT content_sha256 FROM snapshots WHERE shop=? AND captured_at=?', (shop, stamp)).fetchone()
        if prior:
            if prior['content_sha256'] != digest:
                raise ValueError('Different content already exists at the same shop and time')
            return {'status': 'skipped', 'accepted': 0, 'rejected': 0}
        cursor = db.execute('INSERT INTO snapshots(shop,captured_at,content_sha256) VALUES(?,?,?) RETURNING id', (shop, stamp, digest))
        snapshot_id = cursor.fetchone()['id']
        db.executemany('INSERT INTO observations VALUES(?,?,?,?,?,?)', [(snapshot_id, p.product_id, p.name, p.price_cents, p.currency, p.stock_status) for p in products])
        db.executemany('INSERT INTO rejections(snapshot_id,product_id,reason,raw_text) VALUES(?,?,?,?)', [(snapshot_id,r['product_id'],r['reason'],r['raw']) for r in rejected])
    return {'status': 'imported', 'accepted': len(products), 'rejected': len(rejected)}


def money(cents):
    return '' if cents is None else f'{Decimal(cents) / 100:.2f}'


def _observations(db, snapshot_id):
    return {} if snapshot_id is None else {row['product_id']: row for row in db.execute('SELECT * FROM observations WHERE snapshot_id=?', (snapshot_id,))}


def latest_changes(db):
    rows = []
    for shop_row in db.execute('SELECT DISTINCT shop FROM snapshots ORDER BY shop'):
        shop = shop_row['shop']
        snapshots = list(db.execute('SELECT id,captured_at FROM snapshots WHERE shop=? ORDER BY captured_at DESC LIMIT 2', (shop,)))
        latest = snapshots[0]
        previous_id = snapshots[1]['id'] if len(snapshots) > 1 else None
        current = _observations(db, latest['id'])
        previous = _observations(db, previous_id)
        rejected_ids = {row['product_id'] for row in db.execute('SELECT product_id FROM rejections WHERE snapshot_id=?', (latest['id'],))}
        # A previous rejected ID is not a proven absence.
        previous_rejected = set() if previous_id is None else {row['product_id'] for row in db.execute('SELECT product_id FROM rejections WHERE snapshot_id=?', (previous_id,))}
        seen = {row['product_id'] for row in db.execute('SELECT DISTINCT o.product_id FROM observations o JOIN snapshots s ON s.id=o.snapshot_id WHERE s.shop=? AND s.captured_at<?', (shop, latest['captured_at']))}
        previously_rejected = {row['product_id'] for row in db.execute('SELECT DISTINCT r.product_id FROM rejections r JOIN snapshots s ON s.id=r.snapshot_id WHERE s.shop=? AND s.captured_at<? AND r.product_id IS NOT NULL', (shop,latest['captured_at']))}
        for product_id in sorted(set(current) | set(previous) | (rejected_ids - {None}) | (previous_rejected - {None})):
            now, before = current.get(product_id), previous.get(product_id)
            unknown = now is None and (product_id in rejected_ids or None in rejected_ids)
            if now is None:
                status = 'unknown' if unknown or before is None else 'missing'
            elif previous_id is None:
                status = 'baseline'
            elif before is not None:
                status = 'existing'
            elif product_id in previous_rejected or None in previous_rejected:
                status = 'unknown'
            else:
                status = 'returned' if product_id in seen else ('unknown' if product_id in previously_rejected else 'new')
            delta = pct = stock_change = comparison_at = ''
            last_valid = before
            if now is not None and (before is None or before['price_cents'] is None):
                last_valid = db.execute('SELECT o.*,s.captured_at FROM observations o JOIN snapshots s ON s.id=o.snapshot_id WHERE s.shop=? AND o.product_id=? AND s.captured_at<? AND o.price_cents IS NOT NULL ORDER BY s.captured_at DESC LIMIT 1', (shop,product_id,latest['captured_at'])).fetchone()
            if last_valid is not None and last_valid['price_cents'] is not None:
                comparison_at = last_valid['captured_at'] if last_valid is not before else snapshots[1]['captured_at']
            if now is not None and last_valid is not None:
                a, b = now['price_cents'], last_valid['price_cents']
                if a is not None and b is not None:
                    delta = money(a-b)
                    pct = f'{Decimal(a-b)*100/Decimal(b):.2f}'
            if now is not None and before is not None:
                if now['stock_status'] != before['stock_status']:
                    stock_change = f"{before['stock_status']} -> {now['stock_status']}"
            row = {
                'shop':shop,'product_id':product_id,'name':(now or before)['name'] if (now or before) else '',
                'captured_at':latest['captured_at'],'price':money(now['price_cents']) if now else '',
                'currency':now['currency'] if now else '', 'stock_status':now['stock_status'] if now else '',
                'previous_price':money(last_valid['price_cents']) if last_valid else '', 'comparison_at':comparison_at,'price_change':delta,'price_change_pct':pct,
                'listing_status':status,'stock_change':stock_change,
            }
            rows.append(row)
    return rows


def write_csv(path, rows, fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=';', quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in rows:
            # Prevent spreadsheet formula interpretation of untrusted website text.
            clean = dict(row)
            for key in ('shop','product_id','name','reason','raw_text'):
                value = clean.get(key)
                if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
                    clean[key] = "'" + value
            writer.writerow(clean)


def export_reports(db, directory):
    from excel_report import write_excel
    folder = Path(directory)
    rows = latest_changes(db)
    rejects = [dict(row) for row in db.execute('SELECT s.shop,s.captured_at,r.product_id,r.reason,r.raw_text FROM rejections r JOIN snapshots s ON s.id=r.snapshot_id ORDER BY s.shop,s.captured_at,r.id')]
    write_excel(folder/'price_report.xlsx', rows, FIELDS, rejects, REJECT_FIELDS)
    write_csv(folder/'price_changes.csv', rows, FIELDS)
    write_csv(folder/'rejected_records.csv', rejects, REJECT_FIELDS)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db')
    sub = parser.add_subparsers(dest='command', required=True)
    imp = sub.add_parser('import'); imp.add_argument('shop'); imp.add_argument('captured_at'); imp.add_argument('html', type=Path)
    exp = sub.add_parser('export'); exp.add_argument('--output', default='output')
    demo = sub.add_parser('demo'); demo.add_argument('--output', default='output')
    demo.add_argument('--use-configured-db', action='store_true', help='Explicitly opt into DATABASE_URL for this dedicated demo database')
    args = parser.parse_args()
    if args.command == 'demo' and args.use_configured_db:
        if args.db is not None or not os.environ.get('DATABASE_URL'):
            parser.error('--use-configured-db requires DATABASE_URL and cannot be combined with --db')
        args.db = os.environ['DATABASE_URL']
    if args.db is None:
        args.db = 'output/demo.db' if args.command == 'demo' else os.environ.get('DATABASE_URL') or 'output/prices.db'
    if not args.db.startswith(('postgresql://','postgres://')):
        Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    db = connect(args.db)
    try:
        if args.command == 'import':
            print(import_snapshot(db, args.shop, args.captured_at, args.html.read_bytes()))
        elif args.command == 'export':
            print(f'Exported {export_reports(db, args.output)} rows.')
        else:
            fixtures = Path(__file__).parent / 'fixtures'
            for shop in ('byte-shop','gear-shop','pc-shop'):
                for stamp, suffix in [('2026-12-28T12:00:00Z',''),('2026-12-29T12:00:00Z','-latest')]:
                    print(shop, stamp, import_snapshot(db, shop, stamp, (fixtures/f'{shop}{suffix}.html').read_bytes()))
            print(f'Exported {export_reports(db, args.output)} rows.')
    finally:
        db.close()


if __name__ == '__main__':
    main()

"""Daily importer for fixture files and explicitly authorized partner feeds."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from monitor import canonical_time, connect, export_reports, import_snapshot
from price_parser import parse_products


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # Do not forward Basic authentication to a different host.


def jar_page(category_id, page):
    user, password = os.environ.get('JAR_USER'), os.environ.get('JAR_PASSWORD')
    if not user or not password:
        raise ValueError('JAR partner credentials are required')
    url = 'https://api.jarcomputers.com/api/products?' + urlencode({'format':'json','category_id':category_id,'page':page})
    token = base64.b64encode(f'{user}:{password}'.encode()).decode('ascii')
    request = Request(url, headers={'Authorization': f'Basic {token}', 'Accept':'application/json','User-Agent':'PriceMonitorPortfolio/1.0'})
    opener = build_opener(NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(request,timeout=20) as response:
                blob = response.read(8_000_001)
                if len(blob)>8_000_000: raise ValueError('Partner response exceeded size limit')
                return json.loads(blob,parse_float=Decimal)
        except HTTPError as exc:
            if exc.code not in {429,500,502,503,504} or attempt == 2:
                raise RuntimeError(f'Partner returned HTTP {exc.code}') from None
            delay = 2 ** attempt
            header = exc.headers.get('Retry-After','')
            if header.isdigit():
                delay = int(header)
                if delay > 120: raise RuntimeError('Partner requested a longer retry interval; defer import') from None
            time.sleep(delay)
        except (URLError,TimeoutError):
            if attempt == 2: raise RuntimeError('Partner request unavailable') from None
            time.sleep(2**attempt)


def jar_html(source, fetch_page=jar_page, pause=time.sleep):
    """Normalize complete paginated JSON into the existing validated fixture format."""
    if source.get('authorized') is not True or source.get('currency') != 'EUR':
        raise ValueError('Explicit partner authorization and confirmed EUR pricing are required')
    category = source.get('category_id')
    if type(category) is not int or category < 1:
        raise ValueError('A verified partner category ID is required')
    stock_map = source.get('stock_map') or {}
    if not stock_map or any(v not in {'in_stock','out_of_stock'} for v in stock_map.values()):
        raise ValueError('Invalid availability mapping')
    cap = min(int(source.get('max_pages',20)),100)
    page = 1; total = None; rows = []
    while True:
        data = fetch_page(category,page)
        meta = data['pages']; expected = int(meta['cnt'])
        if int(meta['page']) != page or expected < 1 or expected > cap or (total is not None and total != expected):
            raise ValueError('Partner pagination changed or exceeded configured cap; snapshot not imported')
        total = expected
        products = data['products']
        if not isinstance(products,dict) or not products:
            raise ValueError('Empty or invalid product page; snapshot not imported')
        for key,p in products.items():
            if not isinstance(p,dict): raise ValueError('Invalid partner product object')
            if not isinstance(p.get('code'),str) or not p['code'].strip():
                raise ValueError('Missing stable partner product code; snapshot not imported')
            price = p.get('price')
            price_text = format(price,'f') if isinstance(price,Decimal) else str(price) if price is not None else ''
            if '.' in price_text and len(price_text.rsplit('.',1)[1]) == 1: price_text += '0'
            fields = {'id':p['code'],'name':p.get('product_name') or '', 'price':price_text, 'currency':'EUR','stock':stock_map.get(p.get('avail'),'unknown')}
            attrs = ' '.join(f'data-{name}="{escape(str(value),quote=True)}"' for name,value in fields.items())
            rows.append(f'<article class="product" {attrs}></article>')
        if page == total: break
        page += 1; pause(1)
    return ('<html>'+''.join(rows)+'</html>').encode('utf-8')


def run_daily(db, config, stamp):
    stamp = canonical_time(stamp)
    sources = json.loads(config.read_text(encoding='utf-8'))['sources']
    shops = [s['shop'] for s in sources]
    if not shops or len(set(shops))!=len(shops): raise ValueError('Sources must contain unique shop IDs')
    results = []
    for source in sources:
        shop = source['shop']
        try:
            if db.execute('SELECT id FROM snapshots WHERE shop=? AND captured_at=?',(shop,stamp)).fetchone():
                results.append({'shop':shop,'status':'already_completed'}); continue
            if source['type']=='fixture':
                path = (config.parent / source['path']).resolve()
                if not path.is_relative_to(config.parent.resolve()): raise ValueError('Fixture path must stay under config folder')
                content = path.read_bytes()
            elif source['type']=='jar_partner' and shop=='jar-computers':
                content = jar_html(source)
            else: raise ValueError('Unsupported source')
            accepted,_ = parse_products(content.decode('utf-8'),shop)
            if not accepted: raise ValueError('All feed rows rejected; no snapshot committed')
            results.append({'shop':shop,**import_snapshot(db,shop,stamp,content)})
        except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
            # Report the type, not credentials, raw URLs, or remote response content.
            results.append({'shop':shop,'status':'failed','error':type(exc).__name__})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path(__file__).parent/'sources.demo.json')
    parser.add_argument('--db')
    parser.add_argument('--use-configured-db', action='store_true', help='Explicitly opt into DATABASE_URL')
    parser.add_argument('--output',default='output/daily')
    parser.add_argument('--at',help='Explicit timestamp for one-off run')
    parser.add_argument('--watch',action='store_true',help='Run every day at 08:00 UTC until stopped')
    args = parser.parse_args()
    if args.use_configured_db:
        if args.db is not None or not os.environ.get('DATABASE_URL'):
            parser.error('--use-configured-db requires DATABASE_URL and cannot be combined with --db')
        args.db = os.environ['DATABASE_URL']
    if args.db is None: args.db = 'output/daily-demo.db'
    if args.watch and args.at: parser.error('--watch and --at cannot be combined')
    if not args.db.startswith(('postgresql://','postgres://')): Path(args.db).parent.mkdir(parents=True,exist_ok=True)
    attempts = 0
    last_slot = None
    while True:
        now = datetime.now(timezone.utc)
        slot = now.replace(hour=8,minute=0,second=0,microsecond=0)
        if args.watch and now<slot: time.sleep((slot-now).total_seconds())
        stamp = args.at or slot.isoformat()
        if stamp != last_slot: attempts = 0; last_slot = stamp
        attempts += 1
        db = None
        try:
            db = connect(args.db)
            results = run_daily(db,args.config,stamp)
            print(json.dumps(results,ensure_ascii=True),flush=True)
            failed = any(r['status']=='failed' for r in results)
            if not failed: export_reports(db,args.output)
            else: print(json.dumps({'report':'not_updated','reason':'one or more sources failed'}),flush=True)
        except Exception as exc:
            if not args.watch: raise
            print(json.dumps({'status':'failed','error':type(exc).__name__}),flush=True)
            failed = True
        finally:
            if db is not None: db.close()
        if not args.watch: return int(failed)
        if failed and attempts < 3:
                # Retry in an hour; completed shops are skipped.
            time.sleep(3600)
        else:
            time.sleep(max(1,(slot+timedelta(days=1)-datetime.now(timezone.utc)).total_seconds()))


if __name__=='__main__': raise SystemExit(main())

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from daily_job import jar_html, run_daily
from monitor import connect
from price_parser import parse_products


class DailyJobTests(unittest.TestCase):
    def test_paginated_partner_fixture(self):
        source={'authorized':True,'currency':'EUR','category_id':123,'max_pages':2,'stock_map':{'available':'in_stock','unavailable':'out_of_stock'}}
        def fake_page(category,page):
            self.assertEqual(category,123)
            return {'pages':{'page':page,'cnt':2},'products':{str(page):{'code':str(page),'product_name':'GPU & accessory','price':Decimal('100.5'),'avail':'available'}}}
        products,rejected = parse_products(jar_html(source,fake_page,lambda _:None).decode(),'jar-computers')
        self.assertEqual([p.price_cents for p in products],[10050,10050])
        self.assertEqual(products[0].name,'GPU & accessory')
        self.assertEqual(rejected,[])
        with self.assertRaises(ValueError):
            jar_html(dict(source,authorized=False),fake_page,lambda _:None)
        with self.assertRaises(ValueError):
            jar_html(dict(source,max_pages=1),fake_page,lambda _:None)

    def test_daily_demo_repeat(self):
        db=connect(':memory:')
        try:
            config=Path(__file__).parent/'sources.demo.json'
            stamp='2026-12-29T08:00:00Z'
            self.assertEqual([r['status'] for r in run_daily(db,config,stamp)],['imported']*3)
            self.assertEqual([r['status'] for r in run_daily(db,config,stamp)],['already_completed']*3)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],3)
        finally: db.close()

    def test_bad_feed_keeps_database_unchanged(self):
        db=connect(':memory:')
        try:
            with TemporaryDirectory() as folder:
                root=Path(folder)
                (root/'bad.html').write_text('<html><article class="product" data-id="bad"></article></html>',encoding='utf-8')
                config=root/'sources.json'
                config.write_text('{"sources":[{"shop":"byte-shop","type":"fixture","path":"bad.html"}]}',encoding='utf-8')
                self.assertEqual(run_daily(db,config,'2026-12-29T08:00:00Z')[0]['status'],'failed')
                self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],0)
        finally: db.close()

    def test_partial_failure_marks_existing_report_stale(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fixtures = Path(__file__).parent / 'fixtures'
            (root/'valid.html').write_bytes((fixtures/'byte-shop.html').read_bytes())
            (root/'bad.html').write_text('<html></html>', encoding='utf-8')
            config = root/'sources.json'
            config.write_text(json.dumps({'sources': [
                {'shop':'byte-shop','type':'fixture','path':'valid.html'},
                {'shop':'gear-shop','type':'fixture','path':'bad.html'},
            ]}), encoding='utf-8')
            report_dir = root/'reports'; report_dir.mkdir()
            old = report_dir/'price_changes.csv'; old.write_bytes(b'old report')
            dbpath = root/'demo.db'
            result = subprocess.run([sys.executable, '-B', str(Path(__file__).parent/'daily_job.py'), '--config', str(config), '--db', str(dbpath), '--output', str(report_dir), '--at', '2026-12-30T08:00:00Z'], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr.decode(errors='replace'))
            self.assertIn(b'"report": "not_updated"', result.stdout)
            self.assertEqual(old.read_bytes(), b'old report')
            self.assertFalse((report_dir/'price_report.xlsx').exists())
            db = connect(dbpath)
            try: self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0], 1)
            finally: db.close()


if __name__=='__main__': unittest.main()

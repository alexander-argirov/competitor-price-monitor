from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from monitor import connect, export_reports, import_snapshot, latest_changes

FIXTURES = Path(__file__).parent / 'fixtures'
T1 = '2026-12-28T12:00:00Z'
T2 = '2026-12-29T12:00:00Z'
T3 = '2026-12-30T12:00:00Z'


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(':memory:')

    def tearDown(self):
        self.db.close()

    def load(self, shop, date, suffix=''):
        return import_snapshot(self.db, shop, date, (FIXTURES/f'{shop}{suffix}.html').read_bytes())

    def test_baseline_and_duplicate(self):
        self.assertEqual(self.load('byte-shop', T1)['accepted'], 2)
        self.assertEqual(self.load('byte-shop', T1)['status'], 'skipped')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM rejections').fetchone()[0], 1)
        rows = {r['product_id']:r for r in latest_changes(self.db)}
        self.assertEqual(rows['B-100']['listing_status'], 'baseline')
        self.assertEqual(rows['B-300']['listing_status'], 'unknown')
        with self.assertRaises(ValueError):
            self.load('byte-shop', T1, '-latest')

    def test_changes_and_late_import(self):
        self.load('byte-shop', T2, '-latest'); self.load('byte-shop', T1)
        self.load('gear-shop', T1); self.load('gear-shop', T2, '-latest')
        self.load('pc-shop', T1); self.load('pc-shop', T2, '-latest')
        rows = {r['product_id']:r for r in latest_changes(self.db)}
        self.assertEqual(rows['B-100']['price_change'], '-10.00')
        self.assertEqual(rows['B-100']['price_change_pct'], '-5.59')
        self.assertEqual(rows['B-200']['stock_change'], 'in_stock -> out_of_stock')
        self.assertEqual(rows['B-400']['listing_status'], 'new')
        self.assertEqual(rows['G-100']['listing_status'], 'missing')
        self.assertEqual(rows['P-100']['listing_status'], 'unknown')
        self.assertEqual(rows['P-200']['stock_change'], 'out_of_stock -> in_stock')
        self.assertEqual(rows['P-200']['price_change'], '')
        self.load('gear-shop', T3)
        rows = {r['product_id']:r for r in latest_changes(self.db)}
        self.assertEqual(rows['G-100']['listing_status'], 'returned')

    def test_export_is_repeatable(self):
        for shop in ('byte-shop','gear-shop','pc-shop'):
            self.load(shop,T1); self.load(shop,T2,'-latest')
        with TemporaryDirectory() as folder:
            export_reports(self.db, folder)
            data = (Path(folder)/'price_changes.csv').read_bytes()
            self.assertIn(b'B-100', data)
            self.assertTrue((Path(folder)/'rejected_records.csv').is_file())
            for shop in ('byte-shop','gear-shop','pc-shop'):
                self.load(shop,T1); self.load(shop,T2,'-latest')
            export_reports(self.db,folder)
            self.assertEqual(data, (Path(folder)/'price_changes.csv').read_bytes())

    def test_invalid_page_not_imported(self):
        with self.assertRaises(ValueError):
            import_snapshot(self.db, 'byte-shop', T1, b'<html></html>')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],0)

    def test_compare_after_rejected_snapshot(self):
        self.load('byte-shop',T1)
        valid = (FIXTURES/'byte-shop-latest.html').read_bytes()
        import_snapshot(self.db,'byte-shop',T2,valid.replace(b'169,00',b'N/A'))
        import_snapshot(self.db,'byte-shop',T3,valid)
        row = next(r for r in latest_changes(self.db) if r['product_id']=='B-100')
        self.assertEqual(row['price_change'],'-10.00')
        self.assertEqual(row['comparison_at'],'2026-12-28T12:00:00.000000Z')


if __name__ == '__main__': unittest.main()

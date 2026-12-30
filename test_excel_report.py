import csv
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook
from excel_report import excel_text, write_excel
from monitor import FIELDS, REJECT_FIELDS, connect, export_reports, import_snapshot, write_csv
from test_monitor import FIXTURES, T1, T2


class ExcelReportTests(unittest.TestCase):
    def test_fixture_workbook_matches_csv(self):
        db = connect(':memory:')
        try:
            for shop in ('byte-shop', 'gear-shop', 'pc-shop'):
                import_snapshot(db, shop, T1, (FIXTURES/f'{shop}.html').read_bytes())
                import_snapshot(db, shop, T2, (FIXTURES/f'{shop}-latest.html').read_bytes())
            with TemporaryDirectory() as folder:
                root = Path(folder)
                count = export_reports(db, root)
                wb = load_workbook(root/'price_report.xlsx')
                try:
                    self.assertEqual(wb.sheetnames, ['Price changes', 'Rejected records'])
                    sheet = wb['Price changes']
                    self.assertEqual(sheet.freeze_panes, 'A2')
                    self.assertEqual(sheet.max_row, count+1)
                    rows = list(sheet.values)
                    self.assertEqual(list(rows[0]), FIELDS)
                    with (root/'price_changes.csv').open(encoding='utf-8-sig', newline='') as stream:
                        csv_rows = list(csv.DictReader(stream, delimiter=';'))
                    self.assertEqual(count, len(csv_rows))
                    for expected, actual in zip(csv_rows, rows[1:]):
                        for key, value in zip(FIELDS, actual):
                            if expected[key] == '':
                                self.assertIsNone(value)
                            elif key == 'price_change_pct':
                                self.assertAlmostEqual(value, float(expected[key])/100)
                            elif key in ('price','previous_price','price_change'):
                                self.assertAlmostEqual(value, float(expected[key]))
                            else:
                                self.assertEqual(value, expected[key])
                    self.assertEqual(wb['Rejected records'].max_row, 3)
                    b100 = next(row for row in sheet.iter_rows(min_row=2) if row[1].value == 'B-100')
                    self.assertEqual(b100[4].value, 169)
                    self.assertEqual(b100[9].value, -10)
                    self.assertEqual(b100[10].number_format, '0.00%')
                    self.assertAlmostEqual(b100[10].value, -0.0559)
                finally:
                    wb.close()
        finally:
            db.close()

    def test_untrusted_text_and_blank_prices(self):
        row = dict.fromkeys(FIELDS, '')
        row.update(shop='byte-shop', product_id='001234567890123456789', name='=1+1', price_change='-2.00', price_change_pct='-5.00')
        reject = dict.fromkeys(REJECT_FIELDS, '')
        reject.update(product_id='@SUM(1,2)', raw_text='\x01'+'a'*40000)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'report.xlsx'
            write_excel(path, [row], FIELDS, [reject], REJECT_FIELDS)
            wb = load_workbook(path)
            try:
                sheet = wb['Price changes']
                self.assertEqual(sheet['B2'].value, row['product_id'])
                self.assertEqual(sheet['B2'].data_type, 's')
                self.assertEqual(sheet['C2'].value, '=1+1')
                self.assertEqual(sheet['C2'].data_type, 's')
                self.assertIsNone(sheet['E2'].value)
                self.assertEqual(sheet['J2'].value, -2)
                self.assertEqual(sheet['K2'].value, -0.05)
                raw = wb['Rejected records']['E2'].value
                self.assertTrue(raw.endswith('[truncated; see CSV]'))
                self.assertNotIn('\x01', raw)
                self.assertLessEqual(len(excel_text('😀'*40000).encode('utf-16-le')), 65534)
                self.assertFalse(any(c.data_type == 'f' for ws in wb for cells in ws for c in cells))
            finally:
                wb.close()

    def test_csv_formula_prefix_and_numeric_change(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'report.csv'
            write_csv(path, [{'product_id': '  =1+1', 'name': '\t@SUM(1)', 'price_change': '-2.00'}], ['product_id','name','price_change'])
            with path.open(encoding='utf-8-sig', newline='') as stream:
                row = next(csv.DictReader(stream, delimiter=';'))
            self.assertEqual(row, {'product_id': "'  =1+1", 'name': "'\t@SUM(1)", 'price_change':'-2.00'})

    def test_demo_ignores_environment_database_without_opt_in(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            other = root/'other.db'
            env = dict(os.environ, DATABASE_URL=str(other))
            result = subprocess.run([sys.executable, '-B', str(FIXTURES.parent/'monitor.py'), 'demo'], cwd=root, env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertFalse(other.exists())
            self.assertTrue((root/'output'/'demo.db').exists())
            self.assertTrue((root/'output'/'price_report.xlsx').exists())


if __name__ == '__main__': unittest.main()

import copy
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from monitor import connect
from open_prices import (DEFAULT_BARCODE, collect, export_reports, ingest,
                         latest_observations, observations, query_url)


class OpenPricesTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.sample = json.loads((Path(__file__).parent / "fixtures/open-prices-sample.json").read_text(
            encoding="utf-8"))["items"]

    def tearDown(self):
        self.db.close()

    def load(self, records):
        return ingest(self.db, records, DEFAULT_BARCODE, "FR", "2026-01-01", "2026-12-30")

    def rows(self):
        return observations(self.db, DEFAULT_BARCODE, "FR", "2026-01-01")

    def test_real_sample_idempotent_and_isolated(self):
        self.assertEqual(self.load(self.sample), {"accepted": 17, "skipped": 1, "rejected": 0})
        self.load(self.sample)
        rows = self.rows()
        self.assertEqual(len(rows), 17)
        self.assertEqual(len({r["location_id"] for r in rows}), 9)
        self.assertEqual(len(latest_observations(rows)), 10)
        self.assertTrue(all(r["stock_status"] == "unknown" for r in rows))
        self.assertNotIn(229229, {r["source_id"] for r in rows})
        self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM observations").fetchone()["n"], 0)

    def test_comparison_discount_and_ambiguity(self):
        self.load(self.sample)
        rows = {r["source_id"]: r for r in self.rows()}
        self.assertEqual(rows[205651]["price"], "2.709")
        self.assertEqual(rows[205651]["price_change"], "-0.651")
        self.assertEqual(rows[219523]["comparison_status"], "baseline")  # not compared with discount
        self.assertEqual(rows[263747]["price_change"], "-0.230")
        for key in (217247, 217670):
            self.assertEqual(rows[key]["comparison_status"], "ambiguous_price")
            self.assertEqual(rows[key]["price_change"], "")

    def test_source_correction_and_duplicate_tombstone(self):
        raw = copy.deepcopy(self.sample[0])
        self.load([raw])
        revised = dict(raw, price="3.25", updated="2026-12-29T10:00:00Z")
        self.load([revised])
        self.load([raw])
        self.assertEqual(self.rows()[0]["price"], "3.250")
        self.load([dict(revised, duplicate_of=123, updated="2026-12-30T10:00:00Z")])
        self.load([raw])
        self.assertEqual(self.rows(), [])

    def test_mismatch_and_precision_no_partial_import(self):
        for bad in (dict(self.sample[1], currency="USD"),
                    dict(self.sample[1], product_code="12345678", duplicate_of=123)):
            with self.assertRaises(ValueError):
                self.load([self.sample[0], bad])
            self.assertFalse(self.rows())

    def test_bad_rows_are_audited_and_valid_rows_continue(self):
        result = self.load([self.sample[0], dict(self.sample[1], price="1.0001"),
                            dict(self.sample[2], location=None)])
        self.assertEqual(result, {"accepted": 1, "skipped": 0, "rejected": 2})
        self.assertEqual(len(self.rows()), 1)
        reasons = {r["reason"] for r in self.db.execute("SELECT reason FROM open_price_rejections")}
        self.assertEqual(reasons, {"Unsupported price precision or value", "Malformed or incomplete observation"})
        self.load([dict(self.sample[1], price="1.0001")])
        self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM open_price_rejections").fetchone()["n"], 2)

    def test_local_date_tolerance(self):
        self.assertEqual(self.load([dict(self.sample[0], date="2026-12-31")])["accepted"], 1)
        self.assertEqual(self.load([dict(self.sample[1], date="2027-01-01")])["rejected"], 1)

    def test_invalid_newer_version_hides_stale_price(self):
        raw = self.sample[0]
        self.load([raw])
        self.load([dict(raw, price="1.0001", updated="2026-12-29T08:00:00Z")])
        self.assertEqual(self.rows(), [])
        self.load([raw])
        self.assertEqual(self.rows(), [])
        self.load([dict(raw, price=3.25, updated="2026-12-30T08:00:00Z")])
        self.assertEqual(self.rows()[0]["price"], "3.250")

    def test_invalid_unicode_does_not_break_batch(self):
        result = self.load([self.sample[0], dict(self.sample[1], product_name="\ud800")])
        self.assertEqual(result, {"accepted":1,"skipped":0,"rejected":1})

    def test_real_api_shape(self):
        raw = dict(self.sample[0], price=3.495, product={"product_name":"Nutella"})
        raw["location"] = dict(raw["location"], osm_brand="Verified brand")
        self.assertEqual(self.load([raw])["accepted"], 1)
        self.assertEqual(self.rows()[0]["price"], "3.495")
        self.assertEqual(self.rows()[0]["shop"], "Verified brand")

    def test_pagination_success_and_pause(self):
        calls = []
        pauses = []
        def fake(url, contact):
            calls.append(url)
            page = len(calls)
            return dict(total=2, pages=2, page=page, size=100, items=[self.sample[page-1]])
        result = collect(DEFAULT_BARCODE, "FR", "2026-01-01", "unused", fake, pauses.append)
        self.assertEqual(len(result), 2)
        self.assertIn("page=2", calls[1])
        self.assertEqual(pauses, [0.65])

    def test_incomplete_pagination_fails(self):
        def fake(url, contact):
            return dict(total=2, pages=1, page=1, size=100, items=[self.sample[0]])
        with self.assertRaises(ValueError):
            collect(DEFAULT_BARCODE, "FR", "2026-01-01", "unused", fake)
        with self.assertRaises(ValueError):
            query_url("not-barcode", "FR", "2026-01-01")

    def test_reports(self):
        from openpyxl import load_workbook
        self.load(self.sample)
        with TemporaryDirectory() as folder:
            export_reports(self.db, DEFAULT_BARCODE, "FR", "2026-01-01", folder)
            with (Path(folder) / "observations.csv").open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file, delimiter=";"))
            self.assertEqual(len(rows), 17)
            self.assertEqual(next(r for r in rows if r["source_id"] == "205651")["price_change"], "-0.651")
            wb = load_workbook(Path(folder) / "open_prices.xlsx")
            try:
                self.assertEqual(wb.sheetnames, ["Observed prices", "Latest per location"])
                self.assertEqual(wb["Observed prices"].max_row, 18)
                self.assertEqual(wb["Latest per location"].max_row, 11)
                self.assertFalse(any(c.data_type == "f" for ws in wb for row in ws for c in row))
                self.assertEqual(wb["Observed prices"]["I2"].number_format, "0.00#")
            finally:
                wb.close()


if __name__ == "__main__":
    unittest.main()

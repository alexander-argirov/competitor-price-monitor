from datetime import datetime, timedelta, timezone
import unittest
from monitor import connect
from open_prices import RateLimited, validate_contact
from open_prices_daily import due_slot, run_slot, run_cycle

class DailyTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.slot = datetime(2026, 12, 30, 8, tzinfo=timezone.utc)

    def tearDown(self):
        self.db.close()

    def test_due_slot(self):
        self.assertIsNone(due_slot(self.slot.replace(hour=7)))
        self.assertEqual(due_slot(self.slot.replace(hour=19)), self.slot)

    def test_once_per_day(self):
        calls = []
        def fetch(*args):
            calls.append(args)
            return []
        def export(*args):
            return {"observations": 0}
        result = run_slot(self.db, self.slot, "contact", fetch, export)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(run_slot(self.db, self.slot, "contact", fetch, export)["status"], "already_attempted")
        self.assertEqual(len(calls), 1)

    def test_failure_is_not_retried_same_day(self):
        def fail(*args):
            raise RuntimeError("Rate limited")
        self.assertEqual(run_slot(self.db, self.slot, "contact", fail)["status"], "failed")
        self.assertEqual(run_slot(self.db, self.slot, "contact", fail)["status"], "already_attempted")

    def test_database_failure_recovers_without_second_fetch(self):
        calls = []
        class NoClose:
            def __getattr__(inner, name):
                return getattr(self.db, name)
            def __enter__(inner):
                return self.db.__enter__()
            def __exit__(inner, *args):
                return self.db.__exit__(*args)
            def close(inner):
                pass
        tries = []
        def connector(target):
            tries.append(target)
            if len(tries) == 1:
                raise OSError("Temporary DB outage")
            return NoClose()
        def fetch(*args):
            calls.append(args)
            return []
        def runner(db, slot, contact):
            return run_slot(db, slot, contact, fetch, lambda *args: {}, now=self.slot)
        day, result = run_cycle("db", "contact", self.slot, None, connector, runner)
        self.assertIsNone(day)
        self.assertEqual(result["status"], "database_error")
        day, result = run_cycle("db", "contact", self.slot, day, connector, runner)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(run_cycle("db", "contact", self.slot, day, connector, runner), (day, None))
        self.assertEqual(len(calls), 1)

    def test_long_retry_after_defers_future_slot(self):
        def fail(*args):
            raise RateLimited("172800", self.slot)
        result = run_slot(self.db, self.slot, "contact", fail, now=self.slot)
        self.assertEqual(result["status"], "rate_limited")
        tomorrow = self.slot + timedelta(days=1)
        result = run_slot(self.db, tomorrow, "contact", fail, now=tomorrow)
        self.assertEqual(result["status"], "deferred")
        self.assertEqual(self.db.execute("SELECT COUNT(*) AS n FROM open_price_daily_runs").fetchone()["n"], 1)
        self.assertEqual(RateLimited(None, self.slot).until, tomorrow)
        self.assertEqual(RateLimited("Thu, 31 Dec 2026 08:00:00 GMT", self.slot).until, tomorrow)

    def test_contact_validation(self):
        validate_contact("contact@example.org")
        for bad in ("", "user@example.org\n", "тест@example.org", "user@@example.org"):
            with self.assertRaises(ValueError):
                validate_contact(bad)

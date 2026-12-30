"""Opt-in daily Open Prices refresh; claims each UTC day persistently."""
from datetime import datetime, timedelta, timezone
import json
import os
import time
from monitor import connect
from open_prices import DEFAULT_BARCODE, RateLimited, collect, ingest, export_reports, validate_contact


def due_slot(now):
    slot = now.replace(hour=8, minute=0, second=0, microsecond=0)
    return slot if now >= slot else None


def run_slot(db, slot, contact, fetch=collect, export=export_reports, now=None):
    """Commit a claim before network access. No retry on failure or restart."""
    stamp = slot.date().isoformat()
    now = now or datetime.now(timezone.utc)
    with db:
        last_limit = db.execute(
            "SELECT detail FROM open_price_daily_runs WHERE status=? ORDER BY slot DESC LIMIT 1",
            ("rate_limited",)).fetchone()
        if last_limit:
            until = datetime.fromisoformat(json.loads(last_limit["detail"])["retry_after"])
            if now < until:
                return {"status": "deferred", "slot": stamp, "retry_after": until.isoformat()}
        claimed = db.execute(
            "INSERT INTO open_price_daily_runs VALUES (?,?,?) ON CONFLICT(slot) DO NOTHING RETURNING slot",
            (stamp, "running", "")).fetchone()
    if not claimed:
        return {"status": "already_attempted", "slot": stamp}
    try:
        # Refetch a bounded rolling year to incorporate historical source corrections.
        since = (slot.date() - timedelta(days=365)).isoformat()
        items = fetch(DEFAULT_BARCODE, "FR", since, contact)
        retrieved = datetime.now(timezone.utc).date().isoformat()
        result = ingest(db, items, DEFAULT_BARCODE, "FR", since, retrieved)
        report = export(db, DEFAULT_BARCODE, "FR", since, "output/open-prices-scheduled")
        status = "completed_with_rejections" if result["rejected"] else "completed"
        detail = {"import": result, "report": report}
    except RateLimited as exc:
        status, detail = "rate_limited", {"retry_after": exc.until.isoformat()}
    except Exception as exc:
        # Rate-limited and other failures are not retried until the next UTC day.
        status, detail = "failed", {"error": type(exc).__name__}
    with db:
        db.execute("UPDATE open_price_daily_runs SET status=?,detail=? WHERE slot=?",
                   (status, json.dumps(detail), stamp))
    return {"status": status, "slot": stamp, **detail}


def run_cycle(target, contact, now, last_day, connector=connect, runner=run_slot):
    slot = due_slot(now)
    if slot is None or slot.date() == last_day:
        return last_day, None
    db = None
    try:
        db = connector(target)
        result = runner(db, slot, contact)
        if result["status"] != "deferred":
            last_day = slot.date()
        return last_day, result
    except Exception as exc:
        return last_day, {"status": "database_error", "error": type(exc).__name__}
    finally:
        if db is not None:
            db.close()


def main():
    contact = os.environ.get("OPEN_PRICES_CONTACT", "")
    try:
        validate_contact(contact)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    target = os.environ.get("DATABASE_URL")
    if not target:
        raise SystemExit("DATABASE_URL is required.")
    last_day = None
    while True:
        now = datetime.now(timezone.utc)
        last_day, result = run_cycle(target, contact, now, last_day)
        if result:
            print(json.dumps(result), flush=True)
        # Re-evaluate the wall clock after sleep and recover from transient DB failures.
        time.sleep(300)


if __name__ == "__main__":
    main()

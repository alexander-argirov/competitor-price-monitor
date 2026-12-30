"""Open Prices public, dated observations. Never infer current price or stock."""
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from monitor import canonical_time, connect

BASE = "https://prices.openfoodfacts.org/api/v1/prices"
ATTRIBUTION = "Open Prices / Open Food Facts (ODbL); location data: OpenStreetMap contributors (ODbL)"
DEFAULT_BARCODE = "3017620422003"
FIELDS = ["source_id", "product_code", "name", "shop", "location_id", "city",
          "country", "observed_date", "price", "currency", "price_basis",
          "discounted", "stock_status", "comparison_date", "previous_price", "price_change",
          "comparison_status", "source_updated", "retrieved_on", "source"]


def query_url(barcode, country, since, page=1, size=100):
    if not re.fullmatch(r"[0-9]{8,14}", barcode):
        raise ValueError("Expected an 8-14 digit barcode")
    if not re.fullmatch(r"[A-Z]{2}", country):
        raise ValueError("Expected a two-letter uppercase country code")
    if date.fromisoformat(since).isoformat() != since:
        raise ValueError("Expected YYYY-MM-DD")
    return BASE + "?" + urlencode(dict(currency="EUR", type="PRODUCT",
        location__osm_address_country_code=country, product_code=barcode,
        date__gte=since, page=page, size=size))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def validate_contact(contact):
    if not re.fullmatch(r"[!-~]+@[!-~]+\.[!-~]+", contact) or not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", contact):
        raise ValueError("Set OPEN_PRICES_CONTACT to a contact email for the API User-Agent")


class RateLimited(RuntimeError):
    def __init__(self, header, now=None):
        now = now or datetime.now(timezone.utc)
        try:
            if header and header.isascii() and header.isdigit():
                until = now + timedelta(seconds=int(header))
            else:
                until = parsedate_to_datetime(header)
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError, OverflowError):
            until = now + timedelta(days=1)
        self.until = max(now, until.astimezone(timezone.utc))
        super().__init__("Rate limited; stopped. Do not retry before " + self.until.isoformat())


def read_page(url, contact):
    validate_contact(contact)
    request = Request(url, headers={"User-Agent": f"CompetitorPriceMonitor/1.1 ({contact})",
                                    "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            data = response.read(8_000_001)
    except HTTPError as exc:
        if exc.code == 429:
            raise RateLimited(exc.headers.get("Retry-After")) from exc
        raise
    if len(data) > 8_000_000:
        raise ValueError("Response exceeds size limit")
    return json.loads(data, parse_float=Decimal)


def collect(barcode, country, since, contact, fetch=read_page, pause=time.sleep):
    """Fetch complete bounded result before writing; no partial pagination."""
    items = []
    expected = None
    for page in range(1, 21):
        result = fetch(query_url(barcode, country, since, page), contact)
        total, pages = result["total"], result["pages"]
        if (type(total) is not int or type(pages) is not int or total < 0
                or not 0 <= pages <= 20 or result["page"] != page
                or result["size"] != 100 or not isinstance(result["items"], list)):
            raise ValueError("Unexpected pagination or result too large; narrow date range")
        if expected is None:
            expected = (total, pages)
        if expected != (total, pages):
            raise ValueError("Result changed during pagination; rerun")
        items.extend(result["items"])
        if page >= pages:
            if len(items) != total or len({r["id"] for r in items}) != total:
                raise ValueError("Incomplete or overlapping pages; rerun")
            return items
        pause(0.65)
    raise ValueError("Pagination limit reached")


def positive_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Invalid source or location ID")
    return value


def short_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or "\x00" in value:
        raise ValueError("Missing or invalid text")
    value.encode("utf-8")
    return value.strip()

class QueryMismatch(ValueError):
    """A row contradicts the request; reject the whole batch."""


def normalize(raw, barcode, country, since, retrieved_on):
    loc = raw["location"]
    for key, expected in (("product_code", barcode), ("currency", "EUR"), ("type", "PRODUCT")):
        if raw[key] != expected:
            raise QueryMismatch("Source row does not match query")
    if loc["osm_address_country_code"] != country:
        raise QueryMismatch("Source country does not match query")
    observed = date.fromisoformat(raw["date"])
    if observed < date.fromisoformat(since):
        raise QueryMismatch("Observation predates requested range")
    if observed > date.fromisoformat(retrieved_on) + timedelta(days=1):
        raise ValueError("Observation more than one day in the future")
    # Keep duplicate and unsupported records out of the report.
    if raw.get("duplicate_of") is not None or raw["price_per"] not in (None, "UNIT"):
        canonical_time(raw["updated"])
        return None
    amount = Decimal(str(raw["price"]))
    if not amount.is_finite() or not 0 < amount <= 1_000_000 or amount * 1000 != int(amount * 1000):
        raise ValueError("Unsupported price precision or value")
    if type(raw["price_is_discounted"]) is not bool:
        raise ValueError("Unknown discount indicator")
    return (positive_id(raw["id"]), barcode,
            short_text((raw.get("product") or {}).get("product_name") or raw.get("product_name")),
            short_text(loc.get("osm_brand") or loc.get("osm_name")),
            positive_id(raw["location_id"]), short_text(loc.get("osm_address_city") or "Unknown"),
            country, observed.isoformat(), int(amount * 1000), "EUR",
            raw["price_per"] or "unspecified", int(raw["price_is_discounted"]),
            canonical_time(raw["updated"]), retrieved_on)


def ingest(db, items, barcode, country, since, retrieved_on):
    rows = []
    exclusions, rejections = [], []
    skipped = 0
    seen = set()
    for raw in items:
        source_id = positive_id(raw["id"])
        if source_id in seen:
            raise ValueError("Repeated source ID in import")
        seen.add(source_id)
        try:
            row = normalize(raw, barcode, country, since, retrieved_on)
        except QueryMismatch:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation, OverflowError) as exc:
            # Preserve stable ID and a fixed diagnostic only; never retain remote raw payloads.
            reason = str(exc) if type(exc) is ValueError and str(exc) in (
                "Observation more than one day in the future", "Unsupported price precision or value",
                "Unknown discount indicator", "Missing or invalid text", "Invalid source or location ID"
            ) else "Malformed or incomplete observation"
            rejections.append((source_id, barcode, country, retrieved_on, reason))
            # A newer invalid version must not silently leave a stale price visible.
            try:
                exclusions.append((source_id, canonical_time(raw["updated"])))
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                pass
            continue
        if row is None:
            exclusions.append((source_id, canonical_time(raw["updated"])))
            skipped += 1
        else:
            rows.append(row)
    # A source update can correct a historical value. Preserve newer versions.
    with db:
        db.executemany("""INSERT INTO open_price_observations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source_id) DO UPDATE SET product_code=excluded.product_code,
            name=excluded.name,shop=excluded.shop,location_id=excluded.location_id,
            city=excluded.city,country=excluded.country,observed_date=excluded.observed_date,
            price_mills=excluded.price_mills,currency=excluded.currency,
            price_basis=excluded.price_basis,discounted=excluded.discounted,
            source_updated=excluded.source_updated,retrieved_on=excluded.retrieved_on
            WHERE excluded.source_updated > open_price_observations.source_updated""", rows)
        # A previously accepted observation may subsequently be marked duplicate or
        # change to an unsupported pricing basis. Do not retain it in comparisons.
        for excluded in exclusions:
            db.execute("""INSERT INTO open_price_exclusions VALUES (?,?)
                           ON CONFLICT(source_id) DO UPDATE SET source_updated=excluded.source_updated
                           WHERE excluded.source_updated > open_price_exclusions.source_updated""",
                           excluded)
        db.executemany("""INSERT INTO open_price_rejections VALUES (?,?,?,?,?)
                       ON CONFLICT DO NOTHING""", rejections)
    return {"accepted": len(rows), "skipped": skipped, "rejected": len(rejections)}


def observations(db, barcode, country, since):
    query = """SELECT * FROM open_price_observations WHERE product_code=? AND country=?
               AND observed_date>=? AND NOT EXISTS (
                   SELECT 1 FROM open_price_exclusions e WHERE e.source_id=open_price_observations.source_id
                   AND e.source_updated>=open_price_observations.source_updated)
               ORDER BY observed_date DESC,source_id DESC"""
    items = []
    for record in db.execute(query, (barcode, country, since)):
        row = dict(record)
        row["price"] = f'{Decimal(row.pop("price_mills")) / 1000:.3f}'
        row["discounted"] = bool(row["discounted"])
        row["stock_status"] = "unknown"
        row["source"] = ATTRIBUTION
        items.append(row)
    annotate_changes(items)
    return items


def annotate_changes(rows):
    """Compare only consecutive observed days at the same store and discount basis."""
    groups = {}
    for row in rows:
        key = tuple(row[k] for k in ("product_code", "country", "location_id", "price_basis", "discounted"))
        groups.setdefault(key, {}).setdefault(row["observed_date"], []).append(row)
    for dates in groups.values():
        previous = None
        previous_day = ""
        for day, daily in sorted(dates.items()):
            prices = {r["price"] for r in daily}
            current = next(iter(prices)) if len(prices) == 1 else None
            for row in daily:
                row.update(comparison_date="", previous_price="", price_change="", comparison_status="baseline")
                if current is None or (previous_day and previous is None):
                    row["comparison_status"] = "ambiguous_price"
                elif previous is not None:
                    row.update(comparison_date=previous_day, previous_price=previous,
                               price_change=f"{Decimal(current)-Decimal(previous):.3f}",
                               comparison_status="compared")
            previous, previous_day = current, day


def latest_observations(rows):
    """All observations from latest date per physical store and pricing basis.

    Same-date conflicting prices are retained, not arbitrarily ranked.
    """
    latest = {}
    for row in rows:
        key = (row["product_code"], row["country"], row["location_id"], row["price_basis"])
        latest[key] = max(row["observed_date"], latest.get(key, ""))
    return [dict(row) for row in rows if row["observed_date"] == latest[
        (row["product_code"], row["country"], row["location_id"], row["price_basis"])]]


def csv_text(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_reports(db, barcode, country, since, directory):
    from excel_report import write_excel
    rows = observations(db, barcode, country, since)
    latest = latest_observations(rows)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for filename, records in (("observations.csv", rows), ("latest_observations.csv", latest)):
        with (directory / filename).open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, FIELDS, delimiter=";", quoting=csv.QUOTE_ALL)
            writer.writeheader()
            writer.writerows({k: v if k in ("price", "previous_price", "price_change") else csv_text(v)
                              for k, v in row.items()} for row in records)
    write_excel(directory / "open_prices.xlsx", rows, FIELDS, latest, FIELDS,
                sheet_titles=("Observed prices", "Latest per location"), price_format="0.00#")
    rejects = [dict(r) for r in db.execute(
        "SELECT * FROM open_price_rejections WHERE product_code=? AND country=? ORDER BY retrieved_on DESC,source_id",
        (barcode, country))]
    with (directory / "rejected_observations.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, ["source_id","product_code","country","retrieved_on","reason"],
                                delimiter=";", quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rejects)
    (directory / "SOURCE.txt").write_text(
        ATTRIBUTION + "\nhttps://prices.openfoodfacts.org/\nhttps://www.openstreetmap.org/copyright\n"
        + query_url(barcode, country, since) + "\n"
        + "Historical observations, not current offers or stock. Unspecified price basis and discounts are distinct.\n",
        encoding="utf-8")
    return {"observations": len(rows), "locations": len({r["location_id"] for r in rows}),
            "latest_rows": len(latest)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["sample", "collect", "export"])
    parser.add_argument("--barcode", default=DEFAULT_BARCODE)
    parser.add_argument("--country", default="FR")
    parser.add_argument("--since", default="2026-01-01")
    parser.add_argument("--db")
    parser.add_argument("--output")
    parser.add_argument("--use-configured-db", action="store_true")
    args = parser.parse_args()
    query_url(args.barcode, args.country, args.since)
    if args.use_configured_db and (args.db or not os.environ.get("DATABASE_URL")):
        parser.error("--use-configured-db requires DATABASE_URL and cannot be combined with --db")
    if args.command == "sample" and (args.use_configured_db or args.db):
        parser.error("sample imports only into its isolated default SQLite database")
    default_dir = "output/open-prices-sample" if args.command == "sample" else "output/open-prices"
    args.db = args.db or default_dir + "/observations.db"
    args.output = args.output or default_dir
    if args.command == "sample":
        sample = json.loads((Path(__file__).parent / "fixtures/open-prices-sample.json").read_text(
            encoding="utf-8"), parse_float=Decimal)
        if (args.barcode, args.country, args.since) != (DEFAULT_BARCODE, "FR", "2026-01-01"):
            parser.error("sample uses the default barcode, country and date")
        items, retrieved = sample["items"], sample["retrieved_on"]
    elif args.command == "collect":
        items = collect(args.barcode, args.country, args.since, os.environ.get("OPEN_PRICES_CONTACT", ""))
        retrieved = datetime.now(timezone.utc).date().isoformat()
    else:
        items = None
    target = os.environ["DATABASE_URL"] if args.use_configured_db else args.db
    if not target.startswith(("postgresql://", "postgres://")):
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    db = connect(target)
    try:
        if items is not None:
            print(json.dumps(ingest(db, items, args.barcode, args.country, args.since, retrieved)))
        print(json.dumps(export_reports(db, args.barcode, args.country, args.since, args.output)))
    finally:
        db.close()


if __name__ == "__main__":
    main()

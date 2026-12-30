"""Offline HTML parser for the three fictional shop fixtures."""

from dataclasses import dataclass
from decimal import Decimal
from html.parser import HTMLParser
import re


# Each shop declares its price formatting; ambiguous input is rejected.
FORMATS = {"byte-shop": (",", "."), "gear-shop": (".", ","), "pc-shop": (",", " "), "jar-computers": (".", ",")}
MAX_PRICE_CENTS = 100_000_000  # EUR 1 million; portfolio fixture limit


@dataclass(frozen=True)
class Product:
    shop: str
    product_id: str
    name: str
    price_cents: int | None
    currency: str
    stock_status: str


class ProductHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.closed_html = False

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "article" and any(key == "class" and "product" in (value or "").split() for key, value in attrs):
            repeated = {key for key, _ in attrs if sum(k == key for k, _ in attrs) > 1}
            self.rows.append((data, self.get_starttag_text(), repeated))

    def handle_endtag(self, tag):
        if tag == "html":
            self.closed_html = True


def parse_price(raw: str, shop: str) -> int:
    decimal, grouping = FORMATS[shop]
    raw = raw.strip().replace("\u00a0", " ").replace("\u202f", " ")
    d, g = re.escape(decimal), re.escape(grouping)
    pattern = rf"(?:0|[1-9][0-9]*|[1-9][0-9]{{0,2}}(?:{g}[0-9]{{3}})+)(?:{d}[0-9]{{2}})?"
    if not re.fullmatch(pattern, raw):
        raise ValueError("Invalid price format")
    normalized = raw.replace(grouping, "").replace(decimal, ".")
    if len(normalized.split(".")[0]) > 7:
        raise ValueError("Price exceeds supported maximum")
    amount = Decimal(normalized)
    if amount <= 0:
        raise ValueError("Price must be positive")
    cents = int(amount * 100)
    if cents > MAX_PRICE_CENTS:
        raise ValueError("Price exceeds supported maximum")
    return cents


def parse_products(html: str, shop: str) -> tuple[list[Product], list[dict]]:
    if shop not in FORMATS:
        raise ValueError("Unknown shop")
    parser = ProductHTMLParser()
    parser.feed(html)
    parser.close()
    if not parser.closed_html:
        raise ValueError("Incomplete HTML document")
    if not parser.rows:
        raise ValueError("Page contains no product elements")

    grouped = {}
    rejected = []
    for row, raw, repeated_attributes in parser.rows:
        product_id = (row.get("data-id") or "").strip()
        try:
            if repeated_attributes:
                # The ID itself might be duplicated; do not claim a reliable ID.
                if "data-id" in repeated_attributes:
                    product_id = ""
                raise ValueError("Repeated HTML attribute")
            name = " ".join((row.get("data-name") or "").split())
            currency = (row.get("data-currency") or "").strip()
            stock = (row.get("data-stock") or "").strip()
            price = (row.get("data-price") or "").strip()
            if not product_id or not name:
                raise ValueError("Missing product ID or name")
            if currency != "EUR":
                raise ValueError("Unsupported or missing currency")
            if stock not in {"in_stock", "out_of_stock"}:
                raise ValueError("Missing or invalid stock status")
            if not price and stock != "out_of_stock":
                raise ValueError("In-stock product requires a price")
            product = Product(shop, product_id, name, parse_price(price, shop) if price else None, currency, stock)
            grouped.setdefault(product_id, []).append((product, None, raw))
        except ValueError as exc:
            if product_id:
                grouped.setdefault(product_id, []).append((None, str(exc), raw))
            else:
                rejected.append({"product_id": None, "reason": str(exc), "raw": raw})
    accepted = []
    for product_id, entries in grouped.items():
        valid = [item[0] for item in entries if item[0] is not None]
        if len(valid) == len(entries) and len(set(valid)) == 1:
            accepted.append(valid[0])
        else:
            for _, reason, raw in entries:
                rejected.append({"product_id": product_id, "reason": reason or "Duplicate ID with invalid or conflicting row", "raw": raw})
    return accepted, rejected

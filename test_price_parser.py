from pathlib import Path
import unittest

from price_parser import Product, parse_price, parse_products


FIXTURES = Path(__file__).parent / "fixtures"
ROW = '<article class="product" data-id="1" data-name="Test" data-price="10,00" data-currency="EUR" data-stock="in_stock"></article>'


def page(*rows):
    return "<html>" + "".join(rows) + "</html>"


class ParserTests(unittest.TestCase):
    def test_formats(self):
        for shop, value in [("byte-shop", "1.299,00"), ("gear-shop", "1,299.00"), ("pc-shop", "1 299,00")]:
            self.assertEqual(parse_price(value, shop), 129900)

    def test_reject_bad_prices(self):
        for value in ("N/A", "0,00", "-5,00", "1,2", "1,299.00", "0.500", "0.500,00", "007,00", "1000001,00", "9" * 32):
            with self.assertRaises(ValueError):
                parse_price(value, "byte-shop")

    def test_fixtures(self):
        counts = {"byte-shop": (2, 1), "gear-shop": (2, 0), "pc-shop": (2, 0)}
        for shop, expected in counts.items():
            products, rejected = parse_products((FIXTURES / f"{shop}.html").read_text(encoding="utf-8"), shop)
            self.assertEqual((len(products), len(rejected)), expected)
        self.assertIsNone(products[-1].price_cents)
        self.assertEqual(products[0], Product("pc-shop", "P-100", "Ryzen 5 7600", 17500, "EUR", "in_stock"))
        self.assertEqual(products[-1], Product("pc-shop", "P-200", "RTX 5060", None, "EUR", "out_of_stock"))

    def test_duplicate_rows(self):
        self.assertEqual(len(parse_products(page(ROW, ROW), "byte-shop")[0]), 1)
        products, rejected = parse_products(page(ROW, ROW, ROW.replace("10,00", "20,00")), "byte-shop")
        self.assertEqual(len(products), 0)
        self.assertEqual(len(rejected), 3)
        self.assertEqual(rejected[0]["raw"], ROW.split("></article>")[0] + ">")

    def test_empty_page(self):
        with self.assertRaises(ValueError):
            parse_products("<html></html>", "byte-shop")

    def test_incomplete_page(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            parse_products("<html>" + ROW + '<article class="product"', "byte-shop")

    def test_validation(self):
        for old, new in [("EUR", "USD"), ("in_stock", "unknown"), ('data-price="10,00"', 'data-price=""'), ('data-id="1"', 'data-id=""'), ('data-name="Test"', 'data-name=""')]:
            with self.subTest(old=old):
                products, rejected = parse_products(page(ROW.replace(old, new)), "byte-shop")
                self.assertEqual(products, [])
                self.assertEqual(len(rejected), 1)
        with self.assertRaisesRegex(ValueError, "Unknown shop"):
            parse_products(page(ROW), "other")

    def test_invalid_duplicate_in_either_order(self):
        invalid = ROW.replace("EUR", "USD")
        for pair in [(ROW, invalid), (invalid, ROW)]:
            products, rejected = parse_products(page(*pair), "byte-shop")
            self.assertEqual(products, [])
            self.assertEqual(len(rejected), 2)

    def test_normalization_and_attribute_duplicates(self):
        self.assertEqual(parse_price("1\u00a0299,00", "pc-shop"), 129900)
        self.assertEqual(len(parse_products(page(ROW.replace("Test", "A B"), ROW.replace("Test", "A  B")), "byte-shop")[0]), 1)
        products, rejected = parse_products(page(ROW.replace('data-price="10,00"', 'data-price="10,00" data-price="99,00"')), "byte-shop")
        self.assertEqual(products, [])
        self.assertEqual(rejected[0]["reason"], "Repeated HTML attribute")

    def test_repeated_attributes_reject_matching_id_and_class(self):
        for invalid in [ROW.replace('data-price="10,00"', 'data-price="10,00" data-price="99,00"'), ROW.replace('class="product"', 'class="product" class="other"')]:
            for pair in [(ROW, invalid), (invalid, ROW)]:
                products, rejected = parse_products(page(*pair), "byte-shop")
                self.assertEqual(products, [])
                self.assertEqual(len(rejected), 2)


if __name__ == "__main__":
    unittest.main()

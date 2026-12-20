"""Импорт CSV/JSON, журнал ошибок и экспорт фрагмента в JSON."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from helpers import main, seed_module, seeded_connection


class ImportExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.conn = seeded_connection(self.root / "integration.db")
        self.data = self.root / "data"
        seed_module.write_source_files(self.data)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_reimport_is_idempotent(self) -> None:
        log = self.root / "import.log"
        first = main_import(self.conn, self.data, log)
        second = main_import(self.conn, self.data, log)
        self.assertEqual(first["issues"], [])
        self.assertEqual(second["issues"], [])
        self.assertEqual(first["customers_total"], second["customers_total"])
        self.assertEqual(first["products_total"], second["products_total"])
        self.assertEqual(first["categories_total"], second["categories_total"])
        self.assertEqual(first["customers_total"], 30)
        self.assertEqual(first["products_total"], 38)

    def test_bad_rows_are_logged_and_good_rows_imported(self) -> None:
        csv_path = self.root / "bad_customers.csv"
        csv_path.write_text(
            "customer_code,full_name,email,region_code,registered_at\n"
            "C901,Тест Один,test901@example.ru,MSK,2025-01-01 10:00:00\n"
            "C902,Плохой Email,bad-email,SPB,2025-01-02 10:00:00\n"
            "C903,Без региона,test903@example.ru,XXX,2025-01-03 10:00:00\n"
            "C901,Дубль,dup@example.ru,MSK,2025-01-04 10:00:00\n",
            encoding="utf-8",
        )
        json_path = self.root / "bad_catalog.json"
        json_path.write_text(
            json.dumps(
                {
                    "categories": [
                        {
                            "code": "TEST",
                            "title": "Тестовая",
                            "items": [
                                {
                                    "sku": "SKU-T-1",
                                    "title": "Плохая цена",
                                    "price_rub": "-5",
                                    "active": True,
                                },
                                {
                                    "sku": "SKU-T-2",
                                    "title": "Хороший товар",
                                    "price_rub": "100.50",
                                    "active": True,
                                },
                            ],
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        log = self.root / "bad.log"
        report = main_import(self.conn, self.data, log, csv_path, json_path)
        self.assertGreaterEqual(len(report["issues"]), 4)
        self.assertTrue(
            self.conn.execute(
                "SELECT 1 FROM customers WHERE external_code = 'C901'"
            ).fetchone()
        )
        text = log.read_text(encoding="utf-8")
        self.assertIn("неверный e-mail", text)
        self.assertIn("регион не найден", text)
        self.assertIn("цена должна быть положительной", text)

    def test_export_roundtrip_preserves_types_links_and_null(self) -> None:
        path = self.root / "export.json"
        main.export_fragment(self.conn, path, limit=4)
        payload = main.read_export(path)
        self.assertEqual(payload["format"], "shop-order-fragment")
        self.assertTrue(payload["orders"])
        self.assertTrue(any(order["payments"] == [] for order in payload["orders"]))
        self.assertTrue(any(order["shipments"] == [] for order in payload["orders"]))
        self.assertTrue(any(order["payments"] for order in payload["orders"]))
        self.assertTrue(any(order["shipments"] for order in payload["orders"]))
        self.assertTrue(any(order["cancelled_at"] is None for order in payload["orders"]))
        for order in payload["orders"]:
            self.assertIsInstance(order["order_id"], int)
            self.assertIsInstance(order["customer"]["region_id"], int)
            self.assertIsInstance(order["totals"]["items_amount"], float)
            self.assertIsInstance(order["totals"]["payments_amount"], float)
            self.assertTrue(
                self.conn.execute(
                    "SELECT 1 FROM orders WHERE id = ?", (order["order_id"],)
                ).fetchone()
            )
            for item in order["items"]:
                self.assertIsInstance(item["quantity"], int)
                self.assertIsInstance(item["unit_price"], float)
                self.assertIsInstance(item["line_amount"], float)
                self.assertTrue(
                    self.conn.execute(
                        "SELECT 1 FROM products WHERE id = ?", (item["product_id"],)
                    ).fetchone()
                )
            for payment in order["payments"]:
                self.assertIsInstance(payment["amount"], float)


def main_import(conn, data_dir, log, csv_path=None, json_path=None):
    """Небольшая обёртка, чтобы тесты не дублировали пути импорта."""
    from import_data import run_import

    return run_import(
        conn,
        csv_path or data_dir / "customers.csv",
        json_path or data_dir / "catalog.json",
        log,
    )


if __name__ == "__main__":
    unittest.main()

"""Ограничения схемы: ключи, ссылки и допустимые значения."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from helpers import seeded_connection


class SchemaConstraintTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = seeded_connection(Path(self.tmp.name) / "schema.db")

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_operational_schema_has_eight_tables(self) -> None:
        tables = {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
        self.assertEqual(
            tables,
            {
                "regions", "categories", "customers", "products", "orders",
                "order_items", "payments", "shipments",
            },
        )

    def test_duplicate_key_is_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO regions (id, code, name) VALUES (99, 'MSK', 'Дубль')"
            )

    def test_invalid_foreign_reference_is_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO customers
                    (external_code, full_name, email, region_id, created_at)
                VALUES ('BAD-REF', 'Тест Тестов', 'bad-ref@example.ru', 999,
                        '2025-01-01 00:00:00')
                """
            )

    def test_invalid_value_is_rejected_by_check(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO products (sku, name, category_id, price, is_active)
                VALUES ('SKU-BAD', 'Отрицательная цена', 1, -10, 1)
                """
            )

    def test_invalid_order_status_is_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO orders
                    (order_no, customer_id, status, created_at, updated_at,
                     cancelled_at)
                VALUES ('ORD-BAD', 1, 'unknown', '2025-01-01 00:00:00',
                        '2025-01-01 00:00:00', NULL)
                """
            )

    def test_delivered_at_requires_delivered_status(self) -> None:
        order_id = self.conn.execute("SELECT id FROM orders LIMIT 1").fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """
                INSERT INTO shipments
                    (order_id, shipped_at, delivered_at, carrier, tracking_no, status)
                VALUES (?, '2025-01-01 00:00:00', '2025-01-02 00:00:00',
                        'Тест', 'TRK-BAD-1', 'in_transit')
                """,
                (order_id,),
            )


if __name__ == "__main__":
    unittest.main()

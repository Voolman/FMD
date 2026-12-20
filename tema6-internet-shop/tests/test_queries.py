"""Выполнение 12 операций и содержательные свойства результатов."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import main, seeded_connection


class QueryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = seeded_connection(Path(self.tmp.name) / "queries.db")

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_all_twelve_queries_execute(self) -> None:
        for number in range(1, 13):
            with self.subTest(query=number):
                params = main.params_for_query(self.conn, number)
                result = main.run_query(self.conn, number, params, commit=False)
                if result.modification:
                    self.assertFalse(result.committed)
                    self.assertGreaterEqual(result.rowcount, 0)
                else:
                    self.assertTrue(result.columns)
                    self.assertEqual(result.rowcount, len(result.rows))

    def test_empty_result_keeps_columns(self) -> None:
        result = main.run_query(
            self.conn, 1, {"min_price": 10**9}, commit=False
        )
        self.assertEqual(result.rows, [])
        self.assertEqual(result.columns, ["sku", "name", "category", "price"])

    def test_left_join_handles_missing_relations_as_null(self) -> None:
        rows = main.run_query(
            self.conn, 5, {"limit": 100}, commit=False
        ).rows
        missing_payment = [r for r in rows if r["payment_state"] == "нет платежа"]
        self.assertTrue(missing_payment)
        self.assertEqual(missing_payment[0]["paid_amount"], 0)
        self.assertEqual(missing_payment[0]["tracking_no"], "—")
        self.assertTrue(any(r["shipment_state"] == "нет отгрузки" for r in rows))

    def test_monthly_cancelled_share_is_a_percentage(self) -> None:
        rows = main.run_query(self.conn, 8, {}, commit=False).rows
        self.assertTrue(rows)
        for row in rows:
            self.assertGreaterEqual(row["cancelled_share_pct"], 0)
            self.assertLessEqual(row["cancelled_share_pct"], 100)


if __name__ == "__main__":
    unittest.main()

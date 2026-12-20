"""Предметная операция оформления заказа и атомарность транзакции."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import main, seeded_connection


class CheckoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = seeded_connection(Path(self.tmp.name) / "checkout.db")

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def _counts(self) -> tuple[int, int, int, int]:
        return tuple(
            self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("orders", "order_items", "payments", "shipments")
        )

    def test_failed_checkout_rolls_back_every_change(self) -> None:
        before = self._counts()
        with self.assertRaises(RuntimeError):
            main.checkout(
                self.conn, 1, [(1, 2), (2, 1)],
                fail=True, now="2025-12-31 10:00:00",
            )
        self.assertEqual(self._counts(), before)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM orders WHERE order_no LIKE 'ORD-WEB-%'"
            ).fetchone()[0],
            0,
        )

    def test_inactive_product_is_rejected(self) -> None:
        product_id = self.conn.execute(
            "SELECT id FROM products WHERE is_active = 0 LIMIT 1"
        ).fetchone()[0]
        before = self._counts()
        with self.assertRaises(ValueError):
            main.checkout(self.conn, 1, [(product_id, 1)], now="2025-12-31 10:00:00")
        self.assertEqual(self._counts(), before)

    def test_checkout_commits_several_changes(self) -> None:
        before = self._counts()
        result = main.checkout(
            self.conn, 1, [(1, 2), (2, 1)],
            ship=True, now="2025-12-31 10:00:00",
        )
        after = self._counts()
        self.assertEqual(after[0], before[0] + 1)
        self.assertEqual(after[1], before[1] + 2)
        self.assertEqual(after[2], before[2] + 1)
        self.assertEqual(after[3], before[3] + 1)

        order = self.conn.execute(
            "SELECT status FROM orders WHERE id = ?", (result["order_id"],)
        ).fetchone()
        self.assertEqual(order["status"], "shipped")
        payment = self.conn.execute(
            "SELECT amount, status FROM payments WHERE order_id = ?",
            (result["order_id"],),
        ).fetchone()
        self.assertEqual(payment["status"], "completed")
        self.assertAlmostEqual(payment["amount"], result["total"], places=2)


if __name__ == "__main__":
    unittest.main()

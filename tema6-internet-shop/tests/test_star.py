"""Аналитическая витрина «звезда»: сверка, доли и отсутствие размножения."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import main, seeded_connection


class StarTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = seeded_connection(Path(self.tmp.name) / "star.db")

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_star_reconciliation_with_operational_tables(self) -> None:
        main.build_star(self.conn)
        report = main.star_reconciliation(self.conn)
        self.assertTrue(report["ok"])
        self.assertEqual(report["fact_count"], report["source_count"])
        self.assertEqual(report["fact_units"], report["source_units"])
        self.assertAlmostEqual(
            float(report["fact_revenue"]), float(report["source_revenue"]), places=2
        )

    def test_three_analytics_queries_have_explicit_denominators(self) -> None:
        main.build_star(self.conn)
        analytics = main.star_analytics(self.conn)
        self.assertTrue(analytics["by_category"])
        self.assertTrue(analytics["by_month"])
        self.assertTrue(analytics["avg_by_region"])
        share_sum = sum(float(r["share_pct"]) for r in analytics["by_category"])
        self.assertAlmostEqual(share_sum, 100.0, delta=0.2)
        for row in analytics["by_month"]:
            self.assertGreaterEqual(row["cancelled_share_pct"], 0)
            self.assertLessEqual(row["cancelled_share_pct"], 100)
        for row in analytics["avg_by_region"]:
            self.assertGreater(row["orders_count"], 0)
            self.assertGreaterEqual(row["avg_order_value"], 0)

    def test_five_source_events_remain_five_facts_after_join(self) -> None:
        order_id = self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) + 1 FROM orders"
        ).fetchone()[0]
        self.conn.execute(
            """
            INSERT INTO orders
                (id, order_no, customer_id, status, created_at, updated_at,
                 cancelled_at)
            VALUES (?, 'ORD-TEST-FIVE', 1, 'completed', '2025-06-01 10:00:00',
                    '2025-06-02 10:00:00', NULL)
            """,
            (order_id,),
        )
        item_start = self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM order_items"
        ).fetchone()[0]
        for offset, product_id in enumerate(range(1, 6), start=1):
            self.conn.execute(
                """
                INSERT INTO order_items
                    (id, order_id, product_id, quantity, unit_price)
                VALUES (?, ?, ?, 1, 100.0)
                """,
                (item_start + offset, order_id, product_id),
            )
        payment_start = self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM payments"
        ).fetchone()[0]
        shipment_start = self.conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM shipments"
        ).fetchone()[0]
        for offset in (1, 2):
            self.conn.execute(
                """
                INSERT INTO payments
                    (id, order_id, paid_at, amount, method, status)
                VALUES (?, ?, '2025-06-01 11:00:00', 250.0, 'card', 'completed')
                """,
                (payment_start + offset, order_id),
            )
            self.conn.execute(
                """
                INSERT INTO shipments
                    (id, order_id, shipped_at, delivered_at, carrier,
                     tracking_no, status)
                VALUES (?, ?, '2025-06-02 11:00:00', NULL, 'СДЭК', ?,
                        'in_transit')
                """,
                (shipment_start + offset, order_id, f"TEST-TRK-{offset}"),
            )
        self.conn.commit()

        naive = self.conn.execute(
            """
            SELECT COUNT(*)
            FROM order_items oi
            LEFT JOIN payments p ON p.order_id = oi.order_id
            LEFT JOIN shipments s ON s.order_id = oi.order_id
            WHERE oi.order_id = ?
            """,
            (order_id,),
        ).fetchone()[0]
        self.assertEqual(naive, 20)  # 5 позиций × 2 платежа × 2 отгрузки

        main.build_star(self.conn)
        fact_count = self.conn.execute(
            """
            SELECT COUNT(*)
            FROM fact_sales f
            JOIN dim_order dor ON dor.order_key = f.order_key
            JOIN dim_customer dc ON dc.customer_key = f.customer_key
            JOIN dim_product dp ON dp.product_key = f.product_key
            JOIN dim_date dd ON dd.date_key = f.date_key
            WHERE dor.order_id = ?
            """,
            (order_id,),
        ).fetchone()[0]
        self.assertEqual(fact_count, 5)


if __name__ == "__main__":
    unittest.main()

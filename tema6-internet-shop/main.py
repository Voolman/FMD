"""Учебный проект «Заказы интернет-магазина».

Единая точка входа: создание БД, загрузка данных, 12 запросов, предметная
операция оформления заказа, экспорт, аналитическая витрина и проверки.

Запуск без сторонних пакетов:
    python main.py init
    python main.py seed
    python main.py demo
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import seed as seed_module

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "shop.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"
QUERIES_PATH = BASE_DIR / "queries.sql"
RESULTS_DIR = BASE_DIR / "results"
DATA_DIR = BASE_DIR / "data"


# ---------------------------------------------------------------------------
# Подключение и инициализация
# ---------------------------------------------------------------------------


def connect(db_path: str | Path = DEFAULT_DB) -> sqlite3.Connection:
    """Открыть SQLite-соединение с включёнными внешними ключами."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(
    db_path: str | Path = DEFAULT_DB, reset: bool = False
) -> sqlite3.Connection:
    """Создать схему с нуля; reset удаляет существующий файл БД."""
    if reset and str(db_path) != ":memory:":
        for suffix in ("", "-wal", "-shm"):
            Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    conn = connect(db_path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    return conn


def _clear_operational(conn: sqlite3.Connection) -> None:
    """Очистить операционные таблицы в порядке, безопасном для FK."""
    for table in (
        "shipments", "payments", "order_items", "orders",
        "products", "customers", "categories", "regions",
    ):
        conn.execute(f"DELETE FROM {table}")


def seed_operational(
    conn: sqlite3.Connection, force: bool = False, write_sources: bool = True
) -> dict[str, int]:
    """Заполнить БД воспроизводимыми данными и записать CSV/JSON источники."""
    existing = conn.execute("SELECT COUNT(*) FROM regions").fetchone()[0]
    if existing and not force:
        raise ValueError("В базе уже есть данные. Используйте seed --force или init --force.")
    with conn:
        if force:
            _clear_operational(conn)
        counts = seed_module.populate_database(conn)
    if write_sources:
        seed_module.write_source_files(DATA_DIR)
    return counts


# ---------------------------------------------------------------------------
# Запросы
# ---------------------------------------------------------------------------


@dataclass
class QuerySpec:
    """Описание одной операции из queries.sql."""

    number: int
    title: str
    sql: str
    params: list[str]


@dataclass
class QueryResult:
    """Результат выполнения операции."""

    number: int
    title: str
    columns: list[str]
    rows: list[sqlite3.Row]
    rowcount: int
    modification: bool
    committed: bool


_QUERY_HEADER = re.compile(r"^--\s*(\d+)\.\s*(.+)$", re.MULTILINE)


def load_queries(path: Path = QUERIES_PATH) -> dict[int, QuerySpec]:
    """Разобрать queries.sql на 12 пронумерованных операций."""
    text = path.read_text(encoding="utf-8")
    matches = list(_QUERY_HEADER.finditer(text))
    result: dict[int, QuerySpec] = {}
    for pos, match in enumerate(matches):
        number = int(match.group(1))
        end = matches[pos + 1].start() if pos + 1 < len(matches) else len(text)
        chunk = text[match.start():end]
        params_match = re.search(r"@params:\s*(.+)", chunk)
        params = (
            [p.strip() for p in params_match.group(1).split(",") if p.strip()]
            if params_match else []
        )
        # Служебную строку @params убираем, обычные комментарии оставляем.
        sql_lines = [
            line for line in chunk.splitlines()
            if "@params:" not in line
        ]
        result[number] = QuerySpec(
            number=number,
            title=match.group(2).strip(),
            sql="\n".join(sql_lines).strip(),
            params=params,
        )
    if sorted(result) != list(range(1, 13)):
        raise ValueError(f"Ожидались операции 1..12, найдено: {sorted(result)}")
    return result


def _statement_kind(sql: str) -> str:
    """Вернуть первое ключевое слово инструкции, игнорируя комментарии."""
    meaningful = "\n".join(
        line for line in sql.splitlines() if not line.strip().startswith("--")
    ).strip()
    return meaningful.split(None, 1)[0].upper() if meaningful else ""


def run_query(
    conn: sqlite3.Connection,
    number: int,
    params: dict[str, Any] | None = None,
    commit: bool = False,
) -> QueryResult:
    """Выполнить операцию N.

    Изменяющие операции по умолчанию откатываются: это демонстрационный режим.
    С commit=True изменение фиксируется. Все значения передаются параметрами.
    """
    spec = load_queries()[number]
    values = params or {}
    kind = _statement_kind(spec.sql)
    modification = kind in {"INSERT", "UPDATE", "DELETE", "REPLACE"}
    if modification:
        conn.execute("SAVEPOINT query_operation")
        try:
            cursor = conn.execute(spec.sql, values)
            rowcount = cursor.rowcount
            if commit:
                conn.execute("RELEASE query_operation")
                conn.commit()
            else:
                conn.execute("ROLLBACK TO query_operation")
                conn.execute("RELEASE query_operation")
        except Exception:
            conn.execute("ROLLBACK TO query_operation")
            conn.execute("RELEASE query_operation")
            raise
        return QueryResult(
            number=number, title=spec.title, columns=[], rows=[],
            rowcount=rowcount, modification=True, committed=commit,
        )

    cursor = conn.execute(spec.sql, values)
    rows = cursor.fetchall()
    columns = [item[0] for item in cursor.description or ()]
    return QueryResult(
        number=number, title=spec.title, columns=columns, rows=rows,
        rowcount=len(rows), modification=False, committed=False,
    )


def default_query_params(conn: sqlite3.Connection) -> dict[str, Any]:
    """Параметры демонстрации, подобранные по фактическим данным БД."""
    first_order = conn.execute(
        "SELECT order_no FROM orders WHERE id IN "
        "(SELECT order_id FROM order_items) ORDER BY id LIMIT 1"
    ).fetchone()
    created_order = conn.execute(
        "SELECT order_no FROM orders WHERE status = 'created' ORDER BY id LIMIT 1"
    ).fetchone()
    return {
        "min_price": 5000,
        "date_from": "2025-01-01",
        "date_to": "2026-01-01",
        "status": "completed",
        "limit": 10,
        "order_no": first_order[0] if first_order else "ORD-2025-0001",
        "min_revenue": 0,
        "category_code": "BOOK",
        "factor": 1.02,
        "cancelled_at": "2025-12-31 12:00:00",
        "order_no_created": created_order[0] if created_order else "ORD-2025-0001",
    }


def params_for_query(conn: sqlite3.Connection, number: int) -> dict[str, Any]:
    """Собрать параметры для одной из 12 операций."""
    common = default_query_params(conn)
    if number == 12:
        common["order_no"] = common["order_no_created"]
    spec = load_queries()[number]
    return {name: common[name] for name in spec.params}


def _format_rows(result: QueryResult, max_rows: int = 30) -> str:
    """Компактный табличный вывод результата."""
    if result.modification:
        state = "зафиксировано" if result.committed else "откатано"
        return f"Изменено строк: {result.rowcount} ({state})"
    if not result.rows:
        return "(пустой результат)"
    lines = [" | ".join(result.columns)]
    lines.append("-+-".join("-" * len(c) for c in result.columns))
    for row in result.rows[:max_rows]:
        lines.append(" | ".join("NULL" if v is None else str(v) for v in row))
    if len(result.rows) > max_rows:
        lines.append(f"... показано {max_rows} из {len(result.rows)} строк")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Предметная операция: оформление заказа
# ---------------------------------------------------------------------------


def checkout(
    conn: sqlite3.Connection,
    customer_id: int,
    items: Iterable[tuple[int, int]],
    *,
    method: str = "card",
    ship: bool = False,
    fail: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """Оформить заказ из нескольких позиций в одной транзакции.

    Шаги: заказ -> позиции -> платёж -> (отгрузка) -> смена состояния.
    При fail=True после изменений выбрасывается искусственная ошибка,
    и вся транзакция откатывается.
    """
    item_list = list(items)
    if not item_list:
        raise ValueError("Нужна хотя бы одна позиция заказа.")
    if len({product_id for product_id, _ in item_list}) != len(item_list):
        raise ValueError("Товар не должен повторяться в одном заказе.")
    if any(quantity <= 0 for _, quantity in item_list):
        raise ValueError("Количество должно быть положительным.")
    if method not in {"card", "sbp", "cash", "credit"}:
        raise ValueError("Недопустимый способ оплаты.")

    customer = conn.execute(
        "SELECT id FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if customer is None:
        raise ValueError(f"Покупатель {customer_id} не найден.")

    timestamp = now or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("BEGIN IMMEDIATE")
    try:
        next_id = conn.execute(
            "SELECT COALESCE(MAX(id), 0) + 1 FROM orders"
        ).fetchone()[0]
        order_no = f"ORD-WEB-{next_id:04d}"
        cursor = conn.execute(
            """
            INSERT INTO orders
                (order_no, customer_id, status, created_at, updated_at, cancelled_at)
            VALUES (?, ?, 'created', ?, ?, NULL)
            """,
            (order_no, customer_id, timestamp, timestamp),
        )
        order_id = int(cursor.lastrowid)
        total = 0.0
        for product_id, quantity in item_list:
            product = conn.execute(
                "SELECT price, is_active FROM products WHERE id = ?",
                (product_id,),
            ).fetchone()
            if product is None:
                raise ValueError(f"Товар {product_id} не найден.")
            if not product["is_active"]:
                raise ValueError(f"Товар {product_id} не продаётся.")
            unit_price = float(product["price"])
            conn.execute(
                """
                INSERT INTO order_items (order_id, product_id, quantity, unit_price)
                VALUES (?, ?, ?, ?)
                """,
                (order_id, product_id, quantity, unit_price),
            )
            total += quantity * unit_price

        total = round(total, 2)
        conn.execute(
            """
            INSERT INTO payments (order_id, paid_at, amount, method, status)
            VALUES (?, ?, ?, ?, 'completed')
            """,
            (order_id, timestamp, total, method),
        )
        conn.execute(
            "UPDATE orders SET status = 'paid', updated_at = ? WHERE id = ?",
            (timestamp, order_id),
        )
        if ship:
            conn.execute(
                """
                INSERT INTO shipments
                    (order_id, shipped_at, delivered_at, carrier, tracking_no, status)
                VALUES (?, ?, NULL, ?, ?, 'in_transit')
                """,
                (order_id, timestamp, "СДЭК", f"WEB-TRK-{order_id:05d}"),
            )
            conn.execute(
                "UPDATE orders SET status = 'shipped', updated_at = ? WHERE id = ?",
                (timestamp, order_id),
            )

        if fail:
            raise RuntimeError("Искусственная ошибка после нескольких изменений")

        conn.commit()
        return {
            "order_id": order_id,
            "order_no": order_no,
            "total": total,
            "status": "shipped" if ship else "paid",
        }
    except Exception:
        conn.rollback()
        raise


# ---------------------------------------------------------------------------
# Экспорт фрагмента
# ---------------------------------------------------------------------------


def export_fragment(
    conn: sqlite3.Connection, out_path: str | Path, limit: int = 3
) -> dict[str, Any]:
    """Экспортировать заказы в JSON с типами, ссылками и NULL-пропусками.

    Порядок отдаёт предпочтение заказу с платежом и отгрузкой, затем заказу
    без них, чтобы в примере были и заполненные, и пропущенные связи
    (None и пустые массивы).
    """
    order_ids: list[int] = []

    def add_order(sql: str) -> None:
        for (order_id,) in conn.execute(sql):
            if order_id not in order_ids:
                order_ids.append(order_id)

    # Смесь для примера: заказ с платежом и отгрузкой, заказ без них,
    # затем остальные заказы без платежа и любые другие.
    add_order(
        """
        SELECT o.id FROM orders o
        WHERE EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id)
          AND EXISTS (SELECT 1 FROM shipments s WHERE s.order_id = o.id)
        ORDER BY o.id LIMIT 1
        """
    )
    add_order(
        """
        SELECT o.id FROM orders o
        WHERE NOT EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id)
          AND NOT EXISTS (SELECT 1 FROM shipments s WHERE s.order_id = o.id)
        ORDER BY o.id LIMIT 1
        """
    )
    add_order(
        """
        SELECT o.id FROM orders o
        WHERE NOT EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id)
        ORDER BY o.id
        """
    )
    add_order("SELECT id FROM orders ORDER BY id")
    order_ids = order_ids[:limit]
    orders: list[dict[str, Any]] = []
    for order_id in order_ids:
        order = conn.execute(
            """
            SELECT o.id, o.order_no, o.status, o.created_at, o.cancelled_at,
                   c.id AS customer_id, c.external_code, c.full_name, c.email,
                   r.id AS region_id, r.code AS region_code, r.name AS region_name
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN regions r ON r.id = c.region_id
            WHERE o.id = ?
            """,
            (order_id,),
        ).fetchone()
        items = [
            {
                "order_item_id": int(row["id"]),
                "product_id": int(row["product_id"]),
                "sku": row["sku"],
                "product_name": row["product_name"],
                "quantity": int(row["quantity"]),
                "unit_price": float(row["unit_price"]),
                "line_amount": round(
                    int(row["quantity"]) * float(row["unit_price"]), 2
                ),
            }
            for row in conn.execute(
                """
                SELECT oi.id, oi.product_id, p.sku, p.name AS product_name,
                       oi.quantity, oi.unit_price
                FROM order_items oi
                JOIN products p ON p.id = oi.product_id
                WHERE oi.order_id = ?
                ORDER BY oi.id
                """,
                (order_id,),
            )
        ]
        payments = [
            {
                "payment_id": int(row["id"]),
                "order_id": int(row["order_id"]),
                "paid_at": row["paid_at"],
                "amount": float(row["amount"]),
                "method": row["method"],
                "status": row["status"],
            }
            for row in conn.execute(
                """
                SELECT id, order_id, paid_at, amount, method, status
                FROM payments WHERE order_id = ? ORDER BY id
                """,
                (order_id,),
            )
        ]
        shipments = [
            {
                "shipment_id": int(row["id"]),
                "order_id": int(row["order_id"]),
                "shipped_at": row["shipped_at"],
                "delivered_at": row["delivered_at"],
                "carrier": row["carrier"],
                "tracking_no": row["tracking_no"],
                "status": row["status"],
            }
            for row in conn.execute(
                """
                SELECT id, order_id, shipped_at, delivered_at, carrier,
                       tracking_no, status
                FROM shipments WHERE order_id = ? ORDER BY id
                """,
                (order_id,),
            )
        ]
        orders.append(
            {
                "order_id": int(order["id"]),
                "order_no": order["order_no"],
                "status": order["status"],
                "created_at": order["created_at"],
                "cancelled_at": order["cancelled_at"],
                "customer": {
                    "customer_id": int(order["customer_id"]),
                    "external_code": order["external_code"],
                    "full_name": order["full_name"],
                    "email": order["email"],
                    "region_id": int(order["region_id"]),
                    "region_code": order["region_code"],
                    "region_name": order["region_name"],
                },
                "items": items,
                "payments": payments,
                "shipments": shipments,
                "totals": {
                    "items_amount": round(
                        float(sum(item["line_amount"] for item in items)), 2
                    ),
                    "payments_amount": round(
                        float(sum(payment["amount"] for payment in payments)), 2
                    ),
                },
            }
        )

    payload = {
        "format": "shop-order-fragment",
        "schema_version": 1,
        "currency": "RUB",
        "orders": orders,
    }
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def read_export(path: str | Path) -> dict[str, Any]:
    """Прочитать экспортированный JSON обратно."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Аналитическая витрина «звезда»
# ---------------------------------------------------------------------------

STAR_SCHEMA = """
DROP TABLE IF EXISTS fact_sales;
DROP TABLE IF EXISTS dim_order;
DROP TABLE IF EXISTS dim_product;
DROP TABLE IF EXISTS dim_customer;
DROP TABLE IF EXISTS dim_date;

CREATE TABLE dim_date (
    date_key   INTEGER PRIMARY KEY,
    full_date  TEXT NOT NULL UNIQUE,
    year       INTEGER NOT NULL,
    month      INTEGER NOT NULL,
    day        INTEGER NOT NULL,
    month_name TEXT NOT NULL
);

CREATE TABLE dim_customer (
    customer_key  INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL UNIQUE,
    customer_code TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL,
    region_code   TEXT NOT NULL,
    region_name   TEXT NOT NULL
);

CREATE TABLE dim_product (
    product_key   INTEGER PRIMARY KEY,
    product_id    INTEGER NOT NULL UNIQUE,
    sku           TEXT NOT NULL,
    product_name  TEXT NOT NULL,
    category_code TEXT NOT NULL,
    category_name TEXT NOT NULL
);

CREATE TABLE dim_order (
    order_key    INTEGER PRIMARY KEY,
    order_id     INTEGER NOT NULL UNIQUE,
    order_no     TEXT NOT NULL,
    status       TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    cancelled_at TEXT
);

CREATE TABLE fact_sales (
    order_item_id INTEGER PRIMARY KEY,
    date_key      INTEGER NOT NULL REFERENCES dim_date(date_key),
    customer_key  INTEGER NOT NULL REFERENCES dim_customer(customer_key),
    product_key   INTEGER NOT NULL REFERENCES dim_product(product_key),
    order_key     INTEGER NOT NULL REFERENCES dim_order(order_key),
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    line_amount   NUMERIC NOT NULL CHECK (line_amount >= 0)
);

CREATE INDEX idx_fact_sales_date ON fact_sales(date_key);
CREATE INDEX idx_fact_sales_customer ON fact_sales(customer_key);
CREATE INDEX idx_fact_sales_product ON fact_sales(product_key);
CREATE INDEX idx_fact_sales_order ON fact_sales(order_key);
"""

_MONTH_NAMES = (
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
)


def build_star(conn: sqlite3.Connection) -> dict[str, int]:
    """Пересобрать витрину из операционных таблиц без размножения фактов."""
    conn.executescript(STAR_SCHEMA)
    with conn:
        # Члены «Неизвестно» нужны, если измерение когда-нибудь не найдётся.
        conn.execute(
            "INSERT INTO dim_date VALUES (0, '1900-01-01', 1900, 1, 1, 'неизвестно')"
        )
        conn.execute(
            """
            INSERT INTO dim_customer VALUES
                (0, -1, 'UNKNOWN', 'Неизвестный покупатель', 'unknown@example.ru',
                 'UNK', 'Неизвестный регион')
            """
        )
        conn.execute(
            """
            INSERT INTO dim_product VALUES
                (0, -1, 'UNKNOWN', 'Неизвестный товар', 'UNK', 'Неизвестная категория')
            """
        )
        conn.execute(
            """
            INSERT INTO dim_order VALUES
                (0, -1, 'UNKNOWN', 'unknown', '1900-01-01 00:00:00', NULL)
            """
        )

        dates = conn.execute(
            """
            SELECT DISTINCT date(created_at)
            FROM orders
            WHERE date(created_at) IS NOT NULL
            ORDER BY date(created_at)
            """
        ).fetchall()
        for (full_date,) in dates:
            year, month, day = (int(part) for part in full_date.split("-"))
            date_key = year * 10000 + month * 100 + day
            conn.execute(
                "INSERT INTO dim_date VALUES (?, ?, ?, ?, ?, ?)",
                (date_key, full_date, year, month, day, _MONTH_NAMES[month - 1]),
            )

        conn.execute(
            """
            INSERT INTO dim_customer
                (customer_key, customer_id, customer_code, full_name, email,
                 region_code, region_name)
            SELECT ROW_NUMBER() OVER (ORDER BY c.id), c.id, c.external_code,
                   c.full_name, c.email, r.code, r.name
            FROM customers c
            JOIN regions r ON r.id = c.region_id
            ORDER BY c.id
            """
        )
        conn.execute(
            """
            INSERT INTO dim_product
                (product_key, product_id, sku, product_name, category_code,
                 category_name)
            SELECT ROW_NUMBER() OVER (ORDER BY p.id), p.id, p.sku, p.name,
                   c.code, c.name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            ORDER BY p.id
            """
        )
        conn.execute(
            """
            INSERT INTO dim_order
                (order_key, order_id, order_no, status, created_at, cancelled_at)
            SELECT ROW_NUMBER() OVER (ORDER BY o.id), o.id, o.order_no,
                   o.status, o.created_at, o.cancelled_at
            FROM orders o
            ORDER BY o.id
            """
        )

        # Зерно факта: одна позиция заказа. Платежи/отгрузки НЕ соединяем
        # напрямую, иначе одна позиция размножилась бы на несколько строк.
        conn.execute(
            """
            INSERT INTO fact_sales
                (order_item_id, date_key, customer_key, product_key, order_key,
                 quantity, line_amount)
            SELECT oi.id,
                   COALESCE(dd.date_key, 0),
                   COALESCE(dc.customer_key, 0),
                   COALESCE(dp.product_key, 0),
                   COALESCE(dor.order_key, 0),
                   oi.quantity,
                   ROUND(oi.quantity * oi.unit_price, 2)
            FROM order_items oi
            JOIN orders o ON o.id = oi.order_id
            LEFT JOIN dim_date dd ON dd.full_date = date(o.created_at)
            LEFT JOIN dim_customer dc ON dc.customer_id = o.customer_id
            LEFT JOIN dim_product dp ON dp.product_id = oi.product_id
            LEFT JOIN dim_order dor ON dor.order_id = o.id
            """
        )
    return {
        "dim_date": conn.execute("SELECT COUNT(*) FROM dim_date").fetchone()[0],
        "dim_customer": conn.execute("SELECT COUNT(*) FROM dim_customer").fetchone()[0],
        "dim_product": conn.execute("SELECT COUNT(*) FROM dim_product").fetchone()[0],
        "dim_order": conn.execute("SELECT COUNT(*) FROM dim_order").fetchone()[0],
        "fact_sales": conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0],
    }


def star_analytics(conn: sqlite3.Connection) -> dict[str, list[sqlite3.Row]]:
    """Три аналитических запроса к витрине.

    1) Выручка по категориям и доля каждой категории в общей выручке.
    2) Помесячная выручка и доля отменённых по сумме.
    3) Средний чек по регионам.
    Во всех долях/средних знаменатель задан явно.
    """
    by_category = conn.execute(
        """
        SELECT dp.category_name AS category,
               ROUND(SUM(f.line_amount), 2) AS revenue,
               ROUND(
                   100.0 * SUM(f.line_amount) /
                   (SELECT SUM(line_amount) FROM fact_sales),
                   2
               ) AS share_pct
        FROM fact_sales f
        JOIN dim_product dp ON dp.product_key = f.product_key
        GROUP BY dp.category_name
        ORDER BY revenue DESC, category
        """
    ).fetchall()

    by_month = conn.execute(
        """
        SELECT dd.year, dd.month, dd.month_name,
               ROUND(SUM(f.line_amount), 2) AS revenue,
               ROUND(SUM(CASE WHEN dor.status = 'cancelled'
                              THEN f.line_amount ELSE 0 END), 2)
                   AS cancelled_revenue,
               ROUND(
                   100.0 * SUM(CASE WHEN dor.status = 'cancelled'
                                    THEN f.line_amount ELSE 0 END) /
                   NULLIF(SUM(f.line_amount), 0),
                   2
               ) AS cancelled_share_pct
        FROM fact_sales f
        JOIN dim_date dd ON dd.date_key = f.date_key
        JOIN dim_order dor ON dor.order_key = f.order_key
        GROUP BY dd.year, dd.month, dd.month_name
        ORDER BY dd.year, dd.month
        """
    ).fetchall()

    avg_by_region = conn.execute(
        """
        SELECT dc.region_name AS region,
               COUNT(DISTINCT f.order_key) AS orders_count,
               ROUND(
                   SUM(f.line_amount) * 1.0 / COUNT(DISTINCT f.order_key),
                   2
               ) AS avg_order_value
        FROM fact_sales f
        JOIN dim_customer dc ON dc.customer_key = f.customer_key
        GROUP BY dc.region_name
        ORDER BY avg_order_value DESC, region
        """
    ).fetchall()
    return {
        "by_category": by_category,
        "by_month": by_month,
        "avg_by_region": avg_by_region,
    }


def star_reconciliation(
    conn: sqlite3.Connection, out_path: str | Path | None = None
) -> dict[str, Any]:
    """Сверить витрину с операционными таблицами и сохранить протокол."""
    fact_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
    source_count = conn.execute("SELECT COUNT(*) FROM order_items").fetchone()[0]
    fact_revenue = conn.execute(
        "SELECT ROUND(COALESCE(SUM(line_amount), 0), 2) FROM fact_sales"
    ).fetchone()[0]
    source_revenue = conn.execute(
        "SELECT ROUND(COALESCE(SUM(quantity * unit_price), 0), 2) FROM order_items"
    ).fetchone()[0]
    fact_units = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM fact_sales"
    ).fetchone()[0]
    source_units = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM order_items"
    ).fetchone()[0]

    fact_cancelled = conn.execute(
        """
        SELECT ROUND(COALESCE(SUM(f.line_amount), 0), 2)
        FROM fact_sales f
        JOIN dim_order dor ON dor.order_key = f.order_key
        WHERE dor.status = 'cancelled'
        """
    ).fetchone()[0]
    source_cancelled = conn.execute(
        """
        SELECT ROUND(COALESCE(SUM(oi.quantity * oi.unit_price), 0), 2)
        FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        WHERE o.status = 'cancelled'
        """
    ).fetchone()[0]

    fact_share = round(
        100.0 * fact_cancelled / (fact_revenue or 1), 2
    )
    source_share = round(
        100.0 * source_cancelled / (source_revenue or 1), 2
    )
    checks = {
        "число фактов": fact_count == source_count,
        "выручка": abs(float(fact_revenue) - float(source_revenue)) < 0.01,
        "количество единиц": fact_units == source_units,
        "сумма отменённых": abs(float(fact_cancelled) - float(source_cancelled)) < 0.01,
        "доля отменённых по сумме": abs(fact_share - source_share) < 0.01,
    }
    ok = all(checks.values())

    analytics = star_analytics(conn)
    lines = [
        "Сверка аналитической витрины",
        "Зерно факта: одна строка fact_sales = одна позиция заказа (order_items.id).",
        f"Число фактов: {fact_count} = {source_count} (order_items) — "
        f"{'OK' if checks['число фактов'] else 'FAIL'}",
        f"Мера 1, выручка: {fact_revenue} = {source_revenue} — "
        f"{'OK' if checks['выручка'] else 'FAIL'}",
        f"Мера 2, количество единиц: {fact_units} = {source_units} — "
        f"{'OK' if checks['количество единиц'] else 'FAIL'}",
        f"Сумма отменённых: {fact_cancelled} = {source_cancelled} — "
        f"{'OK' if checks['сумма отменённых'] else 'FAIL'}",
        f"Доля отменённых по сумме: {fact_share}% = {source_share}% — "
        f"{'OK' if checks['доля отменённых по сумме'] else 'FAIL'}",
        "",
        "Аналитические запросы (доля/среднее с явным знаменателем)",
        "1. Выручка и доля по категориям:",
        *[
            f"   {r['category']}: {r['revenue']} руб., {r['share_pct']}%"
            for r in analytics["by_category"]
        ],
        "2. Помесячная выручка и доля отменённых:",
        *[
            f"   {r['year']}-{r['month']:02d} {r['month_name']}: "
            f"{r['revenue']} руб., отменено {r['cancelled_revenue']} руб. "
            f"({r['cancelled_share_pct']}%)"
            for r in analytics["by_month"]
        ],
        "3. Средний чек по регионам:",
        *[
            f"   {r['region']}: заказов {r['orders_count']}, "
            f"средний чек {r['avg_order_value']} руб."
            for r in analytics["avg_by_region"]
        ],
    ]
    text = "\n".join(lines) + "\n"
    if out_path is not None:
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return {
        "ok": ok,
        "checks": checks,
        "fact_count": fact_count,
        "source_count": source_count,
        "fact_revenue": fact_revenue,
        "source_revenue": source_revenue,
        "fact_units": fact_units,
        "source_units": source_units,
        "text": text,
    }


# ---------------------------------------------------------------------------
# Эксперимент с индексом
# ---------------------------------------------------------------------------


def run_index_experiment(
    rows: int = 60_000,
    seed: int = seed_module.SEED,
    results_dir: Path = RESULTS_DIR,
) -> dict[str, Any]:
    """Сравнить план и медиану 7 запусков до/после композитного индекса."""
    if not 10_000 <= rows <= 100_000:
        raise ValueError("Для эксперимента нужно от 10 000 до 100 000 строк.")
    rnd = random.Random(seed)
    statuses = ["created", "paid", "shipped", "completed", "cancelled"]
    weights = [8, 12, 12, 18, 10]
    base = datetime(2024, 1, 1)
    generated = []
    for i in range(1, rows + 1):
        created = base + timedelta(minutes=rnd.randint(0, 2 * 365 * 24 * 60))
        generated.append(
            (
                i, rnd.randint(1, 5000), rnd.choices(statuses, weights)[0],
                created.strftime("%Y-%m-%d %H:%M:%S"), round(rnd.uniform(100, 100_000), 2),
            )
        )

    query = (
        "SELECT COUNT(*) AS cnt FROM bench_orders "
        "WHERE status = ? AND created_at >= ?"
    )
    params = ("cancelled", "2025-01-01")

    def plan_text(conn: sqlite3.Connection) -> str:
        plan = conn.execute("EXPLAIN QUERY PLAN " + query, params).fetchall()
        return "\n".join(str(row[-1]) for row in plan)

    def measure(conn: sqlite3.Connection) -> list[float]:
        for _ in range(3):  # прогрев
            conn.execute(query, params).fetchall()
        timings = []
        for _ in range(7):
            started = time.perf_counter()
            conn.execute(query, params).fetchall()
            timings.append((time.perf_counter() - started) * 1000.0)
        return timings

    with tempfile.TemporaryDirectory(prefix="shop_index_") as tmp:
        conn = connect(Path(tmp) / "bench.db")
        conn.execute(
            """
            CREATE TABLE bench_orders (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                amount NUMERIC NOT NULL
            )
            """
        )
        conn.executemany(
            "INSERT INTO bench_orders VALUES (?, ?, ?, ?, ?)", generated
        )
        conn.commit()

        result_before = conn.execute(query, params).fetchone()[0]
        plan_before = plan_text(conn)
        timings_before = measure(conn)

        conn.execute(
            "CREATE INDEX idx_bench_orders_status_created "
            "ON bench_orders(status, created_at)"
        )
        conn.commit()

        result_after = conn.execute(query, params).fetchone()[0]
        plan_after = plan_text(conn)
        timings_after = measure(conn)
        conn.close()

    if result_before != result_after:
        raise RuntimeError("Результат запроса изменился после создания индекса.")

    median_before = statistics.median(timings_before)
    median_after = statistics.median(timings_after)
    speedup = median_before / median_after if median_after else float("inf")

    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    header = (
        "Запрос:\n"
        f"  {query}\n"
        f"Параметры: status={params[0]!r}, created_at>={params[1]!r}\n"
        f"Строк в bench_orders: {rows}\n"
        f"SQLite: {sqlite3.sqlite_version}\n"
    )
    (results_dir / "explain_before.txt").write_text(
        header
        + "\nEXPLAIN QUERY PLAN (до индекса)\n"
        + plan_before + "\n\nРезультат: "
        + str(result_before) + "\n",
        encoding="utf-8",
    )
    (results_dir / "explain_after.txt").write_text(
        header
        + "\nEXPLAIN QUERY PLAN (после индекса "
        "idx_bench_orders_status_created(status, created_at))\n"
        + plan_after + "\n\nРезультат: " + str(result_after) + "\n",
        encoding="utf-8",
    )
    timing_text = "\n".join(
        [
            "Эксперимент с индексом",
            f"Строк: {rows}, SQLite {sqlite3.sqlite_version}",
            f"Запрос: {query}",
            f"Параметры: {params}",
            "",
            "До индекса (мс, 7 запусков после прогрева):",
            "  " + ", ".join(f"{t:.4f}" for t in timings_before),
            f"  медиана: {median_before:.4f} мс",
            "",
            "После индекса idx_bench_orders_status_created(status, created_at):",
            "  " + ", ".join(f"{t:.4f}" for t in timings_after),
            f"  медиана: {median_after:.4f} мс",
            "",
            f"Ускорение по медиане: {speedup:.2f}x",
            f"Результат до/после: {result_before} / {result_after} "
            f"({'совпадает' if result_before == result_after else 'НЕ СОВПАДАЕТ'})",
            "",
            "Обоснование: равенство по status и диапазон по created_at "
            "обслуживаются одним композитным индексом; COUNT(*) покрывается "
            "индексом без чтения таблицы.",
        ]
    ) + "\n"
    (results_dir / "index_timings.txt").write_text(timing_text, encoding="utf-8")
    return {
        "rows": rows,
        "plan_before": plan_before,
        "plan_after": plan_after,
        "timings_before": timings_before,
        "timings_after": timings_after,
        "median_before": median_before,
        "median_after": median_after,
        "speedup": speedup,
        "result": result_before,
    }


# ---------------------------------------------------------------------------
# Проверки
# ---------------------------------------------------------------------------


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def verify_database(conn: sqlite3.Connection) -> bool:
    """Проверить целостность, наполненность и выполнимость всех 12 запросов."""
    checks: list[tuple[str, bool, str]] = []
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    checks.append(("integrity_check", integrity == "ok", integrity))
    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    checks.append(("foreign_key_check", not fk_errors, f"нарушений: {len(fk_errors)}"))

    for table in (
        "regions", "categories", "customers", "products",
        "orders", "order_items", "payments", "shipments",
    ):
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        checks.append((f"данные {table}", count > 0, f"{count} строк"))

    for number in range(1, 13):
        params = params_for_query(conn, number)
        try:
            result = run_query(conn, number, params, commit=False)
            detail = (
                f"изменено {result.rowcount}" if result.modification
                else f"{len(result.rows)} строк"
            )
            checks.append((f"запрос {number}", True, detail))
        except Exception as exc:  # noqa: BLE001 - нужен отчёт, а не падение
            checks.append((f"запрос {number}", False, str(exc)))

    if _table_exists(conn, "fact_sales"):
        reconciliation = star_reconciliation(conn)
        checks.append(
            ("сверка витрины", reconciliation["ok"], "см. results/star_reconciliation.txt")
        )

    for name, ok, detail in checks:
        print(f"[{'OK' if ok else 'FAIL'}] {name}: {detail}")
    return all(ok for _, ok, _ in checks)


# ---------------------------------------------------------------------------
# Команды CLI
# ---------------------------------------------------------------------------


def _parse_param_items(items: list[str] | None) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"Параметр должен иметь вид key=value: {item}")
        key, raw = item.split("=", 1)
        value: Any = raw
        for converter in (int, float):
            try:
                value = converter(raw)
                break
            except ValueError:
                continue
        values[key.strip()] = value
    return values


def _parse_checkout_items(items: list[str]) -> list[tuple[int, int]]:
    parsed: list[tuple[int, int]] = []
    for item in items:
        if ":" not in item:
            raise ValueError(f"Позиция должна иметь вид product_id:quantity: {item}")
        product, quantity = item.split(":", 1)
        parsed.append((int(product), int(quantity)))
    return parsed


def _cmd_init(args: argparse.Namespace) -> int:
    conn = init_db(args.db, reset=args.force)
    conn.close()
    print(f"База {args.db} инициализирована{' заново' if args.force else ''}.")
    return 0


def _cmd_seed(args: argparse.Namespace) -> int:
    if args.force:
        conn = init_db(args.db, reset=True)
    else:
        conn = init_db(args.db, reset=False)
    try:
        counts = seed_operational(conn, force=args.force)
    finally:
        conn.close()
    total = sum(counts.values())
    print("Загружено строк: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"Всего операционных строк: {total}. Источники data/ обновлены.")
    return 0


def _require_database(path: str | Path) -> None:
    if str(path) != ":memory:" and not Path(path).exists():
        raise FileNotFoundError(f"База {path} не найдена. Сначала выполните init и seed.")


def _cmd_query(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        params = params_for_query(conn, args.number)
        params.update(_parse_param_items(args.param))
        result = run_query(conn, args.number, params, commit=args.commit)
        print(f"{result.number}. {result.title}")
        print(_format_rows(result))
    finally:
        conn.close()
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        for number in range(1, 13):
            params = params_for_query(conn, number)
            result = run_query(conn, number, params, commit=False)
            print(f"\n=== {result.number}. {result.title} ===")
            print(_format_rows(result, max_rows=8))
    finally:
        conn.close()
    return 0


def _cmd_checkout(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        try:
            result = checkout(
                conn, args.customer_id, _parse_checkout_items(args.item),
                method=args.method, ship=args.ship, fail=args.fail,
            )
        except RuntimeError as exc:
            print(f"Искусственная ошибка: {exc}")
            print("Транзакция полностью откатана: заказ, позиции и платёж не сохранены.")
            return 2
        print(
            f"Оформлен заказ {result['order_no']} (id={result['order_id']}), "
            f"сумма {result['total']} руб., статус {result['status']}."
        )
    finally:
        conn.close()
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        payload = export_fragment(conn, args.out, limit=args.limit)
    finally:
        conn.close()
    print(
        f"Экспортировано заказов: {len(payload['orders'])} в {args.out}. "
        "NULL сохранены как null, ссылки — как идентификаторы."
    )
    return 0


def _cmd_star(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        counts = build_star(conn)
        report = star_reconciliation(conn, args.out)
        analytics = star_analytics(conn)
    finally:
        conn.close()
    print("Витрина собрана: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"Сверка: {'OK' if report['ok'] else 'FAIL'}, файл {args.out}")
    print("Три аналитических запроса:")
    print("  по категориям:", len(analytics["by_category"]), "строк")
    print("  по месяцам:", len(analytics["by_month"]), "строк")
    print("  средний чек по регионам:", len(analytics["avg_by_region"]), "строк")
    return 0 if report["ok"] else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    _require_database(args.db)
    conn = connect(args.db)
    try:
        ok = verify_database(conn)
    finally:
        conn.close()
    return 0 if ok else 1


def _cmd_index(args: argparse.Namespace) -> int:
    result = run_index_experiment(
        rows=args.rows, seed=args.seed, results_dir=args.results_dir
    )
    print(
        f"Строк: {result['rows']}; медиана до: {result['median_before']:.4f} мс; "
        f"после: {result['median_after']:.4f} мс; ускорение "
        f"{result['speedup']:.2f}x; результат {result['result']}."
    )
    print(f"Планы и замеры сохранены в {args.results_dir}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Курсовая: заказы интернет-магазина (SQLite, стандартная библиотека)."
    )
    parser.add_argument(
        "--db", type=Path, default=DEFAULT_DB,
        help=f"путь к базе SQLite (по умолчанию {DEFAULT_DB.name})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="создать схему с нуля")
    p.add_argument("--force", action="store_true", help="удалить существующую БД")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("seed", help="загрузить воспроизводимые данные")
    p.add_argument("--force", action="store_true", help="пересоздать БД и данные")
    p.set_defaults(func=_cmd_seed)

    p = sub.add_parser("query", help="выполнить запрос N из queries.sql")
    p.add_argument("number", type=int, choices=range(1, 13))
    p.add_argument("--param", action="append", metavar="KEY=VALUE")
    p.add_argument("--commit", action="store_true", help="зафиксировать изменение")
    p.set_defaults(func=_cmd_query)

    p = sub.add_parser("demo", help="выполнить все 12 запросов")
    p.set_defaults(func=_cmd_demo)

    p = sub.add_parser("checkout", help="оформить заказ в одной транзакции")
    p.add_argument("--customer-id", type=int, required=True)
    p.add_argument("--item", action="append", required=True, metavar="ID:QTY")
    p.add_argument("--method", choices=["card", "sbp", "cash", "credit"], default="card")
    p.add_argument("--ship", action="store_true", help="сразу создать отгрузку")
    p.add_argument(
        "--fail", action="store_true",
        help="искусственная ошибка для демонстрации полного отката",
    )
    p.set_defaults(func=_cmd_checkout)

    p = sub.add_parser("export", help="экспортировать фрагмент в JSON")
    p.add_argument("--out", type=Path, default=RESULTS_DIR / "export_example.json")
    p.add_argument("--limit", type=int, default=3)
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("star", help="построить витрину «звезда» и сверить её")
    p.add_argument(
        "--out", type=Path, default=RESULTS_DIR / "star_reconciliation.txt"
    )
    p.set_defaults(func=_cmd_star)

    p = sub.add_parser("verify", help="проверить БД и все запросы")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("index", help="эксперимент с индексом (вспомогательная БД)")
    p.add_argument("--rows", type=int, default=60_000)
    p.add_argument("--seed", type=int, default=seed_module.SEED)
    p.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    p.set_defaults(func=_cmd_index)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (sqlite3.Error, ValueError, RuntimeError, OSError, json.JSONDecodeError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

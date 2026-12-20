"""Импорт двух локальных источников разных форматов.

CSV (покупатели):
    customer_code -> customers.external_code
    full_name     -> customers.full_name
    email         -> customers.email
    region_code   -> regions.code -> customers.region_id
    registered_at -> customers.created_at

JSON (каталог):
    categories[].code          -> categories.code
    categories[].title         -> categories.name
    categories[].items[].sku   -> products.sku
    items[].title              -> products.name
    items[].price_rub (строка)-> products.price (NUMERIC)
    items[].active             -> products.is_active

Импорт идемпотентен: повторный запуск обновляет те же строки по естественным
ключам (external_code, code, sku) и не создаёт дубликатов. Ошибочные строки
не прерывают импорт, а попадают в журнал.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "shop.db"
DEFAULT_CUSTOMERS = BASE_DIR / "data" / "customers.csv"
DEFAULT_CATALOG = BASE_DIR / "data" / "catalog.json"
DEFAULT_LOG = BASE_DIR / "results" / "import_errors.log"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class ImportIssue:
    """Одна проблема исходной строки."""

    source: str
    position: str
    field: str
    value: str
    message: str


def _issue(
    issues: list[ImportIssue], source: str, position: str,
    field: str, value: Any, message: str,
) -> None:
    issues.append(
        ImportIssue(source, position, field, "" if value is None else str(value), message)
    )


def _new_stats() -> dict[str, int]:
    return {"read": 0, "inserted": 0, "updated": 0, "skipped": 0}


def import_customers(
    conn: sqlite3.Connection, path: Path, issues: list[ImportIssue]
) -> dict[str, int]:
    """Импортировать CSV покупателей; вернуть счётчики обработки."""
    stats = _new_stats()
    regions = {
        row["code"]: row["id"] for row in conn.execute("SELECT id, code FROM regions")
    }
    seen: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        required = {"customer_code", "full_name", "email", "region_code", "registered_at"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"В CSV нет обязательных колонок: {sorted(missing)}")
        for line_no, row in enumerate(reader, start=2):
            stats["read"] += 1
            position = f"строка {line_no}"
            code = (row.get("customer_code") or "").strip()
            name = (row.get("full_name") or "").strip()
            email = (row.get("email") or "").strip()
            region_code = (row.get("region_code") or "").strip()
            registered = (row.get("registered_at") or "").strip()

            if not code:
                _issue(issues, "CSV", position, "customer_code", code, "пустой код")
                stats["skipped"] += 1
                continue
            if code in seen:
                _issue(issues, "CSV", position, "customer_code", code,
                       "код уже встречался в этом файле")
                stats["skipped"] += 1
                continue
            seen.add(code)
            if not name:
                _issue(issues, "CSV", position, "full_name", name, "пустое имя")
                stats["skipped"] += 1
                continue
            if not _EMAIL.match(email):
                _issue(issues, "CSV", position, "email", email, "неверный e-mail")
                stats["skipped"] += 1
                continue
            region_id = regions.get(region_code)
            if region_id is None:
                _issue(issues, "CSV", position, "region_code", region_code,
                       "регион не найден")
                stats["skipped"] += 1
                continue
            try:
                datetime.fromisoformat(registered)
            except ValueError:
                _issue(issues, "CSV", position, "registered_at", registered,
                       "ожидается ISO-дата/время")
                stats["skipped"] += 1
                continue

            existed = conn.execute(
                "SELECT 1 FROM customers WHERE external_code = ?", (code,)
            ).fetchone() is not None
            conn.execute("SAVEPOINT import_row")
            try:
                conn.execute(
                    """
                    INSERT INTO customers
                        (external_code, full_name, email, region_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(external_code) DO UPDATE SET
                        full_name = excluded.full_name,
                        email = excluded.email,
                        region_id = excluded.region_id,
                        created_at = excluded.created_at
                    """,
                    (code, name, email, region_id, registered),
                )
                conn.execute("RELEASE import_row")
                stats["updated" if existed else "inserted"] += 1
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK TO import_row")
                conn.execute("RELEASE import_row")
                _issue(issues, "CSV", position, "email", email,
                       f"конфликт уникальности: {exc}")
                stats["skipped"] += 1
    conn.commit()
    return stats


def import_catalog(
    conn: sqlite3.Connection, path: Path, issues: list[ImportIssue]
) -> dict[str, int]:
    """Импортировать вложенный JSON каталога; вернуть счётчики."""
    stats = _new_stats()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _issue(issues, "JSON", "файл", "json", str(exc), "не удалось разобрать JSON")
        return stats
    categories = payload.get("categories") if isinstance(payload, dict) else None
    if not isinstance(categories, list):
        _issue(issues, "JSON", "корень", "categories", categories,
               "ожидается массив categories")
        return stats

    seen_skus: set[str] = set()
    for cat_idx, category in enumerate(categories, start=1):
        position_cat = f"категория {cat_idx}"
        if not isinstance(category, dict):
            _issue(issues, "JSON", position_cat, "category", category,
                   "категория должна быть объектом")
            stats["skipped"] += 1
            continue
        code = str(category.get("code") or "").strip()
        title = str(category.get("title") or "").strip()
        if not code or not title:
            _issue(issues, "JSON", position_cat, "code/title", f"{code}/{title}",
                   "пустой код или название")
            stats["skipped"] += 1
            continue
        conn.execute("SAVEPOINT import_category")
        try:
            conn.execute(
                """
                INSERT INTO categories (code, name) VALUES (?, ?)
                ON CONFLICT(code) DO UPDATE SET name = excluded.name
                """,
                (code, title),
            )
            conn.execute("RELEASE import_category")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK TO import_category")
            conn.execute("RELEASE import_category")
            _issue(issues, "JSON", position_cat, "code/title", f"{code}/{title}",
                   f"конфликт уникальности: {exc}")
            stats["skipped"] += 1
            continue
        category_id = conn.execute(
            "SELECT id FROM categories WHERE code = ?", (code,)
        ).fetchone()[0]

        items = category.get("items")
        if not isinstance(items, list):
            _issue(issues, "JSON", position_cat, "items", items,
                   "ожидается массив items")
            stats["skipped"] += 1
            continue
        for item_idx, item in enumerate(items, start=1):
            stats["read"] += 1
            position = f"{position_cat}, товар {item_idx}"
            if not isinstance(item, dict):
                _issue(issues, "JSON", position, "item", item,
                       "товар должен быть объектом")
                stats["skipped"] += 1
                continue
            sku = str(item.get("sku") or "").strip()
            name = str(item.get("title") or "").strip()
            raw_price = item.get("price_rub")
            active = item.get("active", True)
            if not sku:
                _issue(issues, "JSON", position, "sku", sku, "пустой SKU")
                stats["skipped"] += 1
                continue
            if sku in seen_skus:
                _issue(issues, "JSON", position, "sku", sku,
                       "SKU уже встречался в этом файле")
                stats["skipped"] += 1
                continue
            seen_skus.add(sku)
            if not name:
                _issue(issues, "JSON", position, "title", name, "пустое название")
                stats["skipped"] += 1
                continue
            try:
                price = float(raw_price)
            except (TypeError, ValueError):
                _issue(issues, "JSON", position, "price_rub", raw_price,
                       "цена должна быть числом")
                stats["skipped"] += 1
                continue
            if not math.isfinite(price) or price <= 0:
                _issue(issues, "JSON", position, "price_rub", raw_price,
                       "цена должна быть положительной")
                stats["skipped"] += 1
                continue
            if not isinstance(active, bool):
                _issue(issues, "JSON", position, "active", active,
                       "active должен быть true/false")
                stats["skipped"] += 1
                continue

            existed = conn.execute(
                "SELECT 1 FROM products WHERE sku = ?", (sku,)
            ).fetchone() is not None
            conn.execute("SAVEPOINT import_item")
            try:
                conn.execute(
                    """
                    INSERT INTO products (sku, name, category_id, price, is_active)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(sku) DO UPDATE SET
                        name = excluded.name,
                        category_id = excluded.category_id,
                        price = excluded.price,
                        is_active = excluded.is_active
                    """,
                    (sku, name, category_id, price, 1 if active else 0),
                )
                conn.execute("RELEASE import_item")
                stats["updated" if existed else "inserted"] += 1
            except sqlite3.IntegrityError as exc:
                conn.execute("ROLLBACK TO import_item")
                conn.execute("RELEASE import_item")
                _issue(issues, "JSON", position, "sku", sku,
                       f"конфликт уникальности: {exc}")
                stats["skipped"] += 1
    conn.commit()
    return stats


def write_error_log(
    path: Path,
    issues: list[ImportIssue],
    customer_stats: dict[str, int],
    catalog_stats: dict[str, int],
    customers_path: Path,
    catalog_path: Path,
) -> None:
    """Записать журнал ошибок и итоговые счётчики импорта."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "Журнал импорта интернет-магазина",
        f"CSV: {customers_path.name}",
        f"JSON: {catalog_path.name}",
        "Покупатели: " + ", ".join(f"{k}={v}" for k, v in customer_stats.items()),
        "Каталог: " + ", ".join(f"{k}={v}" for k, v in catalog_stats.items()),
        f"Ошибок: {len(issues)}",
    ]
    for issue in issues:
        lines.append(
            f"[{issue.source}] {issue.position}; поле {issue.field}; "
            f"значение={issue.value!r}; {issue.message}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_import(
    conn: sqlite3.Connection,
    customers_path: Path = DEFAULT_CUSTOMERS,
    catalog_path: Path = DEFAULT_CATALOG,
    log_path: Path = DEFAULT_LOG,
) -> dict[str, Any]:
    """Выполнить оба импорта и записать журнал; вернуть отчёт."""
    issues: list[ImportIssue] = []
    customer_stats = import_customers(conn, customers_path, issues)
    catalog_stats = import_catalog(conn, catalog_path, issues)
    write_error_log(
        log_path, issues, customer_stats, catalog_stats, customers_path, catalog_path
    )
    return {
        "customers": customer_stats,
        "catalog": catalog_stats,
        "issues": [asdict(issue) for issue in issues],
        "customers_total": conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
        "products_total": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0],
        "categories_total": conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0],
        "log_path": str(log_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Импорт CSV и JSON в SQLite.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--customers", type=Path, default=DEFAULT_CUSTOMERS)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(f"База {args.db} не найдена. Сначала выполните python main.py init --force.")
        return 1
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        report = run_import(conn, args.customers, args.catalog, args.log)
    finally:
        conn.close()
    print(
        "Импорт завершён: "
        f"покупателей в БД {report['customers_total']}, "
        f"товаров {report['products_total']}, "
        f"ошибок {len(report['issues'])}. Журнал: {report['log_path']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Генератор воспроизводимых синтетических данных интернет-магазина.

Модуль создаёт операционный набор данных (200–500 строк) и два источника
для интеграции: CSV с покупателями и JSON с каталогом товаров.
Все случайные решения выполняются через random.Random(SEED), поэтому
повторный запуск даёт побайтно одинаковые файлы и одинаковые строки в БД.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SEED = 2026
BASE_DIR = Path(__file__).resolve().parent

# Справочники. Коды нужны для сопоставления идентификаторов при импорте.
REGIONS = [
    (1, "MSK", "Москва"),
    (2, "SPB", "Санкт-Петербург"),
    (3, "KZN", "Казань"),
    (4, "NSK", "Новосибирск"),
    (5, "EKB", "Екатеринбург"),
]

CATEGORIES = [
    (1, "ELEC", "Электроника"),
    (2, "BOOK", "Книги"),
    (3, "HOME", "Дом и кухня"),
    (4, "SPORT", "Спорт"),
    (5, "BEAUTY", "Красота"),
    (6, "KIDS", "Детские товары"),
]

_FIRST_NAMES = [
    "Анна", "Иван", "Мария", "Пётр", "Елена", "Сергей", "Ольга", "Дмитрий",
    "Наталья", "Алексей", "Ирина", "Михаил", "Татьяна", "Павел", "Светлана",
    "Артём", "Юлия", "Николай", "Ксения", "Владимир", "Дарья", "Андрей",
    "Екатерина", "Максим", "Алина", "Роман", "Вера", "Игорь", "Полина", "Олег",
]
_LAST_NAMES = [
    "Иванова", "Смирнов", "Кузнецова", "Попов", "Васильева", "Соколов",
    "Морозова", "Новиков", "Фёдорова", "Волков", "Алексеева", "Лебедев",
    "Семёнова", "Егоров", "Павлова", "Козлов", "Степанова", "Орлов",
    "Николаева", "Захаров", "Осипова", "Белов", "Виноградова", "Крылов",
    "Куликова", "Тихонов", "Громова", "Ковалёв", "Борисова", "Медведев",
]

_PRODUCTS_BY_CATEGORY = {
    1: [
        ("Смартфон Nexus 5", 24990), ("Ноутбук Vector 14", 69990),
        ("Наушники AirBeat", 5490), ("Клавиатура Mechanic K1", 4590),
        ("Монитор ClearView 27", 18990), ("Внешний диск 1 ТБ", 6390),
        ("Умная колонка HomeMini", 7990),
    ],
    2: [
        ("Python: практикум", 1290), ("Базы данных для инженеров", 1890),
        ("Алгоритмы на примерах", 1590), ("SQL без магии", 1450),
        ("Архитектура данных", 2190), ("Математика для аналитика", 1790),
    ],
    3: [
        ("Кофемашина Compact", 15990), ("Набор кастрюль", 8490),
        ("Лампа Reading", 2290), ("Плед Soft", 1990),
        ("Органайзер Wood", 1490), ("Блендер Turbo", 5490),
        ("Пылесос MiniJet", 11990),
    ],
    4: [
        ("Коврик для йоги", 1890), ("Гантели 5 кг", 2990),
        ("Скакалка Pro", 790), ("Велосипед City 7", 24990),
        ("Термобутылка", 1290), ("Рюкзак Active", 3490),
    ],
    5: [
        ("Крем для рук", 590), ("Шампунь Herbal", 790),
        ("Набор кистей", 2190), ("Тоник Fresh", 690),
        ("Маска для лица", 450), ("Парфюм Light", 3990),
    ],
    6: [
        ("Конструктор Town", 3490), ("Настольная игра Quiz", 2590),
        ("Рюкзак школьный", 2990), ("Набор фломастеров", 690),
        ("Пазл 1000 деталей", 1190), ("Мягкая игрушка Лис", 1490),
    ],
}

_CARRIERS = ["Почта России", "СДЭК", "Boxberry", "Яндекс Доставка"]
_METHODS = ["card", "sbp", "cash", "credit"]
_STATUS_WEIGHTS = (
    ["completed"] * 18
    + ["shipped"] * 12
    + ["paid"] * 12
    + ["cancelled"] * 10
    + ["created"] * 8
)


def _dt(value: datetime) -> str:
    """Единый формат даты-времени в БД и источниках."""
    return value.strftime("%Y-%m-%d %H:%M:%S")


def generate_dataset(seed: int = SEED) -> dict[str, list[dict[str, Any]]]:
    """Сгенерировать все операционные строки детерминированно."""
    rnd = random.Random(seed)

    regions = [
        {"id": rid, "code": code, "name": name} for rid, code, name in REGIONS
    ]
    categories = [
        {"id": cid, "code": code, "name": name}
        for cid, code, name in CATEGORIES
    ]

    customers: list[dict[str, Any]] = []
    for i in range(1, 31):
        created = datetime(2024, 1, 1) + timedelta(days=rnd.randint(0, 500))
        customers.append(
            {
                "id": i,
                "external_code": f"C{i:03d}",
                "full_name": f"{_FIRST_NAMES[i - 1]} {_LAST_NAMES[i - 1]}",
                "email": f"client{i:02d}@example.ru",
                "region_id": rnd.randint(1, len(regions)),
                "created_at": _dt(created),
            }
        )

    products: list[dict[str, Any]] = []
    product_id = 1
    for category in categories:
        category_id = category["id"]
        for title, price in _PRODUCTS_BY_CATEGORY[category_id]:
            products.append(
                {
                    "id": product_id,
                    "sku": f"SKU-{product_id:04d}",
                    "name": title,
                    "category_id": category_id,
                    # Последние два товара не продавались: нужны для NOT EXISTS.
                    "price": float(price),
                    "is_active": 0 if product_id >= 37 else 1,
                }
            )
            product_id += 1

    orderable = products[:36]
    statuses = _STATUS_WEIGHTS[:]
    rnd.shuffle(statuses)

    orders: list[dict[str, Any]] = []
    order_items: list[dict[str, Any]] = []
    payments: list[dict[str, Any]] = []
    shipments: list[dict[str, Any]] = []
    item_id = 1
    payment_id = 1
    shipment_id = 1

    for n in range(1, 61):
        customer_id = n if n <= 30 else rnd.randint(1, 30)
        status = statuses[n - 1]
        created = datetime(2025, 1, 5) + timedelta(
            days=rnd.randint(0, 340), hours=rnd.randint(8, 20),
            minutes=rnd.choice([0, 15, 30, 45]),
        )
        cancelled_at = (
            _dt(created + timedelta(days=rnd.randint(1, 10)))
            if status == "cancelled" else None
        )
        updated = created + timedelta(days=rnd.randint(0, 12))
        orders.append(
            {
                "id": n,
                "order_no": f"ORD-2025-{n:04d}",
                "customer_id": customer_id,
                "status": status,
                "created_at": _dt(created),
                "updated_at": _dt(updated),
                "cancelled_at": cancelled_at,
            }
        )

        chosen = rnd.sample(orderable, k=rnd.randint(1, 4))
        for product in chosen:
            qty = rnd.randint(1, 3)
            discount = rnd.choice([0.0, 0.0, 0.0, 0.05, 0.1])
            unit_price = round(product["price"] * (1 - discount), 2)
            order_items.append(
                {
                    "id": item_id,
                    "order_id": n,
                    "product_id": product["id"],
                    "quantity": qty,
                    "unit_price": unit_price,
                }
            )
            item_id += 1

        total = round(
            sum(
                row["quantity"] * row["unit_price"]
                for row in order_items if row["order_id"] == n
            ),
            2,
        )
        paid_at = created + timedelta(hours=rnd.randint(1, 30))
        if status in {"paid", "shipped", "completed"}:
            payments.append(
                {
                    "id": payment_id, "order_id": n, "paid_at": _dt(paid_at),
                    "amount": total, "method": rnd.choice(_METHODS),
                    "status": "completed",
                }
            )
            payment_id += 1
        elif status == "cancelled" and rnd.random() < 0.5:
            payments.append(
                {
                    "id": payment_id, "order_id": n,
                    "paid_at": _dt(paid_at), "amount": total,
                    "method": rnd.choice(_METHODS), "status": "refunded",
                }
            )
            payment_id += 1
        elif status == "created" and rnd.random() < 0.25:
            payments.append(
                {
                    "id": payment_id, "order_id": n,
                    "paid_at": _dt(paid_at), "amount": total,
                    "method": rnd.choice(_METHODS), "status": "pending",
                }
            )
            payment_id += 1

        if status in {"shipped", "completed"}:
            shipped = paid_at + timedelta(days=rnd.randint(1, 4))
            delivered = (
                shipped + timedelta(days=rnd.randint(1, 5))
                if status == "completed" else None
            )
            shipments.append(
                {
                    "id": shipment_id,
                    "order_id": n,
                    "shipped_at": _dt(shipped),
                    "delivered_at": _dt(delivered) if delivered else None,
                    "carrier": rnd.choice(_CARRIERS),
                    "tracking_no": f"TRK-2025-{shipment_id:05d}",
                    "status": "delivered" if delivered else "in_transit",
                }
            )
            shipment_id += 1

    return {
        "regions": regions,
        "categories": categories,
        "customers": customers,
        "products": products,
        "orders": orders,
        "order_items": order_items,
        "payments": payments,
        "shipments": shipments,
    }


def write_source_files(data_dir: Path = BASE_DIR / "data") -> None:
    """Записать CSV покупателей и JSON каталога (разные схемы источников)."""
    data_dir.mkdir(parents=True, exist_ok=True)
    dataset = generate_dataset()
    region_code = {r["id"]: r["code"] for r in dataset["regions"]}

    with (data_dir / "customers.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["customer_code", "full_name", "email", "region_code", "registered_at"]
        )
        for row in dataset["customers"]:
            writer.writerow(
                [
                    row["external_code"], row["full_name"], row["email"],
                    region_code[row["region_id"]], row["created_at"],
                ]
            )

    catalog: dict[str, Any] = {
        "source": "catalog",
        "schema_version": 1,
        "currency": "RUB",
        "categories": [],
    }
    for category in dataset["categories"]:
        items = [
            {
                "sku": p["sku"],
                "title": p["name"],
                "price_rub": f"{p['price']:.2f}",
                "active": bool(p["is_active"]),
            }
            for p in dataset["products"]
            if p["category_id"] == category["id"]
        ]
        catalog["categories"].append(
            {
                "code": category["code"],
                "title": category["name"],
                "items": items,
            }
        )
    with (data_dir / "catalog.json").open("w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    # Малые примеры: удобно смотреть формат источников и проверять импорт.
    with (data_dir / "example_customers.csv").open(
        "w", encoding="utf-8", newline=""
    ) as fh:
        fh.write("customer_code,full_name,email,region_code,registered_at\n")
        fh.write("C001,Анна Иванова,client01@example.ru,MSK,2024-01-10 09:00:00\n")
        fh.write("C002,Иван Смирнов,client02@example.ru,SPB,2024-02-11 10:30:00\n")
        fh.write("C003,Мария Кузнецова,client03@example.ru,KZN,2024-03-12 11:45:00\n")

    example_catalog = {
        "source": "catalog-example",
        "schema_version": 1,
        "categories": [
            {
                "code": "BOOK",
                "title": "Книги",
                "items": [
                    {
                        "sku": "SKU-EX-0001",
                        "title": "Учебный пример",
                        "price_rub": "990.00",
                        "active": True,
                    }
                ],
            }
        ],
    }
    with (data_dir / "example_catalog.json").open("w", encoding="utf-8") as fh:
        json.dump(example_catalog, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def populate_database(conn) -> dict[str, int]:
    """Заполнить пустую операционную БД сгенерированными строками."""
    dataset = generate_dataset()
    # updated_at = время последнего события заказа. Считаем до вставки:
    # иначе CHECK (updated_at >= cancelled_at) отклонит исходную строку.
    events: dict[int, list[str]] = {}
    for row in dataset["orders"]:
        events.setdefault(row["id"], []).append(row["created_at"])
        if row["cancelled_at"]:
            events[row["id"]].append(row["cancelled_at"])
    for row in dataset["payments"]:
        events.setdefault(row["order_id"], []).append(row["paid_at"])
    for row in dataset["shipments"]:
        events.setdefault(row["order_id"], []).append(row["shipped_at"])
        if row["delivered_at"]:
            events[row["order_id"]].append(row["delivered_at"])
    for row in dataset["orders"]:
        row["updated_at"] = max(events[row["id"]])
    table_order = [
        ("regions", ["id", "code", "name"]),
        ("categories", ["id", "code", "name"]),
        ("customers", [
            "id", "external_code", "full_name", "email", "region_id", "created_at",
        ]),
        ("products", [
            "id", "sku", "name", "category_id", "price", "is_active",
        ]),
        ("orders", [
            "id", "order_no", "customer_id", "status", "created_at",
            "updated_at", "cancelled_at",
        ]),
        ("order_items", [
            "id", "order_id", "product_id", "quantity", "unit_price",
        ]),
        ("payments", [
            "id", "order_id", "paid_at", "amount", "method", "status",
        ]),
        ("shipments", [
            "id", "order_id", "shipped_at", "delivered_at", "carrier",
            "tracking_no", "status",
        ]),
    ]
    counts: dict[str, int] = {}
    with conn:
        for table, columns in table_order:
            rows = dataset[table]
            placeholders = ", ".join(f":{c}" for c in columns)
            sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
            conn.executemany(sql, rows)
            counts[table] = len(rows)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Записать воспроизводимые CSV/JSON источники в data/."
    )
    parser.add_argument(
        "--data-dir", type=Path, default=BASE_DIR / "data",
        help="каталог для customers.csv и catalog.json",
    )
    args = parser.parse_args(argv)
    write_source_files(args.data_dir)
    print(f"Источники записаны в {args.data_dir} (SEED={SEED}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

-- Операционная схема интернет-магазина (SQLite).
-- 8 связанных таблиц: регионы, категории, покупатели, товары, заказы,
-- позиции заказов, платежи и отгрузки.
-- Внешние ключи включаются отдельно для каждого соединения:
--     PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS regions (
    id    INTEGER PRIMARY KEY CHECK (id > 0),
    code  TEXT NOT NULL UNIQUE CHECK (code GLOB '[A-Z][A-Z][A-Z]'),
    name  TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
);

CREATE TABLE IF NOT EXISTS categories (
    id    INTEGER PRIMARY KEY CHECK (id > 0),
    code  TEXT NOT NULL UNIQUE CHECK (length(trim(code)) > 0),
    name  TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0)
);

CREATE TABLE IF NOT EXISTS customers (
    id            INTEGER PRIMARY KEY CHECK (id > 0),
    external_code TEXT NOT NULL UNIQUE CHECK (length(trim(external_code)) > 0),
    full_name     TEXT NOT NULL CHECK (length(trim(full_name)) > 0),
    email         TEXT NOT NULL UNIQUE CHECK (email LIKE '%_@_%._%'),
    region_id     INTEGER NOT NULL
                  REFERENCES regions(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    created_at    TEXT NOT NULL CHECK (length(created_at) >= 10)
);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY CHECK (id > 0),
    sku         TEXT NOT NULL UNIQUE CHECK (length(trim(sku)) > 0),
    name        TEXT NOT NULL CHECK (length(trim(name)) > 0),
    category_id INTEGER NOT NULL
                REFERENCES categories(id) ON UPDATE CASCADE ON DELETE RESTRICT,
    price       NUMERIC NOT NULL
                CHECK (typeof(price) IN ('integer', 'real') AND price > 0),
    is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY CHECK (id > 0),
    order_no     TEXT NOT NULL UNIQUE CHECK (length(trim(order_no)) > 0),
    customer_id  INTEGER NOT NULL
                 REFERENCES customers(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    status       TEXT NOT NULL
                 CHECK (status IN ('created', 'paid', 'shipped', 'completed', 'cancelled')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    cancelled_at TEXT,
    CHECK (updated_at >= created_at),
    CHECK (cancelled_at IS NULL OR cancelled_at >= created_at),
    CHECK (cancelled_at IS NULL OR updated_at >= cancelled_at),
    CHECK (
        (status = 'cancelled' AND cancelled_at IS NOT NULL)
        OR (status <> 'cancelled' AND cancelled_at IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS order_items (
    id         INTEGER PRIMARY KEY CHECK (id > 0),
    order_id   INTEGER NOT NULL
               REFERENCES orders(id) ON UPDATE RESTRICT ON DELETE CASCADE,
    product_id INTEGER NOT NULL
               REFERENCES products(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    quantity   INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 99),
    -- Цена фиксируется в момент оформления и не обязана совпадать с products.price.
    unit_price NUMERIC NOT NULL
               CHECK (typeof(unit_price) IN ('integer', 'real') AND unit_price > 0),
    UNIQUE (order_id, product_id)
);

CREATE TABLE IF NOT EXISTS payments (
    id       INTEGER PRIMARY KEY CHECK (id > 0),
    order_id INTEGER NOT NULL
             REFERENCES orders(id) ON UPDATE RESTRICT ON DELETE CASCADE,
    paid_at  TEXT NOT NULL,
    amount   NUMERIC NOT NULL
             CHECK (typeof(amount) IN ('integer', 'real') AND amount > 0),
    method   TEXT NOT NULL CHECK (method IN ('card', 'sbp', 'cash', 'credit')),
    status   TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'refunded', 'failed'))
);

CREATE TABLE IF NOT EXISTS shipments (
    id           INTEGER PRIMARY KEY CHECK (id > 0),
    order_id     INTEGER NOT NULL
                 REFERENCES orders(id) ON UPDATE RESTRICT ON DELETE CASCADE,
    shipped_at   TEXT NOT NULL,
    delivered_at TEXT,
    carrier      TEXT NOT NULL CHECK (length(trim(carrier)) > 0),
    tracking_no  TEXT NOT NULL UNIQUE CHECK (length(trim(tracking_no)) > 0),
    status       TEXT NOT NULL CHECK (status IN ('in_transit', 'delivered', 'returned')),
    CHECK (delivered_at IS NULL OR delivered_at >= shipped_at),
    CHECK (
        (status = 'delivered' AND delivered_at IS NOT NULL)
        OR (status <> 'delivered' AND delivered_at IS NULL)
    )
);

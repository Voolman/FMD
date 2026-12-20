-- 12 операций над операционной схемой интернет-магазина.
-- Значения передаются именованными параметрами SQLite (:name), без склейки SQL.
-- Категории набора: 2 фильтрации, 3 соединения, 3 группировки,
-- 2 EXISTS/NOT EXISTS, 2 изменения. Дублей по категориям нет.

-- 1. ФИЛЬТРАЦИЯ: активные товары дороже заданной цены.
-- @params: min_price
SELECT p.sku, p.name, c.name AS category, p.price
FROM products p
JOIN categories c ON c.id = p.category_id
WHERE p.is_active = 1 AND p.price > :min_price
ORDER BY p.price DESC, p.sku;

-- 2. ФИЛЬТРАЦИЯ: заказы за период с заданным статусом.
-- @params: date_from, date_to, status
SELECT o.order_no, o.created_at, o.status, c.full_name
FROM orders o
JOIN customers c ON c.id = o.customer_id
WHERE o.created_at >= :date_from
  AND o.created_at < :date_to
  AND o.status = :status
ORDER BY o.created_at, o.order_no;

-- 3. СОЕДИНЕНИЕ: заказы, покупатели и регионы.
-- @params: limit
SELECT o.order_no, o.status, c.full_name, r.name AS region
FROM orders o
JOIN customers c ON c.id = o.customer_id
JOIN regions r ON r.id = c.region_id
ORDER BY o.created_at DESC, o.order_no
LIMIT :limit;

-- 4. СОЕДИНЕНИЕ: состав конкретного заказа с товарами и категориями.
-- @params: order_no
SELECT o.order_no, p.sku, p.name AS product, cat.name AS category,
       oi.quantity, oi.unit_price,
       ROUND(oi.quantity * oi.unit_price, 2) AS line_amount
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
JOIN products p ON p.id = oi.product_id
JOIN categories cat ON cat.id = p.category_id
WHERE o.order_no = :order_no
ORDER BY p.sku;

-- 5. СОЕДИНЕНИЕ LEFT JOIN: отсутствующие платёж и отгрузка дают NULL;
--    NULL обрабатывается через CASE и COALESCE, а не сравнивается знаком =.
-- @params: limit
SELECT o.order_no,
       o.status,
       COALESCE(p.amount, 0) AS paid_amount,
       CASE WHEN p.order_id IS NULL THEN 'нет платежа' ELSE 'есть платёж' END
           AS payment_state,
       COALESCE(s.tracking_no, '—') AS tracking_no,
       CASE WHEN s.order_id IS NULL THEN 'нет отгрузки' ELSE 'есть отгрузка' END
           AS shipment_state
FROM orders o
LEFT JOIN (
    SELECT order_id, SUM(amount) AS amount
    FROM payments
    GROUP BY order_id
) p ON p.order_id = o.id
LEFT JOIN (
    SELECT order_id, MAX(tracking_no) AS tracking_no
    FROM shipments
    GROUP BY order_id
) s ON s.order_id = o.id
ORDER BY o.id
LIMIT :limit;

-- 6. ГРУППИРОВКА: выручка по категориям без отменённых заказов.
-- @params: min_revenue
SELECT cat.name AS category,
       COUNT(DISTINCT o.id) AS orders_count,
       SUM(oi.quantity) AS units,
       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue
FROM order_items oi
JOIN orders o ON o.id = oi.order_id
JOIN products p ON p.id = oi.product_id
JOIN categories cat ON cat.id = p.category_id
WHERE o.status <> 'cancelled'
GROUP BY cat.id, cat.name
HAVING SUM(oi.quantity * oi.unit_price) >= :min_revenue
ORDER BY revenue DESC, category;

-- 7. ГРУППИРОВКА: число заказов, число позиций и средний чек по статусам.
SELECT o.status,
       COUNT(DISTINCT o.id) AS orders_count,
       COUNT(oi.id) AS lines_count,
       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS amount,
       ROUND(
           SUM(oi.quantity * oi.unit_price) / NULLIF(COUNT(DISTINCT o.id), 0),
           2
       ) AS avg_order_amount
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
GROUP BY o.status
ORDER BY o.status;

-- 8. ГРУППИРОВКА: продажи и доля отменённых по месяцам.
--    Знаменатель доли задан явно: net_revenue + cancelled_revenue.
WITH monthly AS (
    SELECT strftime('%Y-%m', o.created_at) AS month,
           COUNT(DISTINCT o.id) AS orders_count,
           SUM(CASE WHEN o.status <> 'cancelled'
                    THEN oi.quantity * oi.unit_price ELSE 0 END) AS net_revenue,
           SUM(CASE WHEN o.status = 'cancelled'
                    THEN oi.quantity * oi.unit_price ELSE 0 END) AS cancelled_revenue
    FROM orders o
    JOIN order_items oi ON oi.order_id = o.id
    GROUP BY strftime('%Y-%m', o.created_at)
)
SELECT month,
       orders_count,
       ROUND(net_revenue, 2) AS net_revenue,
       ROUND(cancelled_revenue, 2) AS cancelled_revenue,
       ROUND(
           100.0 * cancelled_revenue / NULLIF(net_revenue + cancelled_revenue, 0),
           2
       ) AS cancelled_share_pct
FROM monthly
ORDER BY month;

-- 9. EXISTS: покупатели, у которых есть хотя бы один отменённый заказ.
SELECT c.id, c.full_name, c.email
FROM customers c
WHERE EXISTS (
    SELECT 1
    FROM orders o
    WHERE o.customer_id = c.id AND o.status = 'cancelled'
)
ORDER BY c.id;

-- 10. NOT EXISTS: товары, которые ни разу не входили в заказ.
SELECT p.id, p.sku, p.name, p.is_active
FROM products p
WHERE NOT EXISTS (
    SELECT 1
    FROM order_items oi
    WHERE oi.product_id = p.id
)
ORDER BY p.id;

-- 11. ИЗМЕНЕНИЕ: повысить цену активных товаров категории на коэффициент.
--     В демонстрационном режиме main.py откатывает это изменение, если не указан --commit.
-- @params: category_code, factor
UPDATE products
SET price = ROUND(price * :factor, 2)
WHERE is_active = 1
  AND category_id = (SELECT id FROM categories WHERE code = :category_code);

-- 12. ИЗМЕНЕНИЕ: отменить ещё не оплаченный заказ и зафиксировать время отмены.
--     Условия status = 'created' и NOT EXISTS завершённого платежа делают
--     повторный запуск безопасным (0 строк).
-- @params: order_no, cancelled_at
UPDATE orders
SET status = 'cancelled',
    cancelled_at = :cancelled_at,
    updated_at = :cancelled_at
WHERE order_no = :order_no
  AND status = 'created'
  AND NOT EXISTS (
      SELECT 1 FROM payments p
      WHERE p.order_id = orders.id AND p.status = 'completed'
  );

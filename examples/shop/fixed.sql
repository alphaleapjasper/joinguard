WITH items AS (
  SELECT order_id, SUM(quantity) AS qty FROM order_items GROUP BY order_id
)
SELECT SUM(o.total_cents) / 100.0 AS revenue,
       SUM(items.qty) AS items_sold
FROM orders o
JOIN items ON items.order_id = o.id
JOIN customers c ON c.id = o.customer_id
WHERE o.status = 'paid' AND c.is_test = 0
  AND o.created_at >= '2026-11-01' AND o.created_at < '2026-12-01'

SELECT SUM(o.total_cents) / 100.0 AS revenue,
       SUM(i.quantity) AS items_sold
FROM orders o
JOIN order_items i ON i.order_id = o.id
JOIN customers c ON c.id = o.customer_id
WHERE o.status = 'Paid'
  AND o.created_at >= '2026-11-01' AND o.created_at < '2026-12-01'

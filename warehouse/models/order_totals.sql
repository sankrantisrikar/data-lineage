WITH basket AS (
  SELECT order_id, sum(revenue) AS gross, sum(cost) AS cost
  FROM order_lines
  GROUP BY order_id
)
SELECT
  o.order_id,
  o.customer_id,
  o.ordered_on,
  b.gross,
  b.gross - coalesce(r.refunded, 0) AS net,
  net - b.cost AS margin,
  coalesce(p.paid, 0) AS paid
FROM orders_clean AS o
JOIN basket AS b ON b.order_id = o.order_id
LEFT JOIN payments_by_order AS p ON p.order_id = o.order_id
LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id

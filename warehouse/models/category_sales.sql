WITH sold AS (
  SELECT l.category, sum(l.revenue) AS revenue, sum(l.quantity) AS units
  FROM order_lines AS l
  SEMI JOIN orders_clean AS o ON o.order_id = l.order_id
  GROUP BY l.category
)
SELECT category, revenue, units, rank() OVER (ORDER BY revenue DESC) AS place
FROM sold

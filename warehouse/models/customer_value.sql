WITH numbered AS (
  SELECT
    customer_id,
    net,
    row_number() OVER (PARTITION BY customer_id ORDER BY ordered_on, order_id) AS order_number
  FROM order_totals
)
SELECT
  c.customer_id,
  c.country,
  count(*) AS orders,
  sum(n.net) AS lifetime,
  sum(n.net) FILTER (WHERE n.order_number = 1) AS first_order
FROM numbered AS n
JOIN raw_customers AS c ON c.customer_id = n.customer_id
GROUP BY c.customer_id, c.country

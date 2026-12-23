WITH per_day AS (
  SELECT ordered_on AS day, count(*) AS orders, sum(net) AS revenue, sum(margin) AS margin
  FROM order_totals
  GROUP BY 1
)
SELECT
  day,
  orders,
  revenue,
  margin,
  avg(revenue) OVER (ORDER BY day ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) AS week_average
FROM per_day

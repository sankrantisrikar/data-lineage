WITH traffic AS (
  SELECT channel, sum(visitors) AS visitors FROM raw_visits GROUP BY channel
), bought AS (
  SELECT channel, count(*) AS orders FROM orders_clean GROUP BY channel
)
SELECT channel, t.visitors, b.orders, 100.0 * b.orders / t.visitors AS percent_buying
FROM traffic AS t
LEFT JOIN bought AS b USING (channel)

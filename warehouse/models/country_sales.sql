SELECT
  country,
  count(*) AS customers,
  sum(lifetime) AS revenue,
  avg(CASE WHEN orders > 1 THEN 1.0 ELSE 0.0 END) AS repeat_share
FROM customer_value
GROUP BY country

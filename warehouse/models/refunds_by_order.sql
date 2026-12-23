SELECT order_id, sum(amount) AS refunded
FROM raw_refunds
GROUP BY order_id

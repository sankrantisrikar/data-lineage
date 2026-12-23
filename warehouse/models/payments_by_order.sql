SELECT order_id, sum(amount) AS paid
FROM raw_payments
WHERE state = 'settled'
GROUP BY order_id

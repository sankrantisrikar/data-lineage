SELECT order_id, customer_id, ordered_on, channel
FROM raw_orders
WHERE status <> 'cancelled'

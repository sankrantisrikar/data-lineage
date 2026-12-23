SELECT order_id, ordered_on, gross - paid AS owed
FROM order_totals
WHERE paid < gross

SELECT
  i.order_id,
  p.category,
  i.quantity,
  i.quantity * i.unit_price AS revenue,
  i.quantity * p.unit_cost AS cost
FROM raw_order_items AS i
JOIN raw_products AS p USING (product_id)

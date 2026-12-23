-- Expected lineage, written by reading the SQL, before the engine existed.
-- "all" lists columns that filter every output. A column that is also a value for an output counts there as a value only.

-- name: plain_columns
SELECT id, amount FROM orders
-- id = value: orders.id
-- amount = value: orders.amount

-- name: where_only_filters
SELECT sum(amount) AS total FROM orders WHERE status = 'a' AND day > 3
-- total = value: orders.amount
-- all = filter: orders.status, orders.day

-- name: swapped_aliases
SELECT amount AS id, id AS amount FROM orders WHERE amount > 2
-- id = value: orders.amount
-- amount = value: orders.id
-- all = filter: orders.amount

-- name: arithmetic_and_functions
SELECT amount * 2 + day AS mixed, upper(status) AS label, 7 AS seven FROM orders
-- mixed = value: orders.amount, orders.day
-- label = value: orders.status
-- seven = none

-- name: case_condition_is_a_value
SELECT id, CASE WHEN status = 'a' THEN amount ELSE 0 END AS open_amount FROM orders
-- id = value: orders.id
-- open_amount = value: orders.status, orders.amount

-- name: group_by_column
SELECT status, count(*) AS n, max(day) AS last_day FROM orders GROUP BY status
-- status = value: orders.status
-- n = none
-- last_day = value: orders.day
-- all = filter: orders.status

-- name: group_by_position_and_having
SELECT customer_id, sum(amount) AS total FROM orders GROUP BY 1 HAVING count(DISTINCT product_id) > 1
-- customer_id = value: orders.customer_id
-- total = value: orders.amount
-- all = filter: orders.customer_id, orders.product_id

-- name: having_means_the_alias
SELECT customer_id, max(amount) AS day FROM orders GROUP BY customer_id HAVING day > 3
-- customer_id = value: orders.customer_id
-- day = value: orders.amount
-- all = filter: orders.customer_id, orders.amount

-- name: where_means_the_column
SELECT amount AS day, id FROM orders WHERE day > 3
-- day = value: orders.amount
-- id = value: orders.id
-- all = filter: orders.day

-- name: alias_used_in_next_column
SELECT amount + 1 AS bigger, bigger * day AS product FROM orders
-- bigger = value: orders.amount
-- product = value: orders.amount, orders.day

-- name: order_by_without_limit
SELECT id, amount FROM orders ORDER BY day
-- id = value: orders.id
-- amount = value: orders.amount

-- name: order_by_with_limit_uses_the_alias
SELECT id, -amount AS day FROM orders ORDER BY day, id LIMIT 3
-- id = value: orders.id
-- day = value: orders.amount
-- all = filter: orders.amount, orders.id

-- name: distinct_compares_whole_rows
SELECT DISTINCT status, product_id FROM orders
-- status = value: orders.status
-- product_id = value: orders.product_id
-- all = filter: orders.status, orders.product_id

-- name: distinct_on
SELECT DISTINCT ON (customer_id) id, amount FROM orders ORDER BY customer_id, day DESC, id
-- id = value: orders.id
-- amount = value: orders.amount
-- all = filter: orders.customer_id, orders.day, orders.id

-- name: inner_join
SELECT o.id, c.name FROM orders o JOIN customers c ON o.customer_id = c.id
-- id = value: orders.id
-- name = value: customers.name
-- all = filter: orders.customer_id, customers.id

-- name: join_same_names_everywhere
SELECT p.name, c.name AS customer, o.id
FROM orders AS o
JOIN customers AS c ON c.id = o.customer_id
JOIN products AS p ON p.id = o.product_id
WHERE p.category = 'a'
-- name = value: products.name
-- customer = value: customers.name
-- id = value: orders.id
-- all = filter: customers.id, orders.customer_id, products.id, orders.product_id, products.category

-- name: unqualified_columns_in_a_join
SELECT region, sum(price) AS spent
FROM orders JOIN customers ON customer_id = customers.id JOIN products ON product_id = products.id
GROUP BY region
-- region = value: customers.region
-- spent = value: products.price
-- all = filter: orders.customer_id, customers.id, orders.product_id, products.id, customers.region

-- name: self_join
SELECT c.name, r.name AS referrer FROM customers c LEFT JOIN customers r ON c.referrer_id = r.id
-- name = value: customers.name
-- referrer = value: customers.name
-- all = filter: customers.referrer_id, customers.id

-- name: using_takes_the_left_column
SELECT customer_id, o.amount, e.score FROM orders o JOIN events e USING (customer_id)
-- customer_id = value: orders.customer_id
-- amount = value: orders.amount
-- score = value: events.score
-- all = filter: orders.customer_id, events.customer_id

-- name: full_join_using_takes_both
SELECT customer_id, count(*) AS n FROM orders FULL JOIN events USING (customer_id) GROUP BY customer_id
-- customer_id = value: orders.customer_id, events.customer_id
-- n = none
-- all = filter: orders.customer_id, events.customer_id

-- name: semi_join
SELECT name FROM customers SEMI JOIN orders ON orders.customer_id = customers.id AND orders.amount > 5
-- name = value: customers.name
-- all = filter: orders.customer_id, customers.id, orders.amount

-- name: cross_join_has_no_filter
SELECT c.name, p.price FROM customers c CROSS JOIN products p
-- name = value: customers.name
-- price = value: products.price

-- name: comma_join
SELECT o.amount, r.amount AS returned FROM orders o, refunds r WHERE o.id = r.order_id
-- amount = value: orders.amount
-- returned = value: refunds.amount
-- all = filter: orders.id, refunds.order_id

-- name: cte_renames
WITH big AS (SELECT id AS order_key, amount AS id FROM orders WHERE status = 'b')
SELECT id, order_key FROM big
-- id = value: orders.amount
-- order_key = value: orders.id
-- all = filter: orders.status

-- name: cte_unused_column_does_not_count
WITH base AS (SELECT id, amount, day AS unused FROM orders)
SELECT sum(amount) AS total FROM base
-- total = value: orders.amount

-- name: cte_hides_a_table
WITH customers AS (SELECT customer_id AS id, status AS name FROM orders)
SELECT id, name FROM customers
-- id = value: orders.customer_id
-- name = value: orders.status

-- name: cte_chain_filter_becomes_value
WITH a AS (SELECT customer_id, sum(amount) AS total FROM orders GROUP BY customer_id),
     b AS (SELECT customer_id, total, customer_id * 10 AS code FROM a WHERE total > 5)
SELECT code, total FROM b
-- code = value: orders.customer_id
-- total = value: orders.amount
-- all = filter: orders.customer_id, orders.amount

-- name: cte_column_list
WITH t(k, v) AS (SELECT day, amount FROM orders)
SELECT k, v FROM t WHERE v > 1
-- k = value: orders.day
-- v = value: orders.amount
-- all = filter: orders.amount

-- name: cte_used_twice
WITH per_day AS (SELECT day, sum(amount) AS total FROM orders GROUP BY day)
SELECT cur.day, cur.total - prev.total AS growth
FROM per_day cur LEFT JOIN per_day prev ON prev.day = cur.day - 1
-- day = value: orders.day
-- growth = value: orders.amount
-- all = filter: orders.day

-- name: subquery_in_from
SELECT s.region, s.n FROM (SELECT region, count(*) AS n FROM customers WHERE tier > 1 GROUP BY region) AS s WHERE s.n > 1
-- region = value: customers.region
-- n = none
-- all = filter: customers.tier, customers.region

-- name: scalar_subquery_filters_only_its_column
SELECT o.id, (SELECT max(r.amount) FROM refunds r WHERE r.order_id = o.id) AS refunded FROM orders o
-- id = value: orders.id
-- refunded = value: refunds.amount; filter: refunds.order_id, orders.id

-- name: exists_only_filters
SELECT name FROM customers c WHERE EXISTS (SELECT amount FROM orders o WHERE o.customer_id = c.id AND o.status = 'a')
-- name = value: customers.name
-- all = filter: orders.customer_id, customers.id, orders.status

-- name: in_subquery
SELECT sum(amount) AS total FROM orders WHERE product_id IN (SELECT id FROM products WHERE category = 'a')
-- total = value: orders.amount
-- all = filter: orders.product_id, products.id, products.category

-- name: correlated_name_shadows_outer
SELECT c.id, (SELECT count(*) FROM events WHERE id > 2 AND customer_id = c.id) AS n FROM customers c
-- id = value: customers.id
-- n = filter: events.id, events.customer_id, customers.id

-- name: union_all_by_position
SELECT id, amount FROM orders UNION ALL SELECT day, order_id FROM refunds WHERE reason = 'c'
-- id = value: orders.id, refunds.day
-- amount = value: orders.amount, refunds.order_id
-- all = filter: refunds.reason

-- name: union_distinct_compares_rows
SELECT day, amount FROM orders UNION SELECT day, amount FROM refunds
-- day = value: orders.day, refunds.day
-- amount = value: orders.amount, refunds.amount
-- all = filter: orders.day, refunds.day, orders.amount, refunds.amount

-- name: except_right_side_only_filters
SELECT id FROM customers EXCEPT SELECT customer_id FROM orders WHERE amount > 4
-- id = value: customers.id
-- all = filter: orders.customer_id, orders.amount

-- name: intersect_right_side_only_filters
SELECT id, tier FROM customers INTERSECT SELECT customer_id, day FROM orders
-- id = value: customers.id
-- tier = value: customers.tier
-- all = filter: customers.id, customers.tier, orders.customer_id, orders.day

-- name: star_one_table
SELECT * FROM refunds WHERE amount > 1
-- order_id = value: refunds.order_id
-- amount = value: refunds.amount
-- reason = value: refunds.reason
-- day = value: refunds.day
-- all = filter: refunds.amount

-- name: star_with_using
SELECT * FROM (SELECT id AS order_id, status FROM orders) JOIN refunds USING (order_id)
-- order_id = value: orders.id
-- status = value: orders.status
-- amount = value: refunds.amount
-- reason = value: refunds.reason
-- day = value: refunds.day
-- all = filter: orders.id, refunds.order_id

-- name: star_of_one_side_exclude
SELECT p.* EXCLUDE (price, category), o.amount FROM products p JOIN orders o ON o.product_id = p.id
-- id = value: products.id
-- name = value: products.name
-- amount = value: orders.amount
-- all = filter: orders.product_id, products.id

-- name: star_through_a_cte
WITH t AS (SELECT *, amount * 2 AS twice FROM orders WHERE day > 1)
SELECT twice, status FROM t
-- twice = value: orders.amount
-- status = value: orders.status
-- all = filter: orders.day

-- name: window_keys_choose_rows
SELECT id, sum(amount) OVER (PARTITION BY customer_id ORDER BY day, id) AS running FROM orders
-- id = value: orders.id
-- running = value: orders.amount; filter: orders.customer_id, orders.day, orders.id

-- name: rank_has_no_value
SELECT name, row_number() OVER (PARTITION BY category ORDER BY price DESC, id) AS place FROM products
-- name = value: products.name
-- place = filter: products.category, products.price, products.id

-- name: qualify_filters_every_column
SELECT customer_id, amount FROM orders QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY day DESC, id) = 1
-- customer_id = value: orders.customer_id
-- amount = value: orders.amount
-- all = filter: orders.customer_id, orders.day, orders.id

-- name: window_alias_filtered_outside
SELECT customer_id, amount FROM (
  SELECT customer_id, amount, rank() OVER (ORDER BY score_day) AS r
  FROM (SELECT customer_id, amount, day AS score_day FROM orders)
) WHERE r <= 2
-- customer_id = value: orders.customer_id
-- amount = value: orders.amount
-- all = filter: orders.day

-- name: aggregate_filter_clause
SELECT customer_id, sum(score) FILTER (WHERE kind = 'a') AS a_score, count(*) AS n FROM events GROUP BY customer_id
-- customer_id = value: events.customer_id
-- a_score = value: events.score; filter: events.kind
-- n = none
-- all = filter: events.customer_id

-- name: ordered_aggregate
SELECT customer_id, string_agg(kind, ',' ORDER BY day, id) AS kinds FROM events GROUP BY customer_id
-- customer_id = value: events.customer_id
-- kinds = value: events.kind; filter: events.day, events.id
-- all = filter: events.customer_id

-- name: revenue_report
WITH paid AS (
  SELECT id, customer_id, amount FROM orders WHERE status <> 'c'
), returned AS (
  SELECT order_id, sum(amount) AS amount FROM refunds GROUP BY order_id
), net AS (
  SELECT p.customer_id, p.amount - coalesce(r.amount, 0) AS amount
  FROM paid p LEFT JOIN returned r ON r.order_id = p.id
)
SELECT c.region, sum(n.amount) AS revenue, count(DISTINCT n.customer_id) AS buyers
FROM net n JOIN customers c ON c.id = n.customer_id
WHERE c.tier >= 1
GROUP BY c.region
-- region = value: customers.region
-- revenue = value: orders.amount, refunds.amount
-- buyers = value: orders.customer_id
-- all = filter: orders.status, refunds.order_id, orders.id, customers.id, orders.customer_id, customers.tier, customers.region

-- name: best_product_per_region
WITH sales AS (
  SELECT c.region, o.product_id, sum(o.amount) AS amount
  FROM orders o JOIN customers c ON c.id = o.customer_id
  GROUP BY 1, 2
), ranked AS (
  SELECT *, row_number() OVER (PARTITION BY region ORDER BY amount DESC, product_id) AS place FROM sales
)
SELECT r.region, p.name, r.amount FROM ranked r JOIN products p ON p.id = r.product_id WHERE place = 1
-- region = value: customers.region
-- name = value: products.name
-- amount = value: orders.amount
-- all = filter: customers.id, orders.customer_id, customers.region, orders.product_id, orders.amount, products.id

-- name: mixed_activity_feed
WITH feed AS (
  SELECT customer_id, day, 'order' AS source, amount AS size FROM orders
  UNION ALL
  SELECT customer_id, day, kind, score FROM events WHERE score > 0
)
SELECT c.name, f.source, max(f.size) AS largest
FROM feed f JOIN customers c ON c.id = f.customer_id
WHERE f.day BETWEEN 1 AND 6
GROUP BY c.name, f.source
-- name = value: customers.name
-- source = value: events.kind
-- largest = value: orders.amount, events.score
-- all = filter: events.score, customers.id, orders.customer_id, events.customer_id, orders.day, events.day, customers.name, events.kind

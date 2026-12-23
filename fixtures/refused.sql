-- Queries that must be refused, with the error type and where it must point:
-- at the word that causes the refusal, or at the name that cannot be found.

-- name: recursive_cte
-- expect: Unsupported 1:6
WITH RECURSIVE t AS (SELECT id FROM customers UNION ALL SELECT id + 1 FROM t WHERE id < 5) SELECT id FROM t

-- name: natural_join
-- expect: Unsupported 2:1
SELECT status FROM orders
NATURAL JOIN refunds

-- name: lateral_join
-- expect: Unsupported 1:43
SELECT c.name, t.amount FROM customers c, LATERAL (SELECT amount FROM orders WHERE customer_id = c.id) t

-- name: pivot
-- expect: Unsupported 1:51
SELECT * FROM (SELECT status, amount FROM orders) PIVOT (sum(amount) FOR status IN ('a', 'b'))

-- name: unnest
-- expect: Unsupported 1:15
SELECT v FROM unnest([1, 2, 3]) AS t(v)

-- name: table_function
-- expect: Unsupported 1:15
SELECT * FROM read_csv('orders.csv')

-- name: values_list
-- expect: Unsupported 1:16
SELECT x FROM (VALUES (1), (2)) AS t(x)

-- name: rollup
-- expect: Unsupported 1:58
SELECT status, sum(amount) AS total FROM orders GROUP BY ROLLUP (status)

-- name: group_by_all
-- expect: Unsupported 1:49
SELECT status, sum(amount) AS total FROM orders GROUP BY ALL

-- name: named_window
-- expect: Unsupported 1:54
SELECT id, sum(amount) OVER w AS running FROM orders WINDOW w AS (ORDER BY day)

-- name: unknown_function
-- expect: Unsupported 1:12
SELECT id, my_macro(amount) AS secret FROM orders

-- name: table_sample
-- expect: Unsupported 1:16
SELECT id FROM orders TABLESAMPLE 10 PERCENT

-- name: star_replace
-- expect: Unsupported 1:8
SELECT * REPLACE (amount * 2 AS amount) FROM orders

-- name: union_by_name
-- expect: Unsupported 1:28
SELECT id, day FROM orders UNION BY NAME SELECT day, id FROM events

-- name: whole_row_as_a_value
-- expect: Unresolved 1:8
SELECT orders FROM orders

-- name: from_first
-- expect: Unsupported 1:1
FROM orders

-- name: update_statement
-- expect: Unsupported 1:1
UPDATE orders SET amount = 0

-- name: two_statements
-- expect: Unsupported 2:1
SELECT id FROM orders;
SELECT id FROM customers

-- name: two_outputs_with_one_name
-- expect: Unsupported 1:14
SELECT o.id, c.id FROM orders o JOIN customers c ON c.id = o.customer_id

-- name: syntax_error
-- expect: Unsupported 1:24
SELECT id FROM (orders WHERE

-- name: unknown_table
-- expect: Unresolved 1:15
SELECT x FROM mystery

-- name: unknown_column
-- expect: Unresolved 1:12
SELECT id, colour FROM orders

-- name: unknown_qualified_column
-- expect: Unresolved 2:3
SELECT
  o.colour FROM orders o

-- name: ambiguous_column
-- expect: Unresolved 1:8
SELECT amount FROM orders o JOIN refunds r ON r.order_id = o.id

-- name: cte_out_of_scope
-- expect: Unresolved 1:78
SELECT a.id FROM (WITH t AS (SELECT id FROM orders) SELECT id FROM t) a JOIN t ON t.id = a.id

-- name: sibling_subquery_not_visible
-- expect: Unresolved 1:86
SELECT a.id FROM (SELECT id FROM orders) a JOIN (SELECT id FROM customers WHERE id > a.id) b ON b.id = a.id

-- name: alias_used_before_it_is_defined
-- expect: Unresolved 1:8
SELECT later + 1 AS early, id AS later FROM orders

-- name: union_of_different_widths
-- expect: Unresolved 1:28
SELECT id, day FROM orders UNION ALL SELECT id FROM events

-- The plant shop's invented source data: 60 days ending on 2026-06-30. No real people or orders.
-- draw(row, salt) is a repeatable random number from 0 to 1. "$seed" is replaced before running.
CREATE OR REPLACE MACRO draw(row_number, salt) AS (hash(row_number, salt, $seed) % 1000003) / 1000003.0;

CREATE OR REPLACE TABLE raw_customers AS
SELECT i AS customer_id,
       ['Norway', 'Kenya', 'Chile', 'Japan'][1 + CAST(floor(4 * draw(i, 'country') ^ 1.4) AS INTEGER)] AS country,
       DATE '2026-06-30' - CAST(floor(400 * draw(i, 'joined')) AS INTEGER) AS joined_on
FROM range(1, 501) AS r(i);

CREATE OR REPLACE TABLE raw_products AS
SELECT i AS product_id,
       ['ferns', 'cacti', 'orchids', 'tools'][1 + i % 4] AS category,
       CAST(2 + i % 7 + floor(3 * draw(i, 'cost')) AS INTEGER) AS unit_cost
FROM range(1, 41) AS r(i);

CREATE OR REPLACE TABLE raw_orders AS
SELECT i AS order_id,
       1 + CAST(floor(500 * draw(i, 'customer')) AS INTEGER) AS customer_id,
       DATE '2026-05-02' + CAST(floor((i - 1) / 40) AS INTEGER) AS ordered_on,
       CASE WHEN draw(i, 'status') < 0.06 THEN 'cancelled' ELSE 'complete' END AS status,
       ['web', 'app', 'store'][1 + CAST(floor(3 * draw(i, 'channel')) AS INTEGER)] AS channel
FROM range(1, 2401) AS r(i);

CREATE OR REPLACE TABLE raw_order_items AS
SELECT o.order_id,
       1 + CAST(floor(40 * draw(o.order_id * 10 + n, 'product')) AS INTEGER) AS product_id,
       1 + CAST(floor(3 * draw(o.order_id * 10 + n, 'quantity')) AS INTEGER) AS quantity,
       product_id % 7 + 6 + CAST(floor(4 * draw(o.order_id * 10 + n, 'price')) AS INTEGER) AS unit_price
FROM raw_orders AS o, range(1, 4) AS r(n)
WHERE n = 1 OR draw(o.order_id * 10 + n, 'more') < 0.4;

CREATE OR REPLACE TABLE raw_payments AS
SELECT o.order_id AS payment_id, o.order_id,
       CASE WHEN draw(o.order_id, 'short') < 0.05 THEN sum(i.quantity * i.unit_price) - 3
            ELSE sum(i.quantity * i.unit_price) END AS amount,
       CASE WHEN draw(o.order_id, 'state') < 0.04 THEN 'failed' ELSE 'settled' END AS state,
       any_value(o.ordered_on) AS paid_on
FROM raw_orders AS o JOIN raw_order_items AS i ON i.order_id = o.order_id
GROUP BY o.order_id;

CREATE OR REPLACE TABLE raw_refunds AS
SELECT order_id, 1 + CAST(floor(8 * draw(order_id, 'refund')) AS INTEGER) AS amount, ordered_on AS refunded_on
FROM raw_orders WHERE draw(order_id, 'refunded') < 0.12;

CREATE OR REPLACE TABLE raw_visits AS
SELECT DATE '2026-05-02' + CAST(d AS INTEGER) AS visited_on, channel,
       150 + CAST(floor(60 * draw(d * 10 + c, 'visits')) AS INTEGER) AS visitors
FROM range(0, 60) AS r(d), (SELECT unnest(['web', 'app', 'store']) AS channel, unnest([1, 2, 3]) AS c) AS channels;

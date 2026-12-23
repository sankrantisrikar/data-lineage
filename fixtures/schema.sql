CREATE TABLE orders (id INTEGER, customer_id INTEGER, product_id INTEGER, amount INTEGER, status VARCHAR, day INTEGER);
CREATE TABLE customers (id INTEGER, name VARCHAR, region VARCHAR, tier INTEGER, referrer_id INTEGER);
CREATE TABLE products (id INTEGER, name VARCHAR, category VARCHAR, price INTEGER);
CREATE TABLE refunds (order_id INTEGER, amount INTEGER, reason VARCHAR, day INTEGER);
CREATE TABLE events (id INTEGER, customer_id INTEGER, kind VARCHAR, day INTEGER, score INTEGER);

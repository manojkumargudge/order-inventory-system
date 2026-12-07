-- Load once into an empty disposable database at revision 9e88bca32c57.
BEGIN;

INSERT INTO users (username, email, full_name, hashed_password, is_active, is_superuser, role)
SELECT 'legacy-' || n, 'legacy-' || n || '@example.com', 'Synthetic User',
       'fixture-disabled', false, false, 'CUSTOMER'
FROM generate_series(1, 80) n;

INSERT INTO products (name, description, price, stock)
SELECT 'legacy-sku-' || n, 'Synthetic product', 3.19, n % 100
FROM generate_series(1, 500) n;

INSERT INTO orders (user_id, total_amount, status)
SELECT (n % 80) + 1, 9.57,
       (ARRAY['PENDING', 'CONFIRMED', 'SHIPPED', 'DELIVERED', 'CANCELLED'])[(n % 5) + 1]::orderstatus
FROM generate_series(1, 2000) n;

INSERT INTO order_items (order_id, product_id, quantity, price)
SELECT id, (id % 500) + 1, 2, 3.19 FROM orders
UNION ALL
SELECT id, ((id + 1) % 500) + 1, 1, 3.19 FROM orders;

INSERT INTO payments (order_id, amount, status, payment_method)
SELECT id, total_amount,
       CASE WHEN status = 'CONFIRMED' THEN 'PENDING' ELSE 'SUCCESS' END::paymentstatus, 'simulation'
FROM orders WHERE status IN ('CONFIRMED', 'SHIPPED', 'DELIVERED');

INSERT INTO inventory_transactions (product_id, quantity, transaction_type, remarks)
SELECT id, 10, 'PURCHASE', 'Synthetic restock' FROM products;

COMMIT;

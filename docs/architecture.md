# Architecture and transaction rules

FastAPI routes validate inputs and enforce the caller's role or resource ownership. Services own transaction boundaries. SQLAlchemy repositories issue PostgreSQL queries and use the same request-scoped session. Database constraints protect inventory and monetary values even when another client writes directly.

## Locks and rollback

- Order creation reserves the optional idempotency key before locking products. It sums duplicate product quantities before checking availability, then preserves the submitted line items. Product locks are acquired in ascending primary key order. Orders, line items, decremented stock and the key commit together.
- Cancellation locks the order first, checks the current state, then locks its products in ascending order. It restores each product's aggregate quantity once and fails an outstanding simulated payment in the same transaction. An existing successful simulation must be refunded first.
- Payment creation and status writes both take an order lock before reading or changing payment state. A unique constraint on payments.order_id enforces one payment per order. A failed or refunded payment is terminal. API status actions simulate operator decisions.
- Manual inventory transactions, administrative restocking, product stock updates and product deletion lock the relevant product before mutation. An absolute stock update sets the quantity in its place in the serialized write order. It should be used for reconciliation against a trusted count.
- Idempotency keys are scoped by user and operation. A concurrent insert with the same key waits for the original transaction. A rollback releases the key for retry. The hash captures the validated request and payment order ID. Successful keys currently have no automatic expiry.

## Reliability

The readiness probe checks that PostgreSQL can resolve the idempotency table. Liveness checks the process. The API configures bounds for pool size, checkout, connect, statement and lock timeouts. Size the per-process pool against the PostgreSQL connection budget and ECS maximum replica count. Graceful shutdown disposes the pool after requests drain. Prometheus scrapes each application process separately. The app does not automatically retry mutations. Clients can safely retry order and payment creation with their original key.

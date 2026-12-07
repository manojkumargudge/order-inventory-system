# Order & Inventory Management System

A FastAPI backend for product catalogs, customer profiles, stock reservations and simulated payments. PostgreSQL owns inventory and payment consistency across API replicas. Customers see their own orders and payments. Administrators manage products, stock, fulfillment and simulated payment states.

## Architecture

```mermaid
flowchart LR
    Client[Customer or administrator] --> Ingress[TLS ingress]
    Ingress --> API[FastAPI on ECS]
    API --> Auth[JWT and database roles]
    API --> Services[Order, inventory and payment services]
    Auth --> DB[(PostgreSQL)]
    Services --> DB
    API --> Ops[JSON logs and Prometheus metrics]
    CI[Jenkins release job] --> Migration[One-off Alembic task]
    Migration --> DB
    Migration --> API
```

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as API
    participant P as PostgreSQL
    C->>A: POST /orders with Idempotency-Key
    A->>P: Look up active user and reserve key
    A->>P: Lock requested products by ascending ID
    A->>P: Validate aggregate quantities and compute Decimal total
    alt Stock available
        A->>P: Write order and lines, decrement stock, record result
        A->>P: Commit
        A-->>C: 201 with persisted order
    else Stock or write failure
        A->>P: Roll back stock, order and key
        A-->>C: Error response
    end
```

```mermaid
sequenceDiagram
    participant C as Customer
    participant A as API
    participant P as PostgreSQL
    C->>A: PATCH /orders/id/cancel
    A->>P: Lock owned order
    A->>P: Validate pending order and inspect payment
    A->>P: Lock products by ascending ID
    A->>P: Restore stock and record cancellation
    A->>P: Fail pending simulated payment and commit
    A-->>C: 200 with cancelled order
```

```mermaid
erDiagram
    USERS ||--o| CUSTOMERS : has_profile
    USERS ||--o{ ORDERS : places
    USERS ||--o{ IDEMPOTENCY_KEYS : scopes
    ORDERS ||--|{ ORDER_ITEMS : contains
    ORDERS ||--o| PAYMENTS : has_simulated_payment
    PRODUCTS ||--o{ ORDER_ITEMS : appears_in
    PRODUCTS ||--o{ INVENTORY_TRANSACTIONS : records_manual_movement
```

## Local development

Use Docker Compose with a new local signing key. Run the following in PowerShell.

```powershell
$env:COMPOSE_SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
docker compose up --build
```

Open the local [OpenAPI documentation](http://localhost:8000/docs). Compose waits for PostgreSQL, runs migrations in a one-off container, then starts the API. The database uses an isolated Docker volume.

For a native setup, install Python 3.14 and create an empty local PostgreSQL database. Copy [.env.example](.env.example) to .env, update DATABASE_URL, and fill SECRET_KEY with the output of the same Python command above. Environment variables override .env. If your shell already defines DEBUG for another program, set it to false before starting the API.

```sh
python -m venv .venv
# Activate the virtual environment for your shell before continuing.
python -m pip install -r requirements-dev.txt
alembic upgrade head
uvicorn src.main:app --no-access-log
```

Public registration creates a CUSTOMER account. To provision the first administrator in a disposable local database, register the account and run the following as the database operator using its actual username.

```sql
UPDATE users SET role = 'ADMIN' WHERE username = 'local-admin';
```

## API

All business routes use the /api/v1 prefix. Authenticate using the bearer token from the form-encoded login endpoint.

| Route | Access and behavior |
| --- | --- |
| POST /auth/register and POST /auth/login | Public, rate limited |
| GET /auth/me and /customers/me routes | Active account, own record |
| GET /products and GET /products/{id} | Active account, product listing supports filters and pagination |
| Product writes, stock updates and POST /inventory/transactions | Administrator |
| POST /orders and GET /orders | Active account, own orders |
| GET /orders/{id} and PATCH /orders/{id}/cancel | Owner, cancellation while pending |
| PATCH /orders/{id}/status | Administrator, state transitions validated |
| POST /payments/{order_id} and payment reads | Order owner |
| PATCH /payments/{id}/success, /failed or /refund | Administrator, simulated transitions only |
| /admin routes | Administrator |
| GET /health/live, /health/ready and /metrics | Operational endpoints. Limit metrics exposure at ingress. |

```sh
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"username":"local-buyer","email":"buyer@example.com","full_name":"Local Buyer","password":"local-example-password"}'

curl -X POST http://localhost:8000/api/v1/auth/login \
  --data-urlencode 'username=local-buyer' --data-urlencode 'password=local-example-password'

curl -X POST http://localhost:8000/api/v1/orders \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: checkout-001' -d '{"items":[{"product_id":1,"quantity":1}]}'

curl -X POST http://localhost:8000/api/v1/payments/1 \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: payment-001' -d '{"payment_method":"card"}'
```

Order lists and the four low-stock and out-of-stock lists accept page and page_size. They default to page 1 and 50 records, and allow at most 100 records per page. Existing list responses remain JSON arrays. The main product catalog keeps its existing default of 10 records. Use successive pages to read beyond the first response. Offset pages can shift when concurrent writes change the collection.

Set TOKEN from login and substitute IDs from actual API responses. Create the example product as an administrator before placing an order. Reusing a creation key with the same payload returns the original resource, including its current state. Reusing it with a changed payload returns 409. Keys are optional for compatibility and strongly recommended for clients that retry. Product prices, payment amounts and dashboard monetary values now serialize as decimal strings. The legacy /health path still reports liveness.

## Validation

```sh
ruff check .
mypy src
# Point DATABASE_URL and TEST_DATABASE_URL at the same disposable PostgreSQL database.
alembic upgrade head
alembic check
python -m pytest --cov=src --cov-branch --cov-report=term-missing
python -m pip_audit -r requirements.txt --progress-spinner off
python -m bandit -r src alembic ecs
gitleaks git --redact=100
```

Without TEST_DATABASE_URL, pytest runs the unit and middleware tests and skips PostgreSQL tests. Run the full suite with Compose using a separate project and volume.

```sh
docker compose -p inventory-test run --rm tests
docker compose -p inventory-test --profile test down --volumes
```

See the [verification record](docs/production-readiness.md) for measured results and remaining release gates.

## CI/CD and operations

GitHub Actions checks pull requests with Ruff, mypy, PostgreSQL migrations, pytest, branch coverage, pip-audit, Bandit, Gitleaks and Trivy. Jenkins validates PostgreSQL and builds the image. An explicitly enabled main-branch release pushes an immutable image to ECR, runs one migration task, verifies its exit status and updates the ECS service. See [deployment and rollback](docs/deployment.md).

The API exposes database readiness, bounded connection pooling, request and correlation IDs, JSON request logs and Prometheus counters and histograms. TLS, ingress rate limits and restricted metrics access belong at the deployment boundary. See [security](docs/security.md) and [architecture](docs/architecture.md) for details.

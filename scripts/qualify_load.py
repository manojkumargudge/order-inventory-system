"""Run local concurrent ASGI requests against migrated, disposable PostgreSQL."""

import asyncio
import json
import math
import os
from collections import Counter
from decimal import Decimal
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select


async def run() -> None:
    url = os.environ.get("TEST_DATABASE_URL", "")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "postgresql+asyncpg"
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or not parsed.path.startswith("/inventory_qualification")
    ):
        raise SystemExit(
            "Set TEST_DATABASE_URL to a migrated local inventory_qualification database."
        )

    os.environ.update(
        DATABASE_URL=url,
        APP_NAME="Qualification",
        APP_VERSION="local",
        SECRET_KEY="qualification-" * 3,
        DEBUG="false",
        ENVIRONMENT="test",
    )

    from src.core.enums import UserRole
    from src.core.security import create_access_token, hash_password
    from src.db.session import AsyncSessionLocal, engine
    from src.main import app
    from src.models.inventory_transaction import InventoryTransaction
    from src.models.order_item import OrderItem
    from src.models.product import Product
    from src.models.user import User

    run_id = uuid4().hex
    async with AsyncSessionLocal.begin() as db:
        password_hash = hash_password(uuid4().hex)
        buyer = User(
            username=f"load-c-{run_id}",
            email=f"{run_id}-c@example.com",
            full_name="Load Customer",
            hashed_password=password_hash,
            role=UserRole.CUSTOMER,
        )
        admin = User(
            username=f"load-a-{run_id}",
            email=f"{run_id}-a@example.com",
            full_name="Load Admin",
            hashed_password=password_hash,
            role=UserRole.ADMIN,
        )
        db.add_all([buyer, admin])
    tokens = {
        user.role: {
            "Authorization": f"Bearer {create_access_token(user.username, user.role.value)}"
        }
        for user in (buyer, admin)
    }
    concurrency = 16

    async def scenario(
        client, name: str, starting_stock: int, orders: int, adjustments: int
    ):
        async with AsyncSessionLocal.begin() as db:
            product = Product(
                name=f"load-{name}-{run_id}",
                price=Decimal("12.34"),
                stock=starting_stock,
            )
            db.add(product)

        active = peak = 0

        def checkout(*args):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)

        def checkin(*args):
            nonlocal active
            active -= 1

        pool = engine.sync_engine.pool
        event.listen(pool, "checkout", checkout)
        event.listen(pool, "checkin", checkin)
        slots = asyncio.Semaphore(concurrency)

        async def request(operation: str, index: int):
            async with slots:
                started = perf_counter()
                if operation == "order":
                    response = await client.post(
                        "/api/v1/orders",
                        json={"items": [{"product_id": product.id, "quantity": 1}]},
                        headers={
                            **tokens[UserRole.CUSTOMER],
                            "Idempotency-Key": f"{run_id}-{name}-{index}",
                        },
                    )
                else:
                    response = await client.post(
                        "/api/v1/inventory/transactions",
                        json={
                            "product_id": product.id,
                            "quantity": 1,
                            "transaction_type": "ADJUSTMENT",
                        },
                        headers=tokens[UserRole.ADMIN],
                    )
                return (
                    operation,
                    response.status_code,
                    (perf_counter() - started) * 1000,
                )

        operations = [("order", i) for i in range(orders)]
        for index in range(adjustments):
            operations.insert(
                index * (orders // adjustments + 1), ("adjustment", index)
            )
        started = perf_counter()
        try:
            results = await asyncio.gather(
                *(request(*operation) for operation in operations)
            )
            elapsed = perf_counter() - started
        finally:
            event.remove(pool, "checkout", checkout)
            event.remove(pool, "checkin", checkin)

        counts = Counter((operation, status) for operation, status, _ in results)
        latencies = sorted(latency for _, _, latency in results)
        accepted_orders = counts["order", 201]
        accepted_adjustments = counts["adjustment", 201]
        async with AsyncSessionLocal() as db:
            actual_stock = await db.scalar(
                select(Product.stock).where(Product.id == product.id)
            )
            stored_units = await db.scalar(
                select(func.coalesce(func.sum(OrderItem.quantity), 0)).where(
                    OrderItem.product_id == product.id
                )
            )
            inventory_units = await db.scalar(
                select(func.coalesce(func.sum(InventoryTransaction.quantity), 0)).where(
                    InventoryTransaction.product_id == product.id
                )
            )
        assert stored_units == accepted_orders
        assert inventory_units == accepted_adjustments == adjustments
        assert actual_stock == starting_stock + adjustments - stored_units
        assert accepted_orders == min(orders, starting_stock + adjustments)
        assert counts["order", 400] == orders - accepted_orders
        print(
            json.dumps(
                {
                    "scenario": name,
                    "requests": len(operations),
                    "concurrency": concurrency,
                    "requests_per_second": round(len(operations) / elapsed, 1),
                    **{
                        f"p{p}_ms": round(
                            latencies[math.ceil(len(latencies) * p / 100) - 1], 1
                        )
                        for p in (50, 95, 99)
                    },
                    "responses": {
                        f"{op}:{status}": num
                        for (op, status), num in sorted(counts.items())
                    },
                    "peak_pool_checkouts": peak,
                    "stock_start": starting_stock,
                    "stock_end": actual_stock,
                }
            )
        )

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://qualification"
        ) as client:
            await scenario(client, "contended_orders", 60, 120, 0)
            await scenario(client, "mixed_orders_and_adjustments", 200, 240, 100)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())

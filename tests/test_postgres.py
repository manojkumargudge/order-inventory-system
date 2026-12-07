import asyncio
import os
from collections import Counter
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.core.enums import UserRole
from src.db.session import AsyncSessionLocal
from src.main import app
from src.models.user import User
from src.repositories.order_repository import OrderRepository

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="Set TEST_DATABASE_URL to a disposable migrated PostgreSQL database.",
)
API = "/api/v1"


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def account(client, *, admin=False):
    name = f"u-{uuid4().hex}"
    credentials = {"username": name, "password": "fixture-only-password"}
    response = await client.post(
        f"{API}/auth/register",
        json={**credentials, "email": f"{name}@example.com", "full_name": "Integration User", "role": "ADMIN"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "CUSTOMER"
    user_id = response.json()["id"]
    if admin:
        async with AsyncSessionLocal.begin() as db:
            user = await db.get(User, user_id)
            user.role = UserRole.ADMIN
    token = await client.post(f"{API}/auth/login", data=credentials)
    assert token.status_code == 200, token.text
    return {"Authorization": f"Bearer {token.json()['access_token']}"}, user_id, credentials


@pytest_asyncio.fixture
async def users(client):
    admin, _, _ = await account(client, admin=True)
    buyer, _, _ = await account(client)
    other, _, _ = await account(client)
    return admin, buyer, other


async def product(client, admin, stock=1):
    response = await client.post(
        f"{API}/products",
        json={"name": f"p-{uuid4().hex}", "stock": stock, "price": "12.34"},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def stock(client, auth, product_id):
    response = await client.get(f"{API}/products/{product_id}", headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["stock"]


def item(product_id, quantity=1):
    return {"product_id": product_id, "quantity": quantity}


async def order(client, auth, *items, key=None):
    headers = auth if key is None else {**auth, "Idempotency-Key": key}
    return await client.post(f"{API}/orders", json={"items": items}, headers=headers)


async def payment(client, auth, order_id, key=None, method="card"):
    headers = auth if key is None else {**auth, "Idempotency-Key": key}
    return await client.post(f"{API}/payments/{order_id}", json={"payment_method": method}, headers=headers)


async def test_auth_rbac_and_inactive_account(client):
    buyer, user_id, credentials = await account(client)
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    assert (await client.get(f"{API}/auth/me", headers=buyer)).json()["id"] == user_id
    assert (await client.get(f"{API}/admin/orders", headers=buyer)).status_code == 403
    async with AsyncSessionLocal.begin() as db:
        user = await db.get(User, user_id)
        assert user.hashed_password.startswith("$argon2id$")
        user.is_active = False
    assert (await client.post(f"{API}/auth/login", data=credentials)).status_code == 401
    assert (await client.get(f"{API}/auth/me", headers=buyer)).status_code == 401


async def test_product_crud_and_validation(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin)
    url = f"{API}/products/{pid}"
    assert (await client.put(url, json={"stock": 3}, headers=buyer)).status_code == 403
    assert (await client.put(url, json={"price": "0.001"}, headers=admin)).status_code == 422
    assert (await client.put(url, json={"stock": None}, headers=admin)).status_code == 400
    updated = await client.put(url, json={"price": "10.19", "stock": 3}, headers=admin)
    assert updated.status_code == 200, updated.text
    assert updated.json()["price"] == "10.19"
    assert await stock(client, buyer, pid) == 3
    assert (await client.delete(url, headers=admin)).status_code == 200
    assert (await client.get(url, headers=buyer)).status_code == 404


async def test_ownership_and_status_control(client, users):
    admin, buyer, other = users
    pid = await product(client, admin)
    created = await order(client, buyer, item(pid))
    assert created.status_code == 201, created.text
    oid = created.json()["id"]
    url = f"{API}/orders/{oid}"
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.patch(f"{url}/cancel", headers=other)).status_code == 404
    assert (await client.patch(f"{url}/status?new_status=CONFIRMED", headers=buyer)).status_code == 403
    assert (await payment(client, other, oid)).status_code == 404
    pay = await payment(client, buyer, oid)
    assert pay.status_code == 201, pay.text
    pay_id = pay.json()["id"]
    assert pay.json()["amount"] == "12.34"
    assert (await client.get(f"{API}/payments/{pay_id}", headers=buyer)).json() == pay.json()
    assert (await client.get(f"{API}/payments/order/{oid}", headers=buyer)).json() == pay.json()
    unauthorized = await client.get(f"{API}/payments/{pay_id}", headers=other)
    missing = await client.get(f"{API}/payments/2147483647", headers=other)
    assert unauthorized.status_code == missing.status_code == 404
    assert unauthorized.json() == missing.json()
    assert (await client.get(f"{API}/payments/order/{oid}", headers=other)).status_code == 404
    for operation in ("success?transaction_id=fixture", "failed", "refund"):
        assert (await client.patch(f"{API}/payments/{pay_id}/{operation}", headers=buyer)).status_code == 403
    forbidden = await client.post(
        f"{API}/inventory/transactions",
        json={"product_id": pid, "quantity": 5, "transaction_type": "PURCHASE"}, headers=buyer,
    )
    assert forbidden.status_code == 403
    assert (await client.delete(f"{API}/products/{pid}", headers=admin)).status_code == 409


async def test_duplicate_items_and_insufficient_inventory(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin, stock=3)
    response = await order(client, buyer, item(pid, 2), item(pid, 2))
    assert response.status_code == 400
    assert await stock(client, buyer, pid) == 3
    response = await order(client, buyer, item(pid, 2), item(pid))
    assert response.status_code == 201, response.text
    assert response.json()["total_amount"] == "37.02"
    assert len(response.json()["order_items"]) == 2
    assert await stock(client, buyer, pid) == 0


async def test_concurrent_final_stock_purchase(client, users):
    admin, buyer, other = users
    pid = await product(client, admin)
    responses = await asyncio.gather(order(client, buyer, item(pid)), order(client, other, item(pid)))
    assert Counter(response.status_code for response in responses) == {201: 1, 400: 1}
    assert await stock(client, buyer, pid) == 0


async def test_concurrent_cancel_restores_stock_once(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin, stock=3)
    response = await order(client, buyer, item(pid), item(pid, 2))
    oid = response.json()["id"]
    pay = await payment(client, buyer, oid)
    path = f"{API}/orders/{oid}/cancel"
    results = await asyncio.gather(client.patch(path, headers=buyer), client.patch(path, headers=buyer))
    assert Counter(result.status_code for result in results) == {200: 1, 400: 1}, [r.text for r in results]
    assert await stock(client, buyer, pid) == 3
    assert len(next(r.json()["order_items"] for r in results if r.status_code == 200)) == 2
    current = await client.get(f"{API}/payments/{pay.json()['id']}", headers=buyer)
    assert current.json()["status"] == "FAILED"


async def test_concurrent_administrative_stock_adjustments(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin)
    manual = client.post(
        f"{API}/inventory/transactions",
        json={"product_id": pid, "quantity": 4, "transaction_type": "ADJUSTMENT"}, headers=admin,
    )
    restock = client.patch(f"{API}/admin/products/{pid}/restock?quantity=3", headers=admin)
    increase = client.patch(f"{API}/products/{pid}/stock/increase", headers=admin, json={"quantity": 2})
    purchase = order(client, buyer, item(pid))
    results = await asyncio.gather(manual, restock, increase, purchase)
    assert [result.status_code for result in results] == [201, 200, 200, 201], [r.text for r in results]
    assert await stock(client, buyer, pid) == 9
    path = f"{API}/products/{pid}/stock/decrease"
    decreases = await asyncio.gather(*(
        client.patch(path, json={"quantity": 9}, headers=admin) for _ in range(2)
    ))
    assert Counter(result.status_code for result in decreases) == {200: 1, 400: 1}
    assert await stock(client, buyer, pid) == 0


async def test_order_idempotency_replay_conflict_and_rollback(client, users):
    admin, buyer, other = users
    pid = await product(client, admin, stock=4)
    first, replay = await asyncio.gather(*(
        order(client, buyer, item(pid), key="create-order") for _ in range(2)
    ))
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    conflict = await order(client, buyer, item(pid, 2), key="create-order")
    assert conflict.status_code == 409
    unrelated = await order(client, other, item(pid), key="create-order")
    assert unrelated.status_code == 201 and unrelated.json()["id"] != first.json()["id"]
    assert (await order(client, buyer, item(pid, 5), key="rolled-back")).status_code == 400
    assert (await order(client, buyer, item(pid), key="rolled-back")).status_code == 201
    assert await stock(client, buyer, pid) == 1


async def test_payment_idempotency_and_duplicate_creation(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin, stock=2)
    created = await order(client, buyer, item(pid))
    oid = created.json()["id"]
    first, replay = await asyncio.gather(*(
        payment(client, buyer, oid, key="pay") for _ in range(2)
    ))
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    assert (await payment(client, buyer, oid, key="pay", method="bank")).status_code == 409
    second_order = await order(client, buyer, item(pid))
    oid = second_order.json()["id"]
    assert (await payment(client, buyer, oid, key="pay")).status_code == 409
    duplicates = await asyncio.gather(*(payment(client, buyer, oid) for _ in range(2)))
    assert Counter(result.status_code for result in duplicates) == {201: 1, 409: 1}


async def test_order_and_payment_transitions(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin)
    created = await order(client, buyer, item(pid))
    oid = created.json()["id"]
    status_url = f"{API}/orders/{oid}/status"
    assert (await client.patch(f"{status_url}?new_status=SHIPPED", headers=admin)).status_code == 400
    assert (await client.patch(f"{status_url}?new_status=CONFIRMED", headers=admin)).status_code == 200
    initiated = await payment(client, buyer, oid)
    pay = f"{API}/payments/{initiated.json()['id']}"
    assert (await client.patch(f"{pay}/refund", headers=admin)).status_code == 409
    assert (await client.patch(f"{pay}/success?transaction_id=simulation", headers=admin)).status_code == 200
    assert (await client.patch(f"{pay}/failed", headers=admin)).status_code == 409
    assert (await client.patch(f"{status_url}?new_status=CANCELLED", headers=admin)).status_code == 400
    assert (await client.patch(f"{pay}/refund", headers=admin)).status_code == 200
    assert (await client.patch(f"{status_url}?new_status=CANCELLED", headers=admin)).status_code == 200
    assert (await client.patch(f"{status_url}?new_status=CONFIRMED", headers=admin)).status_code == 400
    assert await stock(client, buyer, pid) == 1


async def test_partial_write_rolls_back_on_database_constraint(client, users, monkeypatch):
    admin, buyer, _ = users
    first = await product(client, admin)
    second = await product(client, admin)
    original = OrderRepository.create_order_item

    async def create_bad_second_item(self, order_item):
        if order_item.product_id == second:
            order_item.quantity = 0
        return await original(self, order_item)

    monkeypatch.setattr(OrderRepository, "create_order_item", create_bad_second_item)
    assert (await order(client, buyer, item(first), item(second), key="retry")).status_code == 409
    assert await stock(client, buyer, first) == 1
    assert await stock(client, buyer, second) == 1
    assert (await client.get(f"{API}/orders", headers=buyer)).json() == []
    monkeypatch.setattr(OrderRepository, "create_order_item", original)
    assert (await order(client, buyer, item(first), item(second), key="retry")).status_code == 201


@pytest.mark.parametrize("field,value", [("stock", "-1"), ("price", "'NaN'"), ("price", "0")])
async def test_database_product_constraints(client, users, field, value):
    admin, _, _ = users
    pid = await product(client, admin)
    async with AsyncSessionLocal() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text(f"UPDATE products SET {field} = {value} WHERE id = :id"), {"id": pid})
        await db.rollback()


async def test_postgres_is_ready(client):
    response = await client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_inventory_outflow_and_stock_views(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin, stock=2)
    endpoint = f"{API}/inventory/transactions"
    payload = {"product_id": pid, "quantity": 2, "transaction_type": "DAMAGED"}
    assert (await client.post(endpoint, json=payload, headers=admin)).status_code == 201
    assert (await client.post(endpoint, json=payload, headers=admin)).status_code == 400
    assert await stock(client, buyer, pid) == 0
    assert (await client.get(f"{API}/products/2147483648", headers=buyer)).status_code == 422
    included = await client.get(f"{API}/products?in_stock=false&page_size=100", headers=buyer)
    assert included.status_code == 200 and all(p["stock"] == 0 for p in included.json())
    dashboard = await client.get(f"{API}/admin/dashboard", headers=admin)
    assert dashboard.status_code == 200
    assert isinstance(dashboard.json()["total_revenue"], str)


async def test_concurrent_payment_success_and_cancellation_are_consistent(client, users):
    admin, buyer, _ = users
    pid = await product(client, admin)
    created = await order(client, buyer, item(pid))
    oid = created.json()["id"]
    initiated = await payment(client, buyer, oid)
    pay = f"{API}/payments/{initiated.json()['id']}"
    order_path = f"{API}/orders/{oid}"
    success, cancel = await asyncio.gather(
        client.patch(f"{pay}/success?transaction_id=simulation", headers=admin),
        client.patch(f"{order_path}/cancel", headers=buyer),
    )
    current = await client.get(pay, headers=buyer)
    if success.status_code == 200:
        assert cancel.status_code == 400
        assert current.json()["status"] == "SUCCESS"
        assert await stock(client, buyer, pid) == 0
    else:
        assert success.status_code == 409
        assert cancel.status_code == 200
        assert current.json()["status"] == "FAILED"
        assert await stock(client, buyer, pid) == 1


async def test_order_collection_pages_preserve_ownership_and_order(client, users):
    admin, buyer, other = users
    pid = await product(client, admin, stock=3)
    first = await order(client, buyer, item(pid))
    second = await order(client, buyer, item(pid))
    third = await order(client, other, item(pid))
    assert first.status_code == second.status_code == third.status_code == 201
    for route, headers, expected in (
        ("/orders", buyer, [second.json()["id"], first.json()["id"]]),
        ("/admin/orders", admin, [third.json()["id"], second.json()["id"]]),
    ):
        for page, expected_id in enumerate(expected, 1):
            response = await client.get(f"{API}{route}?page={page}&page_size=1", headers=headers)
            assert response.status_code == 200
            assert [row["id"] for row in response.json()] == [expected_id]
        invalid = await client.get(f"{API}{route}?page=0&page_size=101", headers=headers)
        assert invalid.status_code == 422
    empty = await client.get(f"{API}/orders?page=3&page_size=1", headers=buyer)
    assert empty.status_code == 200 and empty.json() == []


async def test_stock_collection_pages_are_bounded_and_disjoint(client, users):
    admin, buyer, _ = users
    await product(client, admin, stock=0)
    await product(client, admin, stock=0)
    for prefix, headers in (("/products", buyer), ("/admin/inventory", admin)):
        for suffix in ("low-stock", "out-of-stock"):
            route = f"{API}{prefix}/{suffix}"
            first = await client.get(f"{route}?page=1&page_size=1", headers=headers)
            second = await client.get(f"{route}?page=2&page_size=1", headers=headers)
            assert first.status_code == second.status_code == 200
            assert len(first.json()) == len(second.json()) == 1
            assert first.json()[0]["id"] != second.json()[0]["id"]
            assert (await client.get(f"{route}?page_size=101", headers=headers)).status_code == 422

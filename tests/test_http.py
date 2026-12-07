import asyncio
from datetime import timedelta

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from src.core.config import settings
from src.core.security import create_access_token, decode_access_token
from src.main import app
from src.services.order_status_service import OrderStatusService
from src.core.enums import OrderStatus


@pytest.mark.parametrize("missing", ["exp", "sub", "role"])
def test_jwt_requires_claims(missing):
    claims = decode_access_token(create_access_token("customer", "CUSTOMER"))
    del claims[missing]
    token = jwt.encode(claims, settings.secret_key, algorithm=settings.algorithm)
    with pytest.raises(jwt.MissingRequiredClaimError):
        decode_access_token(token)


def test_expired_token_is_rejected():
    token = create_access_token("customer", "CUSTOMER", timedelta(seconds=-5))
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


def test_order_transition_matrix():
    assert OrderStatusService.can_transition(OrderStatus.CONFIRMED, OrderStatus.SHIPPED)
    assert OrderStatusService.can_transition(OrderStatus.CONFIRMED, OrderStatus.CANCELLED)
    assert not OrderStatusService.can_transition(OrderStatus.DELIVERED, OrderStatus.CANCELLED)
    assert not OrderStatusService.can_transition(OrderStatus.CANCELLED, OrderStatus.CONFIRMED)


async def test_request_ids_security_headers_and_metrics():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health/live", headers={"X-Correlation-ID": "checkout.123"})
        assert response.status_code == 200
        assert response.headers["X-Correlation-ID"] == "checkout.123"
        assert len(response.headers["X-Request-ID"]) == 32
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        response = await client.get("/health", headers={"X-Correlation-ID": "sensitive value"})
        assert response.headers["X-Correlation-ID"] == response.headers["X-Request-ID"]
        metrics = (await client.get("/metrics")).text
        assert "inventory_http_requests_total" in metrics
        assert "inventory_http_request_seconds_bucket" in metrics


async def test_readiness_is_unavailable_when_database_is_down(monkeypatch):
    from src import main

    class OfflineEngine:
        def connect(self):
            raise ConnectionRefusedError

    monkeypatch.setattr(main, "engine", OfflineEngine())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health/live")).status_code == 200
        response = await client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}


async def test_auth_rate_limit_and_request_validation_redaction(monkeypatch):
    monkeypatch.setattr(settings, "auth_requests_per_minute", 1)
    transport = ASGITransport(app=app, client=("127.0.0.13", 0))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        invalid = await client.post("/api/v1/auth/register", json={"password": "hidden"})
        assert invalid.status_code == 422
        assert "hidden" not in invalid.text
        limited = await client.post("/api/v1/auth/login", data={})
        assert limited.status_code == 429
        assert limited.headers["Retry-After"] == "60"


async def test_chunked_request_body_limit(monkeypatch):
    monkeypatch.setattr(settings, "request_body_limit_bytes", 1024)

    async def chunks():
        yield b"x" * 700
        await asyncio.sleep(0)
        yield b"y" * 400

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/orders", content=chunks())
        assert response.status_code == 413

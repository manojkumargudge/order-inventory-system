import json
import logging
import re
from asyncio import timeout
from time import monotonic
from uuid import uuid4

from prometheus_client import Counter, Histogram
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.core.config import settings

logger = logging.getLogger("inventory.http")


def configure_request_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.handlers[:] = [handler]
    logger.setLevel(settings.log_level.upper())
    logger.propagate = False

REQUESTS = Counter("inventory_http_requests", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("inventory_http_request_seconds", "HTTP request latency", ["method", "route"])
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
AUTH_PATHS = {"/api/v1/auth/login", "/api/v1/auth/register"}
CORRELATION = re.compile(r"[A-Za-z0-9._-]{1,64}")


class RequestMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.window = -1
        self.auth_counts: dict[str, int] = {}
        self.auth_total = 0

    def auth_allowed(self, scope: Scope) -> bool:
        window = int(monotonic() // 60)
        if window != self.window:
            self.window = window
            self.auth_counts.clear()
            self.auth_total = 0

        client = scope.get("client")
        ip = client[0] if client else "unknown"
        count = self.auth_counts.get(ip, 0)
        if count >= settings.auth_requests_per_minute or self.auth_total >= settings.auth_total_requests_per_minute:
            return False
        self.auth_counts[ip] = count + 1
        self.auth_total += 1
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started_at = monotonic()
        request_id = uuid4().hex
        supplied_id = Headers(scope=scope).get("x-correlation-id", "")
        correlation_id = supplied_id if CORRELATION.fullmatch(supplied_id) else request_id
        scope.setdefault("state", {}).update(request_id=request_id, correlation_id=correlation_id)
        status = 500
        response_started = False

        async def send_response(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Correlation-ID"] = correlation_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                if settings.production:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        async def reject(code: int, detail: str, headers: dict[str, str] | None = None) -> None:
            await JSONResponse({"detail": detail}, code, headers=headers)(scope, receive, send_response)

        try:
            if scope["method"] == "POST" and scope["path"].rstrip("/") in AUTH_PATHS:
                if not self.auth_allowed(scope):
                    await reject(429, "Too many authentication requests.", {"Retry-After": "60"})
                    return

            body = bytearray()
            try:
                async with timeout(10):
                    while True:
                        chunk = await receive()
                        if chunk["type"] == "http.disconnect":
                            status = 499
                            return
                        if len(body) + len(chunk.get("body", b"")) > settings.request_body_limit_bytes:
                            await reject(413, "Request body too large.")
                            return
                        body.extend(chunk.get("body", b""))
                        if not chunk.get("more_body", False):
                            break
            except TimeoutError:
                await reject(408, "Request body timeout.")
                return

            delivered = False

            async def buffered_receive() -> Message:
                nonlocal delivered
                if delivered:
                    return await receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, buffered_receive, send_response)
        except Exception as exc:
            logger.error(json.dumps({
                "event": "request_error", "request_id": request_id,
                "error_type": type(exc).__name__,
            }))
            if response_started:
                # Leave an incomplete response for the server to close without logging exception details.
                return
            await reject(500, "Internal server error.")
        finally:
            elapsed = monotonic() - started_at
            route = getattr(scope.get("route"), "path", "unmatched")
            method = scope["method"] if scope["method"] in METHODS else "OTHER"
            REQUESTS.labels(method, route, str(status)).inc()
            LATENCY.labels(method, route).observe(elapsed)
            logger.info(json.dumps({
                "event": "http_request", "method": method, "route": route,
                "status": status, "duration_ms": round(elapsed * 1000, 2),
                "request_id": request_id, "correlation_id": correlation_id,
            }))

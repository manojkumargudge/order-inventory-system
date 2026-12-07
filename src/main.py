from asyncio import timeout
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, TimeoutError as PoolTimeout
from starlette.responses import JSONResponse

from src.api.middleware.observability import RequestMiddleware, configure_request_logging
from src.api.v1.router import api_router
from src.core.config import settings
from src.db.session import engine
from src.repositories.idempotency_repository import IdempotencyConflict


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_request_logging()
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-ID"],
        expose_headers=["X-Request-ID", "X-Correlation-ID"],
    )
app.add_middleware(RequestMiddleware)


@app.exception_handler(IdempotencyConflict)
async def idempotency_conflict(request: Request, exc: IdempotencyConflict):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(IntegrityError)
async def database_conflict(request: Request, exc: IntegrityError):
    return JSONResponse({"detail": "The request conflicts with stored data."}, status_code=409)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    fields = [{"loc": error["loc"][:1], "type": error["type"]} for error in exc.errors()]
    return JSONResponse({"detail": fields}, status_code=422)


@app.get("/", tags=["Root"])
async def root():
    return {"message": f"Welcome to {settings.app_name}"}


@app.get("/health", tags=["Health"])
@app.get("/health/live", tags=["Health"])
async def health():
    return {"status": "healthy", "app": settings.app_name, "version": settings.app_version}


@app.get("/health/ready", tags=["Health"])
async def readiness():
    try:
        async with timeout(3), engine.connect() as connection:
            await connection.execute(text("SELECT 1 FROM idempotency_keys LIMIT 0"))
    except (TimeoutError, PoolTimeout, DBAPIError, OSError):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.include_router(api_router, prefix="/api/v1")

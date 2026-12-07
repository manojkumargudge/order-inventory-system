import os

# Tests never inherit a developer or production database URL from .env.
os.environ.update(
    APP_NAME="Order Inventory Tests",
    APP_VERSION="test",
    ENVIRONMENT="test",
    DEBUG="false",
    ALGORITHM="HS256",
    AUTH_REQUESTS_PER_MINUTE="500",
    AUTH_TOTAL_REQUESTS_PER_MINUTE="1000",
    DATABASE_URL=os.environ.get(
        "TEST_DATABASE_URL", "postgresql+asyncpg://unused@127.0.0.1:1/unused"
    ),
)
os.environ["SECRET_KEY"] = "test-purpose-" * 3

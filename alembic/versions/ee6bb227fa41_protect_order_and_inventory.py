"""Protect order, payment and inventory data and persist idempotency keys."""

import sqlalchemy as sa
from alembic import op

revision = "ee6bb227fa41"
down_revision = "9e88bca32c57"
branch_labels = None
depends_on = None

CHECKS = (
    ("products", "ck_products_stock", "stock >= 0"),
    ("products", "ck_products_price", "price > 0 AND price <= 99999999.99"),
    ("orders", "ck_orders_total_amount", "total_amount BETWEEN 0 AND 99999999.99"),
    ("order_items", "ck_order_items_quantity", "quantity > 0"),
    ("order_items", "ck_order_items_price", "price > 0 AND price <= 99999999.99"),
    ("payments", "ck_payments_amount", "amount BETWEEN 0 AND 99999999.99"),
    ("inventory_transactions", "ck_inventory_transactions_quantity", "quantity > 0"),
)


def upgrade() -> None:
    for table, name, condition in CHECKS:
        op.create_check_constraint(name, table, condition)
    op.create_table(
        "idempotency_keys",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("operation", sa.String(16), primary_key=True),
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("idempotency_keys")
    for table, name, _ in reversed(CHECKS):
        op.drop_constraint(name, table, type_="check")

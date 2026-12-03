"""Create products, orders, receipts and the persistent task queue."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("stock", sa.Integer(), nullable=False),
    )
    op.create_table(
        "rapidkit_tasks",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.Float(), nullable=False),
        sa.Column("lease_until", sa.Float()),
        sa.Column("lease_token", sa.String(32)),
        sa.Column("result", sa.JSON()),
        sa.Column("last_error", sa.String(2000)),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("finished_at", sa.Float()),
    )
    for field in ("name", "status", "available_at"):
        op.create_index(f"ix_rapidkit_tasks_{field}", "rapidkit_tasks", [field])
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("rapidkit_tasks.id"), nullable=False),
    )
    op.create_index("ix_orders_product_id", "orders", ["product_id"])
    op.create_table(
        "receipts",
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), primary_key=True),
        sa.Column("message", sa.String(500), nullable=False),
    )


def downgrade():
    op.drop_table("receipts")
    op.drop_table("orders")
    op.drop_table("rapidkit_tasks")
    op.drop_table("products")

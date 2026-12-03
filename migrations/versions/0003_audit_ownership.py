"""Add audit metadata and ownership without guessing legacy record owners."""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    migrated_at = datetime.now(UTC)
    if op.get_bind().dialect.name != "postgresql":
        # SQLite/MySQL store UTC wall time without a timezone. Do not inherit
        # the database server's local timezone when backfilling legacy data.
        migrated_at = migrated_at.replace(tzinfo=None)
    for name in ("products", "orders", "receipts"):
        op.add_column(name, sa.Column("created_by", sa.String(128), nullable=True))
        op.add_column(name, sa.Column("updated_by", sa.String(128), nullable=True))
        op.add_column(name, sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(name, sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        table = sa.table(
            name,
            sa.column("created_at", sa.DateTime(timezone=True)),
            sa.column("updated_at", sa.DateTime(timezone=True)),
        )
        op.execute(table.update().values(created_at=migrated_at, updated_at=migrated_at))
        with op.batch_alter_table(name) as batch:
            batch.alter_column(
                "created_at", existing_type=sa.DateTime(timezone=True), nullable=False
            )
            batch.alter_column(
                "updated_at", existing_type=sa.DateTime(timezone=True), nullable=False
            )
    for name in ("orders", "receipts", "rapidkit_tasks"):
        op.add_column(name, sa.Column("owner_id", sa.String(128), nullable=True))
        op.create_index(f"ix_{name}_owner_id", name, ["owner_id"])


def downgrade():
    for name in ("orders", "receipts", "rapidkit_tasks"):
        op.drop_index(f"ix_{name}_owner_id", table_name=name)
        with op.batch_alter_table(name) as batch:
            batch.drop_column("owner_id")
    for name in ("receipts", "orders", "products"):
        with op.batch_alter_table(name) as batch:
            for field in ("created_by", "updated_by", "created_at", "updated_at"):
                batch.drop_column(field)

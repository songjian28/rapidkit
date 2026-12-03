"""Add optional local users, roles and role assignments."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "rapidkit_users",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_superuser", sa.Boolean(), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_rapidkit_users_username", "rapidkit_users", ["username"], unique=True)
    op.create_table(
        "rapidkit_roles",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("permissions", sa.JSON(), nullable=False),
    )
    op.create_index("ix_rapidkit_roles_name", "rapidkit_roles", ["name"], unique=True)
    op.create_table(
        "rapidkit_user_roles",
        sa.Column("user_id", sa.String(32), sa.ForeignKey("rapidkit_users.id"), primary_key=True),
        sa.Column("role_id", sa.String(32), sa.ForeignKey("rapidkit_roles.id"), primary_key=True),
    )


def downgrade():
    op.drop_table("rapidkit_user_roles")
    op.drop_table("rapidkit_roles")
    op.drop_table("rapidkit_users")

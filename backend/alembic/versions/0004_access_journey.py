"""Access journey: access requests and password reset tokens (additive only: two new tables).

Revision ID: 0004_access_journey
Revises: 0003_add_identity_sub
Create Date: 2026-12-15

Purely additive. No existing table or column is touched, so the previously deployed code keeps working during the
rollout window. Requires the operator's per-run confirmation before `alembic upgrade` runs against production.
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_access_journey"
down_revision = "0003_add_identity_sub"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = inspector.get_table_names()
    if "auth_access_requests" not in tables:
        op.create_table(
            "auth_access_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("display_name", sa.String(160), nullable=True),
            sa.Column("message", sa.String(1000), nullable=True),
            sa.Column("locale", sa.String(5), nullable=False, server_default="es"),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("decided_by", sa.String(255), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_auth_access_requests_email", "auth_access_requests", ["email"])
        op.create_index("ix_auth_access_requests_status", "auth_access_requests", ["status"])
    if "auth_password_resets" not in tables:
        op.create_table(
            "auth_password_resets",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_auth_password_resets_user_id", "auth_password_resets", ["user_id"])


def downgrade() -> None:
    op.drop_table("auth_password_resets")
    op.drop_table("auth_access_requests")

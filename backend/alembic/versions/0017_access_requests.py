"""Request access + invitations: access_requests table, a purpose on one-time links (RESET | INVITE),
and users.activation_pending for invited users who have not set a password yet.

Revision ID: 0017_access_requests
Revises: 0016_password_reset
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0017_access_requests"
down_revision = "0016_password_reset"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "activation_pending" not in {c["name"] for c in insp.get_columns("users")}:
        op.add_column("users", sa.Column("activation_pending", sa.Boolean(), server_default=sa.false(), nullable=False))
    if "purpose" not in {c["name"] for c in insp.get_columns("password_reset_tokens")}:
        op.add_column("password_reset_tokens", sa.Column("purpose", sa.String(10), server_default="RESET", nullable=False))
    if "access_requests" not in insp.get_table_names():
        op.create_table(
            "access_requests",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("full_name", sa.String(150), nullable=False),
            sa.Column("email", sa.String(150), nullable=False),
            sa.Column("employee_code", sa.String(30)),
            sa.Column("designation", sa.String(100)),
            sa.Column("branch_text", sa.String(100)),
            sa.Column("note", sa.String(300)),
            sa.Column("status", sa.String(10), nullable=False, server_default="PENDING"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("requested_ip", sa.String(45)),
            sa.Column("decided_by_id", sa.Integer(), sa.ForeignKey("users.id")),
            sa.Column("decided_at", sa.DateTime(timezone=True)),
            sa.Column("decision_reason", sa.String(300)),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id")),
        )
        op.create_index("ix_access_requests_email", "access_requests", ["email"])
        op.create_index("ix_access_requests_status", "access_requests", ["status"])


def downgrade() -> None:
    op.drop_index("ix_access_requests_status", table_name="access_requests")
    op.drop_index("ix_access_requests_email", table_name="access_requests")
    op.drop_table("access_requests")
    op.drop_column("password_reset_tokens", "purpose")
    op.drop_column("users", "activation_pending")

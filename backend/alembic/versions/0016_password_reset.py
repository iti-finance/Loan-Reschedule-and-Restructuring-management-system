"""Self-service password reset: emailed one-time links (only their SHA-256 is stored), and
users.tokens_valid_after, so a reset ends every session that was signed in before it.

Revision ID: 0016_password_reset
Revises: 0015_simulation_batches
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0016_password_reset"
down_revision = "0015_simulation_batches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "tokens_valid_after" not in {c["name"] for c in insp.get_columns("users")}:
        op.add_column("users", sa.Column("tokens_valid_after", sa.DateTime(timezone=True), nullable=True))
    if "password_reset_tokens" not in insp.get_table_names():
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("requested_ip", sa.String(45), nullable=True),
        )
        op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_password_reset_tokens_user_id", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
    op.drop_column("users", "tokens_valid_after")

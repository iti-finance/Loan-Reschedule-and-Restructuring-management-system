"""Signed borrower acceptance: the scanned proposal signed by the borrower, uploaded before LMS implementation.

Revision ID: 0010_signed_acceptance
Revises: 0009_state_dedupe
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0010_signed_acceptance"
down_revision = "0009_state_dedupe"
branch_labels = None
depends_on = None

BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _exists() -> bool:
    return "signed_acceptances" in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so a fresh database already has the table.
    if _exists():
        return
    op.create_table(
        "signed_acceptances",
        sa.Column("id", BigId, primary_key=True),
        sa.Column("simulation_id", BigId, sa.ForeignKey("simulations.id"), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(50), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.String(300), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("signed_on", sa.Date()),
        sa.Column("remarks", sa.Text()),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_signed_acceptances_simulation_id", "signed_acceptances", ["simulation_id"])


def downgrade() -> None:
    if _exists():
        op.drop_table("signed_acceptances")

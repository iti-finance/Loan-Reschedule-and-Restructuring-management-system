"""branches.is_active: an inactive (retired) branch keeps its loans and users but gets no new ones.

Revision ID: 0020_branch_active
Revises: 0019_proposal_pdf_head_office
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0020_branch_active"
down_revision = "0019_proposal_pdf_head_office"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "is_active" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("branches")}:
        op.add_column("branches", sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    op.drop_column("branches", "is_active")

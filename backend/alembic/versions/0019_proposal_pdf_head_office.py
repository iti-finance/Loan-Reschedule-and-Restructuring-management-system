"""The borrower proposal PDF is for head office users only: new description for proposal:generate, and the
permission is taken off roles limited to branches (their users could no longer use it).

Revision ID: 0019_proposal_pdf_head_office
Revises: 0018_user_branches
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0019_proposal_pdf_head_office"
down_revision = "0018_user_branches"
branch_labels = None
depends_on = None

CODE = "proposal:generate"


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE permissions SET description = :d WHERE code = :c"),
                 {"d": "Download borrower proposal PDF (head office users only)", "c": CODE})
    bind.execute(sa.text(
        "DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c) "
        "AND role_id IN (SELECT id FROM roles WHERE branch_restricted = :t)"), {"c": CODE, "t": True})


def downgrade() -> None:
    op.get_bind().execute(sa.text("UPDATE permissions SET description = :d WHERE code = :c"),
                          {"d": "Generate borrower proposal PDF", "c": CODE})

"""Allow branch roles to receive the borrower proposal PDF permission.

Revision ID: 0026_proposal_for_branches
Revises: 0025_fresh_loan_after_delete
"""
import sqlalchemy as sa
from alembic import op

revision = "0026_proposal_for_branches"
down_revision = "0025_fresh_loan_after_delete"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().execute(sa.text(
        "UPDATE permissions SET description = :description WHERE code = 'proposal:generate'"),
        {"description": "Download borrower proposal PDF"})


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "DELETE FROM role_permissions WHERE permission_id IN "
        "(SELECT id FROM permissions WHERE code = 'proposal:generate') "
        "AND role_id IN (SELECT id FROM roles WHERE branch_restricted = :restricted)"),
        {"restricted": True})
    bind.execute(sa.text(
        "UPDATE permissions SET description = :description WHERE code = 'proposal:generate'"),
        {"description": "Download borrower proposal PDF (head office users only)"})

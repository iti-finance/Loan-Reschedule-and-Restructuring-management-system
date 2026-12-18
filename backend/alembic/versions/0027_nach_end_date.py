"""Add optional NACH mandate end date to loan accounts."""
import sqlalchemy as sa
from alembic import op

revision = "0027_nach_end_date"
down_revision = "0026_proposal_for_branches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("loan_accounts", sa.Column("nach_end_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("loan_accounts", "nach_end_date")

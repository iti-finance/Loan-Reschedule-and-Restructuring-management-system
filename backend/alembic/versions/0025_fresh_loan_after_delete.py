"""Allow a deleted loan number to be used by a fresh loan record."""
import sqlalchemy as sa
from alembic import op

revision = "0025_fresh_loan_after_delete"
down_revision = "0024_active_login_session"
branch_labels = None
depends_on = None

INDEX = "ix_loan_accounts_loan_account_number"


def upgrade():
    bind = op.get_bind()
    if INDEX in {index["name"] for index in sa.inspect(bind).get_indexes("loan_accounts")}:
        op.drop_index(INDEX, table_name="loan_accounts")
    op.create_index(INDEX, "loan_accounts", ["loan_account_number"], unique=True,
                    postgresql_where=sa.text("is_deleted = false"), sqlite_where=sa.text("is_deleted = 0"))


def downgrade():
    bind = op.get_bind()
    duplicates = bind.scalar(sa.text(
        "SELECT COUNT(*) FROM (SELECT loan_account_number FROM loan_accounts "
        "GROUP BY loan_account_number HAVING COUNT(*) > 1) AS duplicate_numbers"))
    if duplicates:
        raise RuntimeError("Cannot restore global loan number uniqueness while deleted and active records share a number")
    op.drop_index(INDEX, table_name="loan_accounts")
    op.create_index(INDEX, "loan_accounts", ["loan_account_number"], unique=True)

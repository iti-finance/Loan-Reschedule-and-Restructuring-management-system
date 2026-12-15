"""Rename the loan flag and the matching saved bulk simulation criteria."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0023_loan_nach_flag"
down_revision = "0022_security_query_indexes"
branch_labels = None
depends_on = None


def _rename(old, new):
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("loan_accounts")}
    if new in columns:
        # On a fresh install 0001 creates the current model and 0006 adds the old column.
        loans = sa.table("loan_accounts", sa.column(old), sa.column(new))
        bind.execute(loans.update().where(loans.c[new].is_(None)).values({new: loans.c[old]}))
        op.drop_column("loan_accounts", old)
    else:
        op.alter_column("loan_accounts", old, new_column_name=new)

    old_key, new_key = old + "s", new + "s"
    for name in ("simulation_criteria_presets", "simulation_batches"):
        table = sa.table(name, sa.column("id"), sa.column("criteria", sa.JSON().with_variant(JSONB(), "postgresql")))
        for row_id, criteria in bind.execute(sa.select(table.c.id, table.c.criteria)):
            if old_key in criteria:
                criteria[new_key] = criteria.pop(old_key)
                bind.execute(table.update().where(table.c.id == row_id).values(criteria=criteria))


def upgrade():
    _rename("ptc_flag", "nach_flag")


def downgrade():
    _rename("nach_flag", "ptc_flag")

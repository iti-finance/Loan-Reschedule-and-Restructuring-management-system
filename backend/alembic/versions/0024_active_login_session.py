"""Track the active login for each user."""
from alembic import op
import sqlalchemy as sa

revision = "0024_active_login_session"
down_revision = "0023_loan_nach_flag"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    for col in (sa.Column("active_session_id", sa.String(32)), sa.Column("session_expires_at", sa.DateTime(timezone=True))):
        if col.name not in existing:
            op.add_column("users", col)


def downgrade():
    op.drop_column("users", "session_expires_at")
    op.drop_column("users", "active_session_id")

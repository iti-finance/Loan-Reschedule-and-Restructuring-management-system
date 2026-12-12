"""Users sign in with their email: store it lower-case and make it unique.

Revision ID: 0014_user_email_login
Revises: 0013_dashboard_indexes
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = "0014_user_email_login"
down_revision = "0013_dashboard_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("UPDATE users SET email = NULL WHERE email IS NOT NULL AND TRIM(email) = ''")
    op.execute("UPDATE users SET email = LOWER(TRIM(email)) WHERE email IS NOT NULL")
    dupes = bind.execute(sa.text(
        "SELECT email, COUNT(*) FROM users WHERE email IS NOT NULL GROUP BY email HAVING COUNT(*) > 1")).all()
    if dupes:
        listed = ", ".join(f"{e} ({n} users)" for e, n in dupes)
        raise RuntimeError(f"Cannot make email the login ID: these emails are shared by several users: {listed}. "
                           "Give each user a distinct email, then run the migration again.")
    # A fresh database already has it: 0001 builds the baseline from the current models, which declare it.
    op.create_index("ix_users_email", "users", ["email"], unique=True, if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_users_email", table_name="users")

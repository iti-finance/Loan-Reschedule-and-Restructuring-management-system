"""Role management: role description and per-role branch restriction.

Branch restriction used to be hard-wired to the MAKER role code; it is now a
role attribute so administrators can define their own roles.

Revision ID: 0002_role_management
Revises: 0001_initial
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0002_role_management"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("roles")}


def upgrade() -> None:
    # 0001 builds tables from the current models, so on a fresh database the
    # columns may already exist.
    cols = _columns()
    if "description" not in cols:
        op.add_column("roles", sa.Column("description", sa.String(200), nullable=False, server_default=""))
    if "branch_restricted" not in cols:
        op.add_column("roles", sa.Column("branch_restricted", sa.Boolean(), nullable=False,
                                         server_default=sa.false()))
    op.execute("UPDATE roles SET branch_restricted = true WHERE code = 'MAKER'")


def downgrade() -> None:
    op.drop_column("roles", "branch_restricted")
    op.drop_column("roles", "description")

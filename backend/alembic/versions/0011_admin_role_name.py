"""Rename the ADMIN role from 'Administrator' to 'Admin'.

Only the default name is changed: if an administrator already renamed the role to something else, it is kept.

Revision ID: 0011_admin_role_name
Revises: 0010_signed_acceptance
Create Date: 2026-12-04
"""
from alembic import op

revision = "0011_admin_role_name"
down_revision = "0010_signed_acceptance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE roles SET name = 'Admin' WHERE code = 'ADMIN' AND name = 'Administrator'")


def downgrade() -> None:
    op.execute("UPDATE roles SET name = 'Administrator' WHERE code = 'ADMIN' AND name = 'Admin'")

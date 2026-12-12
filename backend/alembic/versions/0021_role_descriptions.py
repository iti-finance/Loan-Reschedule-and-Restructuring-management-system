"""One-line descriptions for the four built-in roles.

Only roles whose description is still empty are filled in: a description an administrator already wrote is kept.

Revision ID: 0021_role_descriptions
Revises: 0020_branch_active
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0021_role_descriptions"
down_revision = "0020_branch_active"
branch_labels = None
depends_on = None

# kept in step with ROLE_DESCRIPTIONS in scripts/seed.py
DESCRIPTIONS = {
    "MAKER": "Creates loan simulations and relief proposals for their branches, and submits them for checking.",
    "CHECKER": "Verifies submitted proposals before they go for approval.",
    "APPROVER": "Approves or rejects checked proposals, and records their implementation in the LMS.",
    "ADMIN": "Full access: manages users, roles, schemes and settings.",
}


def upgrade() -> None:
    stmt = sa.text("UPDATE roles SET description = :d WHERE code = :c AND (description IS NULL OR description = '')")
    for code, text in DESCRIPTIONS.items():
        op.execute(stmt.bindparams(d=text, c=code))


def downgrade() -> None:
    stmt = sa.text("UPDATE roles SET description = NULL WHERE code = :c AND description = :d")
    for code, text in DESCRIPTIONS.items():
        op.execute(stmt.bindparams(d=text, c=code))

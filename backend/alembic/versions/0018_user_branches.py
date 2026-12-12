"""Several branches per user: user_branches holds the branches a user covers besides the home branch
(users.branch_id). Branch-restricted users see the data of all of them.

Revision ID: 0018_user_branches
Revises: 0017_access_requests
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0018_user_branches"
down_revision = "0017_access_requests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "user_branches" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "user_branches",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="CASCADE"), primary_key=True),
        )


def downgrade() -> None:
    op.drop_table("user_branches")

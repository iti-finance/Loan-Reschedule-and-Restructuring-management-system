"""LMS attributes on loan accounts, carried by the new bulk loan upload template.

Spoke branch, vehicle Old/New, manufacturer, loan status, closure date, due day,
EMIs due till date, EMI balance (as reported), NPA flag and NPA sub-class.

Revision ID: 0004_loan_lms_fields
Revises: 0003_segregation_override
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_loan_lms_fields"
down_revision = "0003_segregation_override"
branch_labels = None
depends_on = None

COLUMNS = [
    ("spoke_branch", sa.String(100)),
    ("vehicle_condition", sa.String(10)),
    ("manufacturer", sa.String(100)),
    ("loan_status", sa.String(30)),
    ("closure_date", sa.Date()),
    ("due_day", sa.Integer()),
    ("emis_due", sa.Integer()),
    ("emis_balance", sa.Integer()),
    ("npa_flag", sa.String(10)),
    ("npa_sub_class", sa.String(30)),
]


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so on a fresh
    # database these columns may already exist.
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("loan_accounts")}
    for name, type_ in COLUMNS:
        if name not in existing:
            op.add_column("loan_accounts", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("loan_accounts", name)

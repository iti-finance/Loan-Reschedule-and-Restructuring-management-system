"""EMI counts from the LMS can be partial (e.g. 11.65 EMIs received): store them with 2 decimals.

Affects loan_accounts.emis_paid (Emi_Received_During_The_Period_No_Of_Emi) and
loan_accounts.emis_balance (Emi_Balance_Outstanding_No_Of_Emi).

Revision ID: 0005_emi_counts_decimal
Revises: 0004_loan_lms_fields
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0005_emi_counts_decimal"
down_revision = "0004_loan_lms_fields"
branch_labels = None
depends_on = None

COLUMNS = ("emis_paid", "emis_balance")


def _types() -> dict:
    return {c["name"]: c["type"] for c in sa.inspect(op.get_bind()).get_columns("loan_accounts")}


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so a fresh database is already decimal.
    types = _types()
    for name in COLUMNS:
        if isinstance(types.get(name), sa.Integer):
            op.alter_column("loan_accounts", name, type_=sa.Numeric(10, 2), existing_type=sa.Integer(),
                            postgresql_using=f"{name}::numeric(10,2)")


def downgrade() -> None:
    types = _types()
    for name in COLUMNS:
        if isinstance(types.get(name), sa.Numeric):
            op.alter_column("loan_accounts", name, type_=sa.Integer(), existing_type=sa.Numeric(10, 2),
                            postgresql_using=f"round({name})::integer")

"""Bulk (multi-loan) simulation: batches, their per-loan results, saved criteria, and the simulation:bulk
permission (granted to Administrator and to every role that can already create simulations).

Revision ID: 0015_simulation_batches
Revises: 0014_user_email_login
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015_simulation_batches"
down_revision = "0014_user_email_login"
branch_labels = None
depends_on = None

CODE = "simulation:bulk"
JSON = sa.JSON().with_variant(JSONB(), "postgresql")
MONEY = sa.Numeric(18, 2)
BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _has_batch_column() -> bool:
    return any(c["name"] == "batch_id" for c in sa.inspect(op.get_bind()).get_columns("simulations"))


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so a fresh database already has them.
    if "simulation_batches" not in _tables():
        _create_tables()
    if not _has_batch_column():
        op.add_column("simulations", sa.Column("batch_id", BigId, sa.ForeignKey("simulation_batches.id")))
        op.create_index("ix_simulations_batch_id", "simulations", ["batch_id"])
    _grant()


def _create_tables() -> None:
    op.create_table(
        "simulation_batches",
        sa.Column("id", BigId, primary_key=True),
        sa.Column("batch_ref", sa.String(30), nullable=False, unique=True),
        sa.Column("name", sa.String(150)),
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("criteria", JSON, nullable=False),
        sa.Column("scheme_mode", sa.String(10), nullable=False),
        sa.Column("scheme_version_ids", JSON, nullable=False),
        sa.Column("params", JSON, nullable=False),
        sa.Column("loan_ids", JSON, nullable=False),
        sa.Column("total_loans", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed_loans", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("eligible_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ineligible_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(500)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        _ts("created_at"), _ts("updated_at"),
    )
    op.create_index("ix_simulation_batches_status", "simulation_batches", ["status"])
    op.create_index("ix_simulation_batches_created_by", "simulation_batches", ["created_by"])

    op.create_table(
        "simulation_batch_items",
        sa.Column("id", BigId, primary_key=True),
        sa.Column("batch_id", BigId, sa.ForeignKey("simulation_batches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("loan_account_id", BigId, sa.ForeignKey("loan_accounts.id"), nullable=False),
        sa.Column("scheme_version_id", sa.Integer(), sa.ForeignKey("scheme_versions.id")),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("reasons", JSON, nullable=False),
        sa.Column("params", JSON),
        sa.Column("loan_account_number", sa.String(40), nullable=False),
        sa.Column("customer_name", sa.String(150), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("branch_name", sa.String(100), nullable=False),
        sa.Column("state", sa.String(60)),
        sa.Column("product_code", sa.String(20), nullable=False),
        sa.Column("current_dpd", sa.Integer(), nullable=False),
        sa.Column("principal_outstanding", MONEY, nullable=False),
        sa.Column("overdue_total", MONEY, nullable=False, server_default="0"),
        sa.Column("loan_updated_at", sa.DateTime(timezone=True)),
        sa.Column("data_as_of_date", sa.Date()),
        sa.Column("existing_emi", MONEY),
        sa.Column("proposed_emi", MONEY),
        sa.Column("emi_after_period", MONEY),
        sa.Column("existing_tenure", sa.Integer()),
        sa.Column("proposed_tenure", sa.Integer()),
        sa.Column("additional_interest", MONEY),
        sa.Column("overdue_capitalised", MONEY),
        sa.Column("processing_fee", MONEY),
        sa.Column("proposed_maturity_date", sa.Date()),
        sa.Column("simulation_id", BigId, sa.ForeignKey("simulations.id")),
        sa.Column("promote_note", sa.Text()),
    )
    op.create_index("ix_batch_item_batch_outcome", "simulation_batch_items", ["batch_id", "outcome"])
    op.create_index("ix_simulation_batch_items_loan_account_id", "simulation_batch_items", ["loan_account_id"])
    op.create_index("ix_simulation_batch_items_branch_id", "simulation_batch_items", ["branch_id"])

    op.create_table(
        "simulation_criteria_presets",
        sa.Column("id", BigId, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(300)),
        sa.Column("criteria", JSON, nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default="false"),
        _ts("created_at"), _ts("updated_at"),
    )
    op.create_index("ix_simulation_criteria_presets_name", "simulation_criteria_presets", ["name"])
    op.create_index("ix_simulation_criteria_presets_is_deleted", "simulation_criteria_presets", ["is_deleted"])


def _grant() -> None:
    op.execute(f"""
        INSERT INTO permissions (code, description, created_at, updated_at)
        SELECT '{CODE}', 'Run bulk (multi-loan) simulations and save their results as proposals', now(), now()
        WHERE NOT EXISTS (SELECT 1 FROM permissions WHERE code = '{CODE}')
    """)
    op.execute(f"""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT r.id, p.id FROM roles r, permissions p
        WHERE p.code = '{CODE}'
          AND (r.code = 'ADMIN' OR r.id IN (
                SELECT rp.role_id FROM role_permissions rp JOIN permissions x ON x.id = rp.permission_id
                WHERE x.code = 'simulation:create'))
          AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id)
    """)


def downgrade() -> None:
    op.execute(f"DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = '{CODE}')")
    op.execute(f"DELETE FROM permissions WHERE code = '{CODE}'")
    if _has_batch_column():
        op.drop_index("ix_simulations_batch_id", table_name="simulations")
        op.drop_column("simulations", "batch_id")
    for t in ("simulation_criteria_presets", "simulation_batch_items", "simulation_batches"):
        if t in _tables():
            op.drop_table(t)

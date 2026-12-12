"""Permission to delete (soft-delete) loan accounts.

Granted to the Administrator role, which always holds every permission.
Other roles can be given it from Users > Roles & permissions.

Revision ID: 0007_loan_delete_permission
Revises: 0006_loan_ptc_flag
Create Date: 2026-12-04
"""
from alembic import op

revision = "0007_loan_delete_permission"
down_revision = "0006_loan_ptc_flag"
branch_labels = None
depends_on = None

CODE = "loan:delete"


def upgrade() -> None:
    op.execute(f"""
        INSERT INTO permissions (code, description, created_at, updated_at)
        SELECT '{CODE}', 'Delete loans', now(), now()
        WHERE NOT EXISTS (SELECT 1 FROM permissions WHERE code = '{CODE}')
    """)
    op.execute(f"""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code = 'ADMIN' AND p.code = '{CODE}'
          AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id)
    """)


def downgrade() -> None:
    op.execute(f"""
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT id FROM permissions WHERE code = '{CODE}')
    """)
    op.execute(f"DELETE FROM permissions WHERE code = '{CODE}'")

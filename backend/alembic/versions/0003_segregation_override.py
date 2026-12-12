"""Permission to act as maker, checker and approver on the same proposal.

Granted to the Administrator role, which always holds every permission.
Other roles can be given it from Users > Roles & permissions.

Revision ID: 0003_segregation_override
Revises: 0002_role_management
Create Date: 2026-12-03
"""
from alembic import op

revision = "0003_segregation_override"
down_revision = "0002_role_management"
branch_labels = None
depends_on = None

CODE = "workflow:override_segregation"


def upgrade() -> None:
    op.execute(f"""
        INSERT INTO permissions (code, description, created_at, updated_at)
        SELECT '{CODE}', 'Act as maker, checker and approver on the same proposal', now(), now()
        WHERE NOT EXISTS (SELECT 1 FROM permissions WHERE code = '{CODE}')
    """)
    op.execute(f"""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.code = 'ADMIN' AND p.code = '{CODE}'
          AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id)
    """)


def downgrade() -> None:
    op.execute(f"DELETE FROM permissions WHERE code = '{CODE}'")

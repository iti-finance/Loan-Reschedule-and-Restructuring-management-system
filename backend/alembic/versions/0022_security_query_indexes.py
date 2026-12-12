"""Indexes for rate-limit lookups on auth and audit records.

Revision ID: 0022_security_query_indexes
Revises: 0021_role_descriptions
"""
from alembic import op

revision = "0022_security_query_indexes"
down_revision = "0021_role_descriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_audit_login_ip_created", "audit_logs", ["action", "ip_address", "created_at"])
    op.create_index("ix_reset_user_purpose_created", "password_reset_tokens", ["user_id", "purpose", "created_at"])
    op.create_index("ix_access_request_ip_created", "access_requests", ["requested_ip", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_access_request_ip_created", table_name="access_requests")
    op.drop_index("ix_reset_user_purpose_created", table_name="password_reset_tokens")
    op.drop_index("ix_audit_login_ip_created", table_name="audit_logs")

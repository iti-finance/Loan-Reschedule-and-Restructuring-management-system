"""Indexes for rate-limit lookups on auth and audit records.

Revision ID: 0022_security_query_indexes
Revises: 0021_role_descriptions
"""
from alembic import op
from sqlalchemy import inspect

revision = "0022_security_query_indexes"
down_revision = "0021_role_descriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    indexes = (
        ("ix_audit_login_ip_created", "audit_logs", ["action", "ip_address", "created_at"]),
        ("ix_reset_user_purpose_created", "password_reset_tokens", ["user_id", "purpose", "created_at"]),
        ("ix_access_request_ip_created", "access_requests", ["requested_ip", "created_at"]),
    )
    bind = op.get_bind()
    for name, table, columns in indexes:
        existing = {index["name"] for index in inspect(bind).get_indexes(table)}
        if name not in existing:
            op.create_index(name, table, columns)


def downgrade() -> None:
    op.drop_index("ix_access_request_ip_created", table_name="access_requests")
    op.drop_index("ix_reset_user_purpose_created", table_name="password_reset_tokens")
    op.drop_index("ix_audit_login_ip_created", table_name="audit_logs")

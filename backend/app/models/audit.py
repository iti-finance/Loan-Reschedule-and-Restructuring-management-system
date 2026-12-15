from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigId, JSONType, TimestampMixin


class AuditLog(Base):
    """Append-only audit trail. Never updated or deleted by the application."""
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_entity", "entity_type", "entity_id"),
        Index("ix_audit_login_ip_created", "action", "ip_address", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), index=True)
    username: Mapped[Optional[str]] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_type: Mapped[Optional[str]] = mapped_column(String(50))
    entity_id: Mapped[Optional[str]] = mapped_column(String(50))
    old_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType)
    new_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64))
    user_agent: Mapped[Optional[str]] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class BulkUploadHistory(Base, TimestampMixin):
    __tablename__ = "bulk_upload_history"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    upload_type: Mapped[str] = mapped_column(String(20), nullable=False, default="LOANS")
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="VALIDATED")
    # VALIDATED | PROCESSING | COMPLETED | FAILED
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_results: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploader = relationship("User", lazy="joined")
    error_message: Mapped[Optional[str]] = mapped_column(String(500))

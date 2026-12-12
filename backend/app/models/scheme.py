from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, JSONType, SoftDeleteMixin, TimestampMixin


class SchemeMaster(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "scheme_master"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    scheme_type: Mapped[str] = mapped_column(String(15), nullable=False, index=True)  # RESCHEDULING|RESTRUCTURING
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    versions: Mapped[list["SchemeVersion"]] = relationship(back_populates="scheme", order_by="SchemeVersion.version_no")


class SchemeVersion(Base, TimestampMixin):
    """Immutable once ACTIVE. Simulations reference the exact version used."""
    __tablename__ = "scheme_versions"
    __table_args__ = (UniqueConstraint("scheme_id", "version_no", name="uq_scheme_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scheme_id: Mapped[int] = mapped_column(ForeignKey("scheme_master.id"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="DRAFT")  # DRAFT|ACTIVE|RETIRED
    effective_from: Mapped[Optional[date]] = mapped_column(Date)
    effective_to: Mapped[Optional[date]] = mapped_column(Date)
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    change_note: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    activated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    activated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    scheme: Mapped[SchemeMaster] = relationship(back_populates="versions", lazy="joined")
    eligibility_rules: Mapped[list["SchemeEligibilityRule"]] = relationship(
        back_populates="version", cascade="all, delete-orphan", lazy="selectin")


class SchemeEligibilityRule(Base, TimestampMixin):
    """Normalised, queryable copy of eligibility rules (product/state/DPD) for reporting."""
    __tablename__ = "scheme_eligibility_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scheme_version_id: Mapped[int] = mapped_column(ForeignKey("scheme_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_type: Mapped[str] = mapped_column(String(30), nullable=False)   # PRODUCT|STATE|DPD_MIN|DPD_MAX|COMPONENT
    rule_value: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[SchemeVersion] = relationship(back_populates="eligibility_rules")


class SystemConfiguration(Base, TimestampMixin):
    __tablename__ = "system_configurations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    value: Mapped[Any] = mapped_column(JSONType, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(300))
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

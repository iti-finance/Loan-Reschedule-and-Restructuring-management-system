"""Bulk (portfolio) simulation: one run of a scheme over many loans chosen by criteria.

A batch only analyses. Each loan the user then chooses to take forward becomes an ordinary
``Simulation`` (``Simulation.batch_id`` points back here), so workflow, documents and reports
are the same as for a proposal made one loan at a time.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigId, JSONType, Money, SoftDeleteMixin, TimestampMixin


class SimulationBatch(Base, TimestampMixin):
    __tablename__ = "simulation_batches"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    batch_ref: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="QUEUED", index=True)
    # QUEUED | RUNNING | COMPLETED | FAILED
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    scheme_mode: Mapped[str] = mapped_column(String(10), nullable=False)          # SINGLE | COMPARE | AUTO
    scheme_version_ids: Mapped[list[int]] = mapped_column(JSONType, nullable=False)  # in priority order for AUTO
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)      # BatchParams template
    loan_ids: Mapped[list[int]] = mapped_column(JSONType, nullable=False)         # loans matched when created
    total_loans: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_loans: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    eligible_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ineligible_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(String(500))
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    creator = relationship("User", lazy="joined")


class SimulationBatchItem(Base):
    """Result of one scheme on one loan (COMPARE mode has one item per scheme per loan).
    Only the key figures are kept; the schedule is recomputed when an item is opened or saved."""
    __tablename__ = "simulation_batch_items"
    __table_args__ = (Index("ix_batch_item_batch_outcome", "batch_id", "outcome"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("simulation_batches.id", ondelete="CASCADE"), nullable=False)
    loan_account_id: Mapped[int] = mapped_column(ForeignKey("loan_accounts.id"), nullable=False, index=True)
    scheme_version_id: Mapped[Optional[int]] = mapped_column(ForeignKey("scheme_versions.id"))
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)   # ELIGIBLE | INELIGIBLE | ERROR
    reasons: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)  # [{code, message, scheme}]
    params: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONType)   # resolved ProposalParams for this loan
    # loan facts at run time (for the grid and to detect a loan changed before it is saved as a proposal)
    loan_account_number: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    branch_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    branch_name: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[Optional[str]] = mapped_column(String(60))
    product_code: Mapped[str] = mapped_column(String(20), nullable=False)
    current_dpd: Mapped[int] = mapped_column(Integer, nullable=False)
    principal_outstanding: Mapped[Decimal] = mapped_column(Money, nullable=False)
    overdue_total: Mapped[Decimal] = mapped_column(Money, nullable=False, default=0)
    loan_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    data_as_of_date: Mapped[Optional[date]] = mapped_column(Date)
    # key figures (None when the scheme could not be applied)
    existing_emi: Mapped[Optional[Decimal]] = mapped_column(Money)
    proposed_emi: Mapped[Optional[Decimal]] = mapped_column(Money)
    emi_after_period: Mapped[Optional[Decimal]] = mapped_column(Money)
    existing_tenure: Mapped[Optional[int]] = mapped_column(Integer)
    proposed_tenure: Mapped[Optional[int]] = mapped_column(Integer)
    additional_interest: Mapped[Optional[Decimal]] = mapped_column(Money)
    overdue_capitalised: Mapped[Optional[Decimal]] = mapped_column(Money)
    processing_fee: Mapped[Optional[Decimal]] = mapped_column(Money)
    proposed_maturity_date: Mapped[Optional[date]] = mapped_column(Date)
    simulation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("simulations.id"))   # once saved as a proposal
    promote_note: Mapped[Optional[str]] = mapped_column(Text)        # why it could not be saved, if it could not
    scheme_version = relationship("SchemeVersion", lazy="joined")


class SimulationCriteriaPreset(Base, TimestampMixin, SoftDeleteMixin):
    """Saved loan-selection criteria. Visible to everyone in the organisation who can run bulk simulations;
    only its creator (or an administrator) may change or delete it. Branch scope is applied when it is run."""
    __tablename__ = "simulation_criteria_presets"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(String(300))
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    creator = relationship("User", lazy="joined")

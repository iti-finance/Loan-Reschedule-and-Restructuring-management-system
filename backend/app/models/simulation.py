from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, case, func, select
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from .base import Base, BigId, JSONType, Money, Rate, SoftDeleteMixin, TimestampMixin


class Simulation(Base, TimestampMixin, SoftDeleteMixin):
    """A saved scheme proposal for one loan. ``input_snapshot`` freezes the loan data used,
    so results can be reproduced even after the loan record changes."""
    __tablename__ = "simulations"
    __table_args__ = (Index("ix_sim_type_status", "scheme_type", "status"),
                      Index("ix_sim_created_at", "created_at"))  # dashboard / list date filters (0013)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_ref: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    loan_account_id: Mapped[int] = mapped_column(ForeignKey("loan_accounts.id"), nullable=False, index=True)
    scheme_version_id: Mapped[int] = mapped_column(ForeignKey("scheme_versions.id"), nullable=False, index=True)
    scheme_type: Mapped[str] = mapped_column(String(15), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT", index=True)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_simulation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("simulations.id"))
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    explanation_text: Mapped[Optional[str]] = mapped_column(Text)
    explanation_edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_blocking_violations: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("simulation_batches.id"), index=True)  # bulk run it came from

    loan = relationship("LoanAccount", lazy="joined")
    scheme_version = relationship("SchemeVersion", lazy="joined")
    creator = relationship("User", foreign_keys=[created_by], lazy="joined")
    parameters: Mapped[list["SimulationParameter"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    results: Mapped[list["SimulationResult"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    workflow = relationship("ApprovalWorkflow", uselist=False, back_populates="simulation", lazy="joined")
    signed_acceptances: Mapped[list["SignedAcceptance"]] = relationship(
        order_by="SignedAcceptance.id", lazy="selectin")


class SimulationParameter(Base, TimestampMixin):
    __tablename__ = "simulation_parameters"
    __table_args__ = (UniqueConstraint("simulation_id", "param_key", name="uq_sim_param"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False)
    param_key: Mapped[str] = mapped_column(String(50), nullable=False)
    param_value: Mapped[Optional[str]] = mapped_column(String(100))


class SimulationResult(Base, TimestampMixin):
    """One row per scenario (EXISTING / PROPOSED) with denormalised metrics for fast MIS."""
    __tablename__ = "simulation_results"
    __table_args__ = (UniqueConstraint("simulation_id", "scenario", name="uq_sim_result_scenario"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False, index=True)
    scenario: Mapped[str] = mapped_column(String(10), nullable=False)  # EXISTING | PROPOSED
    principal_outstanding: Mapped[Decimal] = mapped_column(Money, nullable=False)
    interest_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    emi: Mapped[Decimal] = mapped_column(Money, nullable=False)
    remaining_tenure: Mapped[int] = mapped_column(Integer, nullable=False)
    total_future_interest: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_future_repayment: Mapped[Decimal] = mapped_column(Money, nullable=False)
    overdue_total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    overdue_capitalised: Mapped[Decimal] = mapped_column(Money, nullable=False)
    overdue_payable_separately: Mapped[Decimal] = mapped_column(Money, nullable=False)
    processing_fee: Mapped[Decimal] = mapped_column(Money, nullable=False)
    maturity_date: Mapped[Optional[date]] = mapped_column(Date)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)  # full result incl. notes/violations


class ProposedRepaymentSchedule(Base):
    __tablename__ = "proposed_repayment_schedules"
    __table_args__ = (UniqueConstraint("simulation_id", "scenario", "instalment_no", name="uq_prs_row"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False, index=True)
    scenario: Mapped[str] = mapped_column(String(10), nullable=False)
    instalment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    opening_principal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    emi: Mapped[Decimal] = mapped_column(Money, nullable=False)
    principal_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    interest_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    closing_principal: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cumulative_interest: Mapped[Decimal] = mapped_column(Money, nullable=False)


# Use the existing schedule frozen with the proposal, including for older saved proposals.
_saved_schedule = ProposedRepaymentSchedule.__table__.alias("saved_schedule")
_first_existing_no = (select(func.min(_saved_schedule.c.instalment_no))
                      .where(_saved_schedule.c.simulation_id == ProposedRepaymentSchedule.simulation_id,
                             _saved_schedule.c.scenario == "EXISTING")
                      .correlate_except(_saved_schedule).scalar_subquery())
ProposedRepaymentSchedule.report_instalment_no = column_property(
    case((ProposedRepaymentSchedule.scenario == "PROPOSED",
          ProposedRepaymentSchedule.instalment_no + func.coalesce(_first_existing_no, 1) - 1),
         else_=ProposedRepaymentSchedule.instalment_no), deferred=True)


class ApprovalWorkflow(Base, TimestampMixin):
    __tablename__ = "approval_workflows"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"), unique=True, nullable=False)
    current_status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT", index=True)
    maker_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    checker_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    checker_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    approver_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    implementation_reference: Mapped[Optional[str]] = mapped_column(String(100))
    simulation = relationship("Simulation", back_populates="workflow")
    history: Mapped[list["ApprovalHistory"]] = relationship(
        cascade="all, delete-orphan", order_by="ApprovalHistory.id", lazy="selectin")


class ApprovalHistory(Base):
    __tablename__ = "approval_history"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("approval_workflows.id", ondelete="CASCADE"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(Text)
    acted_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    acted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor = relationship("User", lazy="joined")


class BorrowerProposal(Base, TimestampMixin):
    __tablename__ = "borrower_proposals"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_final: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # generated after approval
    file_path: Mapped[Optional[str]] = mapped_column(String(300))
    file_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    generated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class SignedAcceptance(Base, TimestampMixin):
    """The proposal signed by the borrower, scanned and uploaded. May be uploaded before or after LMS implementation.
    Files are never overwritten: a re-upload adds a new row and the latest one is current."""
    __tablename__ = "signed_acceptances"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    simulation_id: Mapped[int] = mapped_column(ForeignKey("simulations.id"), nullable=False, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_path: Mapped[str] = mapped_column(String(300), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    signed_on: Mapped[Optional[date]] = mapped_column(Date)
    remarks: Mapped[Optional[str]] = mapped_column(Text)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploader = relationship("User", lazy="joined")

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, UniqueConstraint, text, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, BigId, EmiCount, Money, Rate, SoftDeleteMixin, TimestampMixin


class State(Base, TimestampMixin, SoftDeleteMixin):
    """State master (Settings). A branch holds the state *name*, which scheme eligibility matches on."""
    __tablename__ = "states"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(10), unique=True)


class Branch(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    region: Mapped[Optional[str]] = mapped_column(String(60))
    # Inactive = retired (e.g. closed): kept for its existing loans and users, but no new loans or users are
    # assigned to it. Branches with loans cannot be deleted, so this is how they are taken out of use.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class Product(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class Borrower(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "borrowers"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    mobile: Mapped[Optional[str]] = mapped_column(String(15))


class LoanAccount(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "loan_accounts"
    __table_args__ = (
        CheckConstraint("principal_outstanding >= 0", name="ck_loan_pos_nonneg"),
        CheckConstraint("interest_rate >= 0", name="ck_loan_rate_nonneg"),
        CheckConstraint("emi_amount > 0", name="ck_loan_emi_pos"),
        CheckConstraint("current_dpd >= 0", name="ck_loan_dpd_nonneg"),
        Index("ix_loan_branch_product", "branch_id", "product_id"),
        Index("ix_loan_accounts_loan_account_number", "loan_account_number", unique=True,
              postgresql_where=text("is_deleted = false"), sqlite_where=text("is_deleted = 0")),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    loan_account_number: Mapped[str] = mapped_column(String(40), nullable=False)
    borrower_id: Mapped[int] = mapped_column(ForeignKey("borrowers.id"), nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    vehicle_registration_number: Mapped[Optional[str]] = mapped_column(String(20))
    dealer_name: Mapped[Optional[str]] = mapped_column(String(150))
    disbursement_date: Mapped[date] = mapped_column(Date, nullable=False)
    original_loan_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    original_tenure: Mapped[int] = mapped_column(Integer, nullable=False)
    interest_rate: Mapped[Decimal] = mapped_column(Rate, nullable=False)
    interest_rate_type: Mapped[str] = mapped_column(String(10), nullable=False, default="FIXED")
    emi_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    emi_frequency: Mapped[str] = mapped_column(String(15), nullable=False, default="MONTHLY")
    first_emi_date: Mapped[date] = mapped_column(Date, nullable=False)
    last_emi_due_date: Mapped[Optional[date]] = mapped_column(Date)       # last EMI that fell due
    next_due_date: Mapped[date] = mapped_column(Date, nullable=False)
    maturity_date: Mapped[date] = mapped_column(Date, nullable=False)
    principal_outstanding: Mapped[Decimal] = mapped_column(Money, nullable=False)
    current_dpd: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    emis_paid: Mapped[Decimal] = mapped_column(EmiCount, nullable=False, default=0)   # may be partial, e.g. 11.65
    emis_pending: Mapped[int] = mapped_column(Integer, nullable=False)
    last_payment_date: Mapped[Optional[date]] = mapped_column(Date)
    data_as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    # LMS attributes carried by the bulk upload (informational; not used by the calculation engine)
    spoke_branch: Mapped[Optional[str]] = mapped_column(String(100))
    vehicle_condition: Mapped[Optional[str]] = mapped_column(String(10))      # OLD | NEW
    manufacturer: Mapped[Optional[str]] = mapped_column(String(100))
    loan_status: Mapped[Optional[str]] = mapped_column(String(30))
    closure_date: Mapped[Optional[date]] = mapped_column(Date)
    due_day: Mapped[Optional[int]] = mapped_column(Integer)
    emis_due: Mapped[Optional[int]] = mapped_column(Integer)                  # EMIs fallen due till date
    emis_balance: Mapped[Optional[Decimal]] = mapped_column(EmiCount)         # as reported by the LMS; may be partial
    npa_flag: Mapped[Optional[str]] = mapped_column(String(10))
    npa_sub_class: Mapped[Optional[str]] = mapped_column(String(30))
    nach_flag: Mapped[Optional[str]] = mapped_column(String(10))               # NACH mandate status: Y | N
    nach_end_date: Mapped[Optional[date]] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(15), nullable=False, default="MANUAL")  # MANUAL|UPLOAD|LMS
    upload_id: Mapped[Optional[int]] = mapped_column(ForeignKey("bulk_upload_history.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    borrower: Mapped[Borrower] = relationship(lazy="joined")
    branch: Mapped[Branch] = relationship(lazy="joined")
    product: Mapped[Product] = relationship(lazy="joined")
    overdue_components: Mapped[list["LoanOverdueComponent"]] = relationship(
        back_populates="loan", cascade="all, delete-orphan", lazy="selectin")
    schedule_rows: Mapped[list["LoanSchedule"]] = relationship(
        back_populates="loan", cascade="all, delete-orphan", order_by="LoanSchedule.instalment_no")


class LoanOverdueComponent(Base, TimestampMixin):
    __tablename__ = "loan_overdue_components"
    __table_args__ = (
        UniqueConstraint("loan_account_id", "component_code", name="uq_overdue_loan_component"),
        CheckConstraint("amount >= 0", name="ck_overdue_nonneg"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    loan_account_id: Mapped[int] = mapped_column(ForeignKey("loan_accounts.id", ondelete="CASCADE"), nullable=False)
    component_code: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False, default=0)
    loan: Mapped[LoanAccount] = relationship(back_populates="overdue_components")


class LoanSchedule(Base, TimestampMixin):
    """Actual existing repayment schedule (from LMS upload or manual entry)."""
    __tablename__ = "loan_schedules"
    __table_args__ = (UniqueConstraint("loan_account_id", "instalment_no", name="uq_schedule_loan_inst"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    loan_account_id: Mapped[int] = mapped_column(ForeignKey("loan_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    instalment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    opening_principal: Mapped[Optional[Decimal]] = mapped_column(Money)
    emi: Mapped[Decimal] = mapped_column(Money, nullable=False)
    principal_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    interest_component: Mapped[Decimal] = mapped_column(Money, nullable=False)
    closing_principal: Mapped[Optional[Decimal]] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="FUTURE")  # PAID|DUE|BILLED|FUTURE
    loan: Mapped[LoanAccount] = relationship(back_populates="schedule_rows")

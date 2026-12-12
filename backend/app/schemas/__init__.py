"""Pydantic request/response schemas. Monetary values are Decimal and serialise as strings."""
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator, model_validator

T = TypeVar("T")

Money = Decimal
# Number of EMIs as reported by the LMS; can be partial (e.g. 11.65). Sent to the UI as a plain number.
EmiCount = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2),
                     PlainSerializer(float, return_type=float, when_used="json")]
OverdueCode = Literal["OVERDUE_PRINCIPAL", "OVERDUE_INTEREST", "PENAL_INTEREST", "BOUNCE_CHARGES", "OTHER_CHARGES"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ------------------------------------------------------------------ auth / users

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    must_change_password: bool
    user: "UserOut"


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


class ForgotPasswordIn(BaseModel):
    email: str = Field(max_length=150)


class ResetTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ResetPasswordIn(ResetTokenIn):
    new_password: str = Field(max_length=200)


class RoleOut(ORM):
    id: int
    code: str
    name: str
    description: str = ""
    branch_restricted: bool = False


class PermissionOut(ORM):
    code: str
    description: str
    head_office_only: bool = False   # takes effect only for head office users; not for roles limited to branches


class RoleDetailOut(RoleOut):
    permissions: list[str]
    user_count: int
    is_system: bool          # ADMIN: always holds every permission, cannot be changed or deleted
    built_in: bool = False   # ADMIN, MAKER, CHECKER, APPROVER: cannot be deleted


class RoleCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30, pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=200)
    branch_restricted: bool = False
    permissions: list[str] = []


class RoleUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=200)
    branch_restricted: Optional[bool] = None
    permissions: Optional[list[str]] = None


class BranchOut(ORM):
    id: int
    code: str
    name: str
    state: str
    is_active: bool = True   # inactive: kept for existing loans/users, not offered for new ones


class ProductOut(ORM):
    id: int
    code: str
    name: str


class StateOut(ORM):
    id: int
    name: str
    code: Optional[str] = None


class ProductIn(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=2, max_length=100)


class ProductUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=100)


def _squash(v: Optional[str]) -> Optional[str]:
    """Trim and collapse inner spaces; blank becomes None."""
    v = " ".join((v or "").split())
    return v or None


class BranchUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=60)
    region: Optional[str] = Field(default=None, max_length=60)
    is_active: Optional[bool] = None   # None = unchanged (new branches are active)

    _clean = field_validator("name", "state", "region", mode="before")(_squash)


class BranchIn(BranchUpdate):
    """A branch: the code is what loans and uploads refer to (Hub_Branch) and cannot change later."""
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9_-]+$")

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, v: Optional[str]) -> str:
        return (v or "").strip().upper()


class StateIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    code: Optional[str] = Field(default=None, max_length=10, pattern=r"^[A-Za-z0-9_]*$")


class UserOut(ORM):
    id: int
    username: str
    full_name: str
    email: Optional[str] = None
    employee_code: Optional[str] = None
    designation: Optional[str] = None
    is_active: bool
    role: RoleOut
    branch: Optional[BranchOut] = None                 # home branch; None = head office
    additional_branches: list[BranchOut] = []          # other branches the user covers
    permissions: list[str] = []
    last_login_at: Optional[datetime] = None
    activation_pending: bool = False   # invited, first password not set yet

    @model_validator(mode="before")
    @classmethod
    def add_permissions(cls, v: Any):
        if hasattr(v, "permission_codes"):
            return {**{k: getattr(v, k) for k in ("id", "username", "full_name", "email", "employee_code",
                                                  "designation", "is_active", "role", "branch", "last_login_at",
                                                  "activation_pending")},
                    "additional_branches": [b for b in v.additional_branches if b.id != v.branch_id],
                    "permissions": sorted(v.permission_codes)}
        return v


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(v: Optional[str]) -> Optional[str]:
    """Emails are the login ID: trimmed, lower-cased and checked for a basic address shape."""
    if v is None:
        return None
    v = v.strip().lower()
    if not _EMAIL_RE.match(v):
        raise ValueError("Enter a valid email address")
    return v


class UserCreate(BaseModel):
    # left out: made from the email (the part before @), with a number added if that name is taken
    username: Optional[str] = Field(default=None, min_length=3, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(max_length=150)   # required: users sign in with their email
    employee_code: Optional[str] = Field(default=None, max_length=30)
    designation: Optional[str] = Field(default=None, max_length=100)
    role_code: str = Field(min_length=2, max_length=30)
    branch_id: Optional[int] = None    # home branch; None = head office
    additional_branch_ids: list[int] = Field(default=[], max_length=200)   # only with a home branch
    # Either email an invitation (the user sets the first password) or set a temporary password here.
    send_invite: bool = False
    password: Optional[str] = None

    _email = field_validator("email")(normalize_email)


def _blank_to_none(v: Optional[str]) -> Optional[str]:
    v = (v or "").strip()
    return v or None


class AccessRequestIn(BaseModel):
    """Public "Request access" form. There is no role field: the approver decides it."""
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(max_length=150)
    employee_code: Optional[str] = Field(default=None, max_length=30)
    designation: Optional[str] = Field(default=None, max_length=100)
    branch: Optional[str] = Field(default=None, max_length=100)
    note: Optional[str] = Field(default=None, max_length=300)

    _email = field_validator("email")(normalize_email)
    _blank = field_validator("employee_code", "designation", "branch", "note")(_blank_to_none)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return v.strip()


class AccessRequestOut(ORM):
    id: int
    full_name: str
    email: str
    employee_code: Optional[str] = None
    designation: Optional[str] = None
    branch_text: Optional[str] = None
    note: Optional[str] = None
    status: str
    created_at: datetime
    decided_at: Optional[datetime] = None
    decided_by: Optional[str] = None
    decision_reason: Optional[str] = None
    user_id: Optional[int] = None

    @model_validator(mode="before")
    @classmethod
    def _decider(cls, v: Any):
        if hasattr(v, "decided_by_id"):
            d = {k: getattr(v, k) for k in cls.model_fields if k != "decided_by"}
            d["decided_by"] = v.decided_by.full_name if v.decided_by else None
            return d
        return v


class AccessApproveIn(UserCreate):
    """Approve = create the account (same fields as New user), invitation by default."""
    send_invite: bool = True


class AccessRejectIn(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=300)


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = Field(default=None, max_length=150)   # None = unchanged; it cannot be cleared

    _email = field_validator("email")(normalize_email)
    designation: Optional[str] = None
    role_code: Optional[str] = Field(default=None, min_length=2, max_length=30)
    branch_id: Optional[int] = None
    additional_branch_ids: Optional[list[int]] = Field(default=None, max_length=200)   # None = unchanged
    is_active: Optional[bool] = None
    reset_password: Optional[str] = None


# ------------------------------------------------------------------ loans

class OverdueIn(BaseModel):
    overdue_principal: Money = Field(default=Decimal("0"), ge=0)
    overdue_interest: Money = Field(default=Decimal("0"), ge=0)
    penal_interest: Money = Field(default=Decimal("0"), ge=0)
    bounce_charges: Money = Field(default=Decimal("0"), ge=0)
    other_charges: Money = Field(default=Decimal("0"), ge=0)
    total_overdue: Optional[Money] = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_total(self):
        s = (self.overdue_principal + self.overdue_interest + self.penal_interest
             + self.bounce_charges + self.other_charges)
        if self.total_overdue is not None and abs(self.total_overdue - s) > Decimal("0.01"):
            raise ValueError(f"Total overdue {self.total_overdue} does not equal the sum of components {s}")
        self.total_overdue = s
        return self

    def as_components(self) -> dict[str, Decimal]:
        return {
            "OVERDUE_PRINCIPAL": self.overdue_principal,
            "OVERDUE_INTEREST": self.overdue_interest,
            "PENAL_INTEREST": self.penal_interest,
            "BOUNCE_CHARGES": self.bounce_charges,
            "OTHER_CHARGES": self.other_charges,
        }


class LoanIn(BaseModel):
    # borrower
    customer_id: str = Field(min_length=1, max_length=40)
    customer_name: str = Field(min_length=2, max_length=150)
    mobile_number: Optional[str] = Field(default=None, pattern=r"^[6-9]\d{9}$")
    # account
    loan_account_number: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9/-]+$")
    branch_code: str
    product_code: str
    vehicle_registration_number: Optional[str] = Field(default=None, max_length=20)
    dealer_name: Optional[str] = Field(default=None, max_length=150)
    # loan
    disbursement_date: date
    original_loan_amount: Money = Field(gt=0)
    original_tenure: int = Field(gt=0, le=600)
    interest_rate: Money = Field(ge=0, le=100)
    interest_rate_type: Literal["FIXED", "FLOATING"] = "FIXED"
    emi_amount: Money = Field(gt=0)
    emi_frequency: Literal["MONTHLY", "QUARTERLY", "HALF_YEARLY"] = "MONTHLY"
    first_emi_date: date
    last_emi_due_date: Optional[date] = None
    next_due_date: date
    maturity_date: date
    principal_outstanding: Money = Field(ge=0)   # 0 is accepted but flagged (see loan_flags)
    current_dpd: int = Field(ge=0, le=3650)
    emis_paid: EmiCount
    emis_pending: int = Field(ge=0)   # 0 is accepted but flagged (see loan_flags)
    last_payment_date: Optional[date] = None
    data_as_of_date: date
    overdue: OverdueIn = OverdueIn()
    # LMS attributes (optional, informational)
    spoke_branch: Optional[str] = Field(default=None, max_length=100)
    vehicle_condition: Optional[str] = Field(default=None, max_length=10)
    manufacturer: Optional[str] = Field(default=None, max_length=100)
    loan_status: Optional[str] = Field(default=None, max_length=30)
    closure_date: Optional[date] = None
    due_day: Optional[int] = Field(default=None, ge=1, le=31)
    emis_due: Optional[int] = Field(default=None, ge=0)
    emis_balance: Optional[EmiCount] = None
    npa_flag: Optional[str] = Field(default=None, max_length=10)
    npa_sub_class: Optional[str] = Field(default=None, max_length=30)
    ptc_flag: Optional[str] = Field(default=None, max_length=10)

    @field_validator("vehicle_registration_number")
    @classmethod
    def upper_reg(cls, v):
        return v.upper().replace(" ", "") if v else v

    @field_validator("vehicle_condition", "loan_status", "npa_flag", "npa_sub_class")
    @classmethod
    def upper_codes(cls, v):
        return v.strip().upper() if v and v.strip() else None

    @field_validator("ptc_flag")
    @classmethod
    def ptc_yn(cls, v):
        """PTC = whether the loan sits in a securitised (Pass Through Certificate) pool: stored as Y / N."""
        if not v or not v.strip():
            return None
        s = v.strip().upper()
        s = {"YES": "Y", "NO": "N", "TRUE": "Y", "FALSE": "N", "1": "Y", "0": "N"}.get(s, s)
        if s not in ("Y", "N"):
            raise ValueError("must be Y or N")
        return s

    @model_validator(mode="after")
    def cross_checks(self):
        errs = []
        if self.first_emi_date < self.disbursement_date:
            errs.append("First EMI date cannot be before disbursement date")
        if self.maturity_date < self.first_emi_date:
            errs.append("Maturity date cannot be before first EMI date")
        # With no future EMIs (flagged loan) the derived next due date naturally falls after maturity.
        if self.emis_pending > 0 and self.next_due_date > self.maturity_date:
            errs.append("Next due date cannot be after maturity date")
        if self.principal_outstanding > self.original_loan_amount * Decimal("1.5"):
            errs.append("Principal outstanding is implausibly higher than the original loan amount")
        if self.last_payment_date and self.last_payment_date > self.data_as_of_date:
            errs.append("Last payment date cannot be after the data as-of date")
        if errs:
            raise ValueError("; ".join(errs))
        return self


class OverdueOut(ORM):
    component_code: str
    amount: Money


class LoanOut(ORM):
    id: int
    loan_account_number: str
    customer_id: str
    customer_name: str
    mobile_number: Optional[str]
    branch: BranchOut
    product: ProductOut
    vehicle_registration_number: Optional[str]
    dealer_name: Optional[str]
    disbursement_date: date
    original_loan_amount: Money
    original_tenure: int
    interest_rate: Money
    interest_rate_type: str
    emi_amount: Money
    emi_frequency: str
    first_emi_date: date
    last_emi_due_date: Optional[date]
    next_due_date: date
    maturity_date: date
    principal_outstanding: Money
    current_dpd: int
    emis_paid: EmiCount
    emis_pending: int
    last_payment_date: Optional[date]
    data_as_of_date: date
    spoke_branch: Optional[str] = None
    vehicle_condition: Optional[str] = None
    manufacturer: Optional[str] = None
    loan_status: Optional[str] = None
    closure_date: Optional[date] = None
    due_day: Optional[int] = None
    emis_due: Optional[int] = None
    emis_balance: Optional[EmiCount] = None
    npa_flag: Optional[str] = None
    npa_sub_class: Optional[str] = None
    ptc_flag: Optional[str] = None
    source: str
    overdue_components: list[OverdueOut]
    total_overdue: Money
    has_actual_schedule: bool
    flags: list[str] = []   # data issues to show the user, e.g. no future EMIs
    updated_at: datetime
    # Derived from the loan's proposals (services.loans.restructure_info), never stored on the loan:
    restructure_status: Literal["NORMAL", "RESCHEDULED", "RESTRUCTURED"] = "NORMAL"
    restructured_on: Optional[date] = None      # date the latest implemented proposal was recorded in the LMS
    restructure_ref: Optional[str] = None       # that proposal's reference
    in_progress_ref: Optional[str] = None       # a proposal now submitted / under review / approved / communicated
    # Loan Accounts list only (services.loans.borrower_loan_counts): active loans of this Customer_Id the user can see
    customer_loan_count: Optional[int] = None

    @model_validator(mode="before")
    @classmethod
    def flatten(cls, v: Any):
        if hasattr(v, "borrower"):
            d = {c: getattr(v, c) for c in cls.model_fields if hasattr(v, c)}
            d["customer_id"] = v.borrower.customer_id
            d["customer_name"] = v.borrower.name
            d["mobile_number"] = v.borrower.mobile
            d["total_overdue"] = sum((o.amount for o in v.overdue_components), Decimal("0"))
            d["has_actual_schedule"] = bool(v.schedule_rows)
            d["flags"] = loan_flags(v.emis_pending, v.original_tenure, v.emis_due, v.principal_outstanding)
            return d
        return v


NOT_ELIGIBLE = "the loan cannot be rescheduled or restructured"


def no_future_emis_message(original_tenure: Optional[int], emis_due: Optional[int]) -> str:
    detail = f" (Original_Loan_Tenure {original_tenure} - EMIs due {emis_due})" if emis_due is not None else ""
    return f"No future EMIs remain{detail}; {NOT_ELIGIBLE}"


def zero_balance_message() -> str:
    return f"Loan_Balance is 0 (no future principal outstanding); {NOT_ELIGIBLE}"


def loan_flags(emis_pending: Optional[int], original_tenure: Optional[int], emis_due: Optional[int],
               principal_outstanding: Optional[Decimal]) -> list[str]:
    """Data issues that do not block saving a loan but make it ineligible for rescheduling/restructuring."""
    flags = []
    if principal_outstanding is not None and principal_outstanding <= 0:
        flags.append(zero_balance_message())
    if emis_pending is not None and emis_pending <= 0:
        flags.append(no_future_emis_message(original_tenure, emis_due))
    return flags


class ScheduleRowIn(BaseModel):
    instalment_no: int = Field(gt=0)
    due_date: date
    opening_principal: Optional[Money] = None
    # A moratorium instalment can have EMI 0 and a negative principal (interest added to principal).
    emi: Money = Field(ge=0)
    principal_component: Money
    interest_component: Money = Field(ge=0)
    closing_principal: Optional[Money] = None
    # BILLED = EMI already generated in the LMS (bulk schedule Bill Flag Y), paid or not; FUTURE = not yet generated.
    status: Literal["PAID", "DUE", "BILLED", "FUTURE"] = "FUTURE"


class ScheduleIn(BaseModel):
    rows: list[ScheduleRowIn] = Field(min_length=1, max_length=600)


# ------------------------------------------------------------------ schemes

class SchemeConfig(BaseModel):
    """Administrator-editable scheme rules. Empty/None means 'no restriction configured'."""
    min_additional_tenure: Optional[int] = Field(default=None, ge=0)
    max_additional_tenure: Optional[int] = Field(default=None, ge=0, le=240)
    max_total_remaining_tenure: Optional[int] = Field(default=None, gt=0, le=600)
    min_emi: Optional[Money] = Field(default=None, ge=0)
    max_emi: Optional[Money] = Field(default=None, gt=0)
    eligible_components: list[OverdueCode] = []
    interest_rate_mode: Literal["EXISTING", "FIXED", "SPREAD"] = "EXISTING"
    interest_rate_value: Optional[Money] = None
    processing_fee_pct: Money = Field(default=Decimal("0"), ge=0, le=100)
    processing_fee_flat: Money = Field(default=Decimal("0"), ge=0)
    processing_fee_min: Optional[Money] = Field(default=None, ge=0)
    processing_fee_max: Optional[Money] = Field(default=None, ge=0)
    processing_fee_tax_pct: Money = Field(default=Decimal("0"), ge=0, le=100)
    day_count: Literal["PERIODIC_30_360", "ACTUAL_365", "ACTUAL_360"] = "PERIODIC_30_360"
    rounding: dict[str, str] = {"emi_unit": "1", "emi_mode": "HALF_UP", "component_unit": "0.01"}
    dpd_min: Optional[int] = Field(default=None, ge=0)
    dpd_max: Optional[int] = Field(default=None, ge=0)
    eligible_products: list[str] = []
    eligible_states: list[str] = []
    eligible_branches: list[str] = []   # hub branch codes; empty = all branches
    # Eligibility minimums. POS includes overdue principal; EMIs pending = future instalments.
    min_pos: Optional[Money] = Field(default=None, ge=0)
    min_emis_pending: Optional[int] = Field(default=None, ge=0, le=600)
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    approval_authority_limit: Optional[Money] = Field(default=None, gt=0)
    # Target turnaround, in hours, from submission to the approve/reject decision. None = no target.
    review_sla_hours: Optional[int] = Field(default=None, gt=0, le=720)
    # Temporary reduced EMI: reduced EMI for N instalments, then the existing EMI with tenure extended.
    allow_reduced_emi: bool = False
    max_reduced_emi_months: Optional[int] = Field(default=None, gt=0, le=120)
    min_reduced_emi: Optional[Money] = Field(default=None, ge=0)
    # Moratorium: no EMI for N months; interest accrued in it is treated as moratorium_interest says.
    allow_moratorium: bool = False
    max_moratorium_months: Optional[int] = Field(default=None, gt=0, le=60)
    moratorium_interest: Literal["CAPITALISE"] = "CAPITALISE"

    @model_validator(mode="after")
    def check(self):
        if self.interest_rate_mode != "EXISTING" and self.interest_rate_value is None:
            raise ValueError("interest_rate_value is required for FIXED/SPREAD rate modes")
        if self.min_emi and self.max_emi and self.min_emi > self.max_emi:
            raise ValueError("min_emi cannot exceed max_emi")
        if self.dpd_min is not None and self.dpd_max is not None and self.dpd_min > self.dpd_max:
            raise ValueError("dpd_min cannot exceed dpd_max")
        if self.valid_from and self.valid_to and self.valid_from > self.valid_to:
            raise ValueError("valid_from cannot be after valid_to")
        if (self.min_additional_tenure is not None and self.max_additional_tenure is not None
                and self.min_additional_tenure > self.max_additional_tenure):
            raise ValueError("min_additional_tenure cannot exceed max_additional_tenure")
        if self.rounding.get("emi_mode", "HALF_UP") not in ("HALF_UP", "UP", "DOWN"):
            raise ValueError("rounding.emi_mode must be HALF_UP, UP or DOWN")
        return self


class SchemeCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=3, max_length=150)
    scheme_type: Literal["RESCHEDULING", "RESTRUCTURING"]
    description: Optional[str] = None
    config: SchemeConfig
    change_note: Optional[str] = None


class SchemeUpdate(BaseModel):
    """Editable scheme master details. Code and type are fixed: versions and proposals depend on them."""
    name: str = Field(min_length=3, max_length=150)
    description: Optional[str] = None


class SchemeVersionCreate(BaseModel):
    config: SchemeConfig
    change_note: str = Field(min_length=3)


class SchemeVersionOut(ORM):
    id: int
    version_no: int
    status: str
    effective_from: Optional[date]
    effective_to: Optional[date]
    config: dict[str, Any]
    change_note: Optional[str]
    created_at: datetime
    activated_at: Optional[datetime]


class SchemeOut(ORM):
    id: int
    code: str
    name: str
    scheme_type: str
    description: Optional[str]
    is_active: bool
    versions: list[SchemeVersionOut]


# ------------------------------------------------------------------ simulation

class ProposalParams(BaseModel):
    tenure_mode: Literal["PROPOSED_EMI", "ADDITIONAL_TENURE", "MATURITY_DATE", "KEEP_TENURE", "REDUCED_EMI_PERIOD",
                         "MORATORIUM"]
    proposed_emi: Optional[Money] = Field(default=None, gt=0)
    additional_tenure: Optional[int] = Field(default=None, ge=-600, le=600)
    proposed_maturity_date: Optional[date] = None
    next_due_date: Optional[date] = None
    reduced_emi: Optional[Money] = Field(default=None, gt=0)
    reduced_emi_months: Optional[int] = Field(default=None, gt=0, le=120)
    # MORATORIUM: months without EMI; additional_tenure is then the months added after the moratorium (blank = 0).
    # REDUCED_EMI_PERIOD: optional months without EMI before the reduced EMI period (blank = no moratorium).
    moratorium_months: Optional[int] = Field(default=None, gt=0, le=60)
    # MORATORIUM: EMI after the moratorium. RECALCULATED (default) | CONTRACTUAL (current EMI) |
    # CUSTOM (proposed_emi). For CONTRACTUAL / CUSTOM the tenure extends until repaid.
    moratorium_emi_basis: Optional[Literal["RECALCULATED", "CONTRACTUAL", "CUSTOM"]] = None
    # REDUCED_EMI_PERIOD: EMI after the reduced period. CONTRACTUAL (default: current EMI) | RECALCULATED
    # (repays by the current maturity + moratorium months + additional_tenure) | CUSTOM (proposed_emi).
    emi_after_basis: Optional[Literal["RECALCULATED", "CONTRACTUAL", "CUSTOM"]] = None


class PreviewRequest(BaseModel):
    loan_account_id: int
    rescheduling_scheme_version_id: Optional[int] = None
    rescheduling: Optional[ProposalParams] = None
    restructuring_scheme_version_id: Optional[int] = None
    restructuring: Optional[ProposalParams] = None
    include_schedules: bool = True


class SimulationCreate(BaseModel):
    loan_account_id: int
    scheme_version_id: int
    params: ProposalParams
    explanation_text: Optional[str] = Field(default=None, max_length=10000)


class ExplanationUpdate(BaseModel):
    explanation_text: str = Field(min_length=10, max_length=10000)


class WorkflowAction(BaseModel):
    action: Literal["SUBMIT", "WITHDRAW", "START_REVIEW", "VERIFY", "RETURN", "APPROVE", "REJECT", "COMMUNICATE", "IMPLEMENT"]
    remarks: Optional[str] = Field(default=None, max_length=2000)
    implementation_reference: Optional[str] = Field(default=None, max_length=100)


class SimulationIds(BaseModel):
    ids: list[int] = Field(min_length=1)


class BulkApprove(BaseModel):
    """Administrator only: review, verify and approve several proposals in one go."""
    ids: list[int] = Field(min_length=1)
    remarks: Optional[str] = Field(default=None, max_length=2000)


class BulkWorkflow(BaseModel):
    """One post-approval step on several proposals: mark communicated, or record LMS implementation with one
    reference for all (a reference per proposal goes through the Excel upload instead)."""
    action: Literal["COMMUNICATE", "IMPLEMENT"]
    ids: list[int] = Field(min_length=1)
    remarks: Optional[str] = Field(default=None, max_length=2000)
    implementation_reference: Optional[str] = Field(default=None, max_length=100)


# ------------------------------------------------------------------ bulk simulation

DPD_BUCKET_KEYS = ("0", "1-30", "31-60", "61-90", "90+")
ShortText = Annotated[str, Field(min_length=1, max_length=100)]


class LoanCriteria(BaseModel):
    """Which loans a bulk simulation covers. Every field is optional; empty lists mean "any".
    Branch-restricted users are always limited to their own branch, whatever is chosen here."""
    model_config = ConfigDict(extra="forbid")
    loan_ids: Optional[list[int]] = Field(default=None, max_length=20000)
    loan_numbers: Optional[list[ShortText]] = Field(default=None, max_length=20000)
    pos_min: Optional[Money] = Field(default=None, ge=0)
    pos_max: Optional[Money] = Field(default=None, ge=0)
    overdue_min: Optional[Money] = Field(default=None, ge=0)
    overdue_max: Optional[Money] = Field(default=None, ge=0)
    emi_min: Optional[Money] = Field(default=None, ge=0)
    emi_max: Optional[Money] = Field(default=None, ge=0)
    dpd_min: Optional[int] = Field(default=None, ge=0)
    dpd_max: Optional[int] = Field(default=None, ge=0)
    dpd_buckets: list[Literal["0", "1-30", "31-60", "61-90", "90+"]] = []
    emis_paid_min: Optional[Decimal] = Field(default=None, ge=0)
    emis_paid_max: Optional[Decimal] = Field(default=None, ge=0)
    emis_pending_min: Optional[int] = Field(default=None, ge=0)
    emis_pending_max: Optional[int] = Field(default=None, ge=0)
    vintage_min: Optional[int] = Field(default=None, ge=0, le=600)   # months since disbursement
    vintage_max: Optional[int] = Field(default=None, ge=0, le=600)
    rate_min: Optional[Decimal] = Field(default=None, ge=0)
    rate_max: Optional[Decimal] = Field(default=None, ge=0)
    states: list[ShortText] = []
    branch_ids: list[int] = []
    product_ids: list[int] = []
    manufacturers: list[ShortText] = []
    vehicle_conditions: list[ShortText] = []
    npa_flags: list[ShortText] = []
    npa_sub_classes: list[ShortText] = []
    ptc_flags: list[ShortText] = []
    exclude_in_progress: bool = True      # a proposal is with the checker / approver / borrower
    exclude_restructured: bool = True     # ignored: such loans are always left out (relief only once per loan)
    exclude_flagged: bool = True          # zero balance or no future EMIs: cannot be simulated

    @model_validator(mode="after")
    def _ranges(self):
        for lo, hi in (("pos_min", "pos_max"), ("overdue_min", "overdue_max"), ("emi_min", "emi_max"),
                       ("dpd_min", "dpd_max"), ("emis_paid_min", "emis_paid_max"),
                       ("emis_pending_min", "emis_pending_max"), ("vintage_min", "vintage_max"),
                       ("rate_min", "rate_max")):
            a, b = getattr(self, lo), getattr(self, hi)
            if a is not None and b is not None and a > b:
                raise ValueError(f"{lo} cannot be greater than {hi}")
        return self


class BatchParams(BaseModel):
    """Proposal parameters for many loans at once. Amounts are relative to each loan (a percentage of its
    current EMI) because one rupee figure cannot suit loans of different sizes."""
    tenure_mode: Literal["PROPOSED_EMI", "ADDITIONAL_TENURE", "MATURITY_DATE", "KEEP_TENURE", "REDUCED_EMI_PERIOD",
                         "MORATORIUM"]
    additional_tenure: Optional[int] = Field(default=None, ge=-600, le=600)
    proposed_emi_pct: Optional[Decimal] = Field(default=None, gt=0, le=500)    # PROPOSED_EMI, MORATORIUM CUSTOM
    maturity_extension_months: Optional[int] = Field(default=None, ge=-600, le=600)  # MATURITY_DATE, relative
    proposed_maturity_date: Optional[date] = None                                 # MATURITY_DATE, fixed
    next_due_date: Optional[date] = None
    reduced_emi_pct: Optional[Decimal] = Field(default=None, gt=0, lt=100)
    reduced_emi_months: Optional[int] = Field(default=None, gt=0, le=120)
    # MORATORIUM: months without EMI. REDUCED_EMI_PERIOD: optional months without EMI before the reduced period.
    moratorium_months: Optional[int] = Field(default=None, gt=0, le=60)
    moratorium_emi_basis: Optional[Literal["RECALCULATED", "CONTRACTUAL", "CUSTOM"]] = None
    # REDUCED_EMI_PERIOD: EMI after the reduced period (CUSTOM: proposed_emi_pct; RECALCULATED: + additional_tenure)
    emi_after_basis: Optional[Literal["RECALCULATED", "CONTRACTUAL", "CUSTOM"]] = None

    @model_validator(mode="after")
    def _required(self):
        m = self.tenure_mode
        need = {"ADDITIONAL_TENURE": ["additional_tenure"], "PROPOSED_EMI": ["proposed_emi_pct"],
                "REDUCED_EMI_PERIOD": ["reduced_emi_pct", "reduced_emi_months"],
                "MORATORIUM": ["moratorium_months"]}.get(m, [])
        if (m == "MORATORIUM" and self.moratorium_emi_basis == "CUSTOM") or \
                (m == "REDUCED_EMI_PERIOD" and self.emi_after_basis == "CUSTOM"):
            need.append("proposed_emi_pct")
        missing = [f for f in need if getattr(self, f) is None]
        if m == "MATURITY_DATE" and self.maturity_extension_months is None and self.proposed_maturity_date is None:
            missing.append("maturity_extension_months or proposed_maturity_date")
        if missing:
            raise ValueError(f"{m} needs {', '.join(missing)}")
        return self


class BatchCreate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=150)
    criteria: LoanCriteria
    scheme_mode: Literal["SINGLE", "COMPARE", "AUTO"] = "SINGLE"
    scheme_version_ids: list[int] = Field(min_length=1, max_length=6)
    params: BatchParams

    @model_validator(mode="after")
    def _schemes(self):
        if len(set(self.scheme_version_ids)) != len(self.scheme_version_ids):
            raise ValueError("A scheme version is listed twice")
        if self.scheme_mode == "SINGLE" and len(self.scheme_version_ids) != 1:
            raise ValueError("Single-scheme mode takes exactly one scheme version")
        if self.scheme_mode in ("COMPARE", "AUTO") and len(self.scheme_version_ids) < 2:
            raise ValueError(f"{self.scheme_mode.title()} mode needs at least two scheme versions")
        return self


class BatchItemsAction(BaseModel):
    """Save as proposals / submit: either the listed items, or every one that qualifies (in steps)."""
    item_ids: Optional[list[int]] = Field(default=None, max_length=5000)
    all_eligible: bool = False

    @model_validator(mode="after")
    def _one(self):
        if not self.all_eligible and not self.item_ids:
            raise ValueError("Choose items, or all eligible")
        return self


class CriteriaPresetIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=300)
    criteria: LoanCriteria


TokenResponse.model_rebuild()

"""Import all models so that Base.metadata is complete (used by Alembic)."""
from .base import Base  # noqa: F401
from .auth import AccessRequest, PasswordResetToken, Permission, Role, User, role_permissions  # noqa: F401
from .loan import Borrower, Branch, LoanAccount, LoanOverdueComponent, LoanSchedule, Product, State  # noqa: F401
from .scheme import SchemeEligibilityRule, SchemeMaster, SchemeVersion, SystemConfiguration  # noqa: F401
from .simulation import (  # noqa: F401
    ApprovalHistory,
    ApprovalWorkflow,
    BorrowerProposal,
    ProposedRepaymentSchedule,
    SignedAcceptance,
    Simulation,
    SimulationParameter,
    SimulationResult,
)
from .audit import AuditLog, BulkUploadHistory  # noqa: F401
from .batch import SimulationBatch, SimulationBatchItem, SimulationCriteriaPreset  # noqa: F401

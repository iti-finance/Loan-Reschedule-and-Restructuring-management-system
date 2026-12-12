"""Scheme policy (administrator-configured rules) as consumed by the engine.

Nothing here encodes NBFC or regulatory policy. Every rule is read from the
scheme version configuration stored in the database; defaults are deliberately
permissive/neutral (``None`` = no limit) so that an unconfigured rule never
creates an invented restriction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from .decimal_utils import D
from .types import DayCount, EngineError, RoundingRule

# How interest accrued during a moratorium is treated. CAPITALISE = added to the outstanding when it accrues.
MORATORIUM_INTEREST_TREATMENTS = ("CAPITALISE",)
MORATORIUM_INTEREST_LABELS = {"CAPITALISE": "capitalised (added to the loan outstanding)"}

OVERDUE_COMPONENTS = (
    "OVERDUE_PRINCIPAL",
    "OVERDUE_INTEREST",
    "PENAL_INTEREST",
    "BOUNCE_CHARGES",
    "OTHER_CHARGES",
)

COMPONENT_LABELS = {
    "OVERDUE_PRINCIPAL": "Overdue principal",
    "OVERDUE_INTEREST": "Overdue interest",
    "PENAL_INTEREST": "Penal interest / penal charges",
    "BOUNCE_CHARGES": "Bounce charges",
    "OTHER_CHARGES": "Other charges",
}


def _opt_dec(v: Any, name: str) -> Optional[Decimal]:
    return None if v in (None, "") else D(v, name)


def _opt_int(v: Any) -> Optional[int]:
    return None if v in (None, "") else int(v)


@dataclass
class SchemePolicy:
    scheme_type: str                                   # RESCHEDULING | RESTRUCTURING
    min_additional_tenure: Optional[int] = None
    max_additional_tenure: Optional[int] = None
    max_total_remaining_tenure: Optional[int] = None
    min_emi: Optional[Decimal] = None
    max_emi: Optional[Decimal] = None
    eligible_components: list[str] = field(default_factory=list)
    interest_rate_mode: str = "EXISTING"               # EXISTING | FIXED | SPREAD
    interest_rate_value: Optional[Decimal] = None      # FIXED: rate %, SPREAD: +/- percentage points
    processing_fee_pct: Decimal = Decimal("0")
    processing_fee_flat: Decimal = Decimal("0")
    processing_fee_min: Optional[Decimal] = None
    processing_fee_max: Optional[Decimal] = None
    processing_fee_tax_pct: Decimal = Decimal("0")
    day_count: DayCount = DayCount.PERIODIC_30_360
    rounding: RoundingRule = field(default_factory=RoundingRule)
    dpd_min: Optional[int] = None
    dpd_max: Optional[int] = None
    eligible_products: list[str] = field(default_factory=list)
    eligible_states: list[str] = field(default_factory=list)
    eligible_branches: list[str] = field(default_factory=list)   # hub branch codes
    min_pos: Optional[Decimal] = None             # POS incl. overdue principal
    min_emis_pending: Optional[int] = None        # future instalments
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    approval_authority_limit: Optional[Decimal] = None
    # Temporary reduced EMI (step-up): reduced EMI for N instalments, then back to the existing EMI.
    allow_reduced_emi: bool = False
    max_reduced_emi_months: Optional[int] = None
    min_reduced_emi: Optional[Decimal] = None
    # Moratorium: no EMI for N months. Interest during it is treated as the scheme says (CAPITALISE only for now).
    allow_moratorium: bool = False
    max_moratorium_months: Optional[int] = None
    moratorium_interest: str = "CAPITALISE"

    @staticmethod
    def from_config(scheme_type: str, cfg: dict[str, Any]) -> "SchemePolicy":
        cfg = cfg or {}
        comps = [c for c in cfg.get("eligible_components", []) if c]
        unknown = [c for c in comps if c not in OVERDUE_COMPONENTS]
        if unknown:
            raise EngineError(f"Unknown overdue component(s) in scheme config: {unknown}", code="INVALID_SCHEME_CONFIG")
        mode = cfg.get("interest_rate_mode", "EXISTING")
        if mode not in ("EXISTING", "FIXED", "SPREAD"):
            raise EngineError("interest_rate_mode must be EXISTING, FIXED or SPREAD", code="INVALID_SCHEME_CONFIG")
        if mode in ("FIXED", "SPREAD") and cfg.get("interest_rate_value") in (None, ""):
            raise EngineError(f"interest_rate_value is required when interest_rate_mode is {mode}", code="INVALID_SCHEME_CONFIG")
        moratorium_interest = cfg.get("moratorium_interest") or "CAPITALISE"
        if moratorium_interest not in MORATORIUM_INTEREST_TREATMENTS:
            raise EngineError(f"moratorium_interest must be one of {MORATORIUM_INTEREST_TREATMENTS}",
                              code="INVALID_SCHEME_CONFIG")
        return SchemePolicy(
            scheme_type=scheme_type,
            min_additional_tenure=_opt_int(cfg.get("min_additional_tenure")),
            max_additional_tenure=_opt_int(cfg.get("max_additional_tenure")),
            max_total_remaining_tenure=_opt_int(cfg.get("max_total_remaining_tenure")),
            min_emi=_opt_dec(cfg.get("min_emi"), "min_emi"),
            max_emi=_opt_dec(cfg.get("max_emi"), "max_emi"),
            eligible_components=comps,
            interest_rate_mode=mode,
            interest_rate_value=_opt_dec(cfg.get("interest_rate_value"), "interest_rate_value"),
            processing_fee_pct=D(cfg.get("processing_fee_pct", 0), "processing_fee_pct"),
            processing_fee_flat=D(cfg.get("processing_fee_flat", 0), "processing_fee_flat"),
            processing_fee_min=_opt_dec(cfg.get("processing_fee_min"), "processing_fee_min"),
            processing_fee_max=_opt_dec(cfg.get("processing_fee_max"), "processing_fee_max"),
            processing_fee_tax_pct=D(cfg.get("processing_fee_tax_pct", 0), "processing_fee_tax_pct"),
            day_count=DayCount(cfg.get("day_count", DayCount.PERIODIC_30_360.value)),
            rounding=RoundingRule.from_dict(cfg.get("rounding")),
            dpd_min=_opt_int(cfg.get("dpd_min")),
            dpd_max=_opt_int(cfg.get("dpd_max")),
            eligible_products=list(cfg.get("eligible_products", []) or []),
            eligible_states=list(cfg.get("eligible_states", []) or []),
            eligible_branches=list(cfg.get("eligible_branches", []) or []),
            min_pos=_opt_dec(cfg.get("min_pos"), "min_pos"),
            min_emis_pending=_opt_int(cfg.get("min_emis_pending")),
            valid_from=date.fromisoformat(cfg["valid_from"]) if cfg.get("valid_from") else None,
            valid_to=date.fromisoformat(cfg["valid_to"]) if cfg.get("valid_to") else None,
            approval_authority_limit=_opt_dec(cfg.get("approval_authority_limit"), "approval_authority_limit"),
            allow_reduced_emi=bool(cfg.get("allow_reduced_emi", False)),
            max_reduced_emi_months=_opt_int(cfg.get("max_reduced_emi_months")),
            min_reduced_emi=_opt_dec(cfg.get("min_reduced_emi"), "min_reduced_emi"),
            allow_moratorium=bool(cfg.get("allow_moratorium", False)),
            max_moratorium_months=_opt_int(cfg.get("max_moratorium_months")),
            moratorium_interest=moratorium_interest,
        )

    def resolve_rate(self, existing_rate: Decimal) -> Decimal:
        if self.interest_rate_mode == "FIXED":
            return self.interest_rate_value  # type: ignore[return-value]
        if self.interest_rate_mode == "SPREAD":
            return existing_rate + self.interest_rate_value  # type: ignore[operator]
        return existing_rate

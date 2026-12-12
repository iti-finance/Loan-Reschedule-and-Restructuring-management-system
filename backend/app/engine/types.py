"""Value types shared by the calculation engine."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Optional


class EngineError(ValueError):
    """Raised when inputs are invalid or a calculation is not possible.

    The engine never silently corrects bad data: it raises with a message that
    can be shown to the user.
    """

    def __init__(self, message: str, code: str = "CALCULATION_ERROR", field: str | None = None,
                 minimum: Decimal | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.field = field
        self.minimum = minimum              # the lowest acceptable value for ``field``, when one is known
        self.scheme: str | None = None      # set by the API: which scenario (rescheduling / restructuring) failed


class Frequency(str, Enum):
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"
    HALF_YEARLY = "HALF_YEARLY"

    @property
    def periods_per_year(self) -> int:
        return {"MONTHLY": 12, "QUARTERLY": 4, "HALF_YEARLY": 2}[self.value]

    @property
    def months(self) -> int:
        return 12 // self.periods_per_year


class DayCount(str, Enum):
    """Interest accrual convention.

    PERIODIC_30_360 : interest = opening * annual_rate / periods_per_year
                      (each instalment period treated as equal; standard EMI basis)
    ACTUAL_365      : interest = opening * annual_rate * actual_days / 365
    ACTUAL_360      : interest = opening * annual_rate * actual_days / 360
    """

    PERIODIC_30_360 = "PERIODIC_30_360"
    ACTUAL_365 = "ACTUAL_365"
    ACTUAL_360 = "ACTUAL_360"


class RoundingMode(str, Enum):
    HALF_UP = "HALF_UP"
    UP = "UP"          # ceiling (away from zero)
    DOWN = "DOWN"      # floor (towards zero)


@dataclass(frozen=True)
class RoundingRule:
    """How EMI and per-instalment components are rounded.

    emi_unit       : EMI is rounded to a multiple of this (e.g. 1 = whole rupee, 10, 0.01)
    emi_mode       : rounding mode applied to the EMI
    component_unit : interest/principal components rounded to this (normally 0.01)
    """

    emi_unit: Decimal = Decimal("1")
    emi_mode: RoundingMode = RoundingMode.HALF_UP
    component_unit: Decimal = Decimal("0.01")

    @staticmethod
    def from_dict(d: dict | None) -> "RoundingRule":
        if not d:
            return RoundingRule()
        return RoundingRule(
            emi_unit=Decimal(str(d.get("emi_unit", "1"))),
            emi_mode=RoundingMode(d.get("emi_mode", "HALF_UP")),
            component_unit=Decimal(str(d.get("component_unit", "0.01"))),
        )

    def to_dict(self) -> dict:
        return {
            "emi_unit": str(self.emi_unit),
            "emi_mode": self.emi_mode.value,
            "component_unit": str(self.component_unit),
        }


@dataclass
class ScheduleRow:
    instalment_no: int
    due_date: date
    opening_principal: Decimal
    emi: Decimal
    principal_component: Decimal
    interest_component: Decimal
    closing_principal: Decimal
    cumulative_interest: Decimal
    days: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["due_date"] = self.due_date.isoformat()
        for k, v in d.items():
            if isinstance(v, Decimal):
                d[k] = str(v)
        return d


@dataclass
class ScheduleSummary:
    instalments: int
    total_principal: Decimal
    total_interest: Decimal
    total_payment: Decimal
    first_due_date: Optional[date]
    maturity_date: Optional[date]
    regular_emi: Decimal
    last_instalment: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "instalments": self.instalments,
            "total_principal": str(self.total_principal),
            "total_interest": str(self.total_interest),
            "total_payment": str(self.total_payment),
            "first_due_date": self.first_due_date.isoformat() if self.first_due_date else None,
            "maturity_date": self.maturity_date.isoformat() if self.maturity_date else None,
            "regular_emi": str(self.regular_emi),
            "last_instalment": str(self.last_instalment),
        }


@dataclass
class Schedule:
    rows: list[ScheduleRow] = field(default_factory=list)
    summary: Optional[ScheduleSummary] = None
    basis: str = "COMPUTED"  # COMPUTED | ACTUAL_UPLOADED
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "basis": self.basis,
            "notes": list(self.notes),
            "summary": self.summary.to_dict() if self.summary else None,
            "rows": [r.to_dict() for r in self.rows],
        }

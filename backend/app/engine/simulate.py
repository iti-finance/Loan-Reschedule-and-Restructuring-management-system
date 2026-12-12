"""Engine facade: one call produces existing + proposed scenarios, comparison and explanation."""
from __future__ import annotations

from typing import Any, Optional

from . import ENGINE_VERSION
from .comparison import compare, compare_schedules
from .explanation import benefit_dashboard, generate_explanation
from .policy import SchemePolicy
from .scenarios import LoanState, ProposalInput, ScenarioResult, build_existing, build_rescheduling, build_restructuring
from .types import EngineError


def run_scenario(loan: LoanState, policy: SchemePolicy, proposal: ProposalInput,
                 existing: Optional[ScenarioResult] = None) -> dict[str, Any]:
    existing = existing or build_existing(loan)
    if policy.scheme_type == "RESCHEDULING":
        proposed = build_rescheduling(loan, policy, proposal, existing)
    elif policy.scheme_type == "RESTRUCTURING":
        proposed = build_restructuring(loan, policy, proposal, existing)
    else:
        raise EngineError(f"Unknown scheme type {policy.scheme_type}", code="INVALID_SCHEME_TYPE")
    comp = compare(existing, proposed)
    return {
        "engine_version": ENGINE_VERSION,
        "existing": existing,
        "proposed": proposed,
        "comparison": comp,
        "explanation": generate_explanation(existing, proposed, comp),
        "benefit": benefit_dashboard(existing, proposed, comp),
        "schedule_comparison": compare_schedules(existing, proposed),
    }


def serialise(result: dict[str, Any], include_schedule: bool = True) -> dict[str, Any]:
    return {
        "engine_version": result["engine_version"],
        "existing": result["existing"].to_dict(include_schedule),
        "proposed": result["proposed"].to_dict(include_schedule),
        "comparison": result["comparison"].to_dict(),
        "explanation": result["explanation"],
        "benefit": result["benefit"],
    }

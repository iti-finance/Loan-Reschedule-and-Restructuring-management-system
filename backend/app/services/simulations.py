"""Simulation orchestration: run engine, persist immutable results, reproduce on demand."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import undefer, Session, selectinload

from app.core.exceptions import AppError, NotFound
from app.engine.policy import SchemePolicy
from app.engine.scenarios import ProposalInput, ScenarioResult, build_existing
from app.engine.simulate import run_scenario, serialise
from app.engine.types import EngineError
from app.models import (
    ApprovalWorkflow,
    LoanAccount,
    ProposedRepaymentSchedule,
    SchemeVersion,
    SignedAcceptance,
    Simulation,
    SimulationParameter,
    SimulationResult,
    User,
)
from app.schemas import PreviewRequest, ProposalParams, SimulationCreate
from app.services.loans import ensure_no_relief_given, get_loan, implemented_on, loan_snapshot, state_from_snapshot, to_loan_state
from app.services.workflow import BULK_SKIP_REASONS, bulk_approve_blocker, history_overrides


def get_version(db: Session, version_id: int, require_active: bool = True) -> SchemeVersion:
    v = db.get(SchemeVersion, version_id)
    if not v:
        raise NotFound("Scheme version")
    if require_active and (v.status != "ACTIVE" or not v.scheme.is_active):
        raise AppError("Scheme version is not active", "SCHEME_NOT_ACTIVE", 422)
    return v


def policy_of(v: SchemeVersion) -> SchemePolicy:
    return SchemePolicy.from_config(v.scheme.scheme_type, v.config)


def to_proposal(p: ProposalParams, evaluation_date: Optional[date] = None) -> ProposalInput:
    """evaluation_date: the date scheme validity is checked on (None = today)."""
    return ProposalInput(tenure_mode=p.tenure_mode, proposed_emi=p.proposed_emi,
                         additional_tenure=p.additional_tenure, proposed_maturity_date=p.proposed_maturity_date,
                         next_due_date=p.next_due_date,
                         reduced_emi=p.reduced_emi, reduced_emi_months=p.reduced_emi_months,
                         moratorium_months=p.moratorium_months,
                         moratorium_emi_basis=p.moratorium_emi_basis or "RECALCULATED",
                         emi_after_basis=p.emi_after_basis or "CONTRACTUAL",
                         evaluation_date=evaluation_date)


def preview(db: Session, req: PreviewRequest, branch_id: Optional[list[int]]) -> dict[str, Any]:
    """Non-persistent three-column simulation (existing / rescheduled / restructured)."""
    loan = get_loan(db, req.loan_account_id, branch_id)
    ensure_no_relief_given(db, loan)
    state = to_loan_state(loan)
    existing = build_existing(state)
    out: dict[str, Any] = {"loan_account_id": loan.id, "existing": existing.to_dict(req.include_schedules),
                           "rescheduling": None, "restructuring": None}
    for key, vid, params in (("rescheduling", req.rescheduling_scheme_version_id, req.rescheduling),
                             ("restructuring", req.restructuring_scheme_version_id, req.restructuring)):
        if vid and params:
            v = get_version(db, vid)
            expected = key.upper()
            if v.scheme.scheme_type != expected:
                raise AppError(f"Scheme version {vid} is not a {key} scheme", "SCHEME_TYPE_MISMATCH", 422)
            try:
                res = run_scenario(state, policy_of(v), to_proposal(params), existing)
            except EngineError as e:
                e.scheme = key    # so the simulator can point at the field in the right panel
                raise
            s = serialise(res, req.include_schedules)
            out[key] = {"scheme_version_id": v.id, "scheme_name": v.scheme.name, "version_no": v.version_no,
                        "proposed": s["proposed"], "comparison": s["comparison"],
                        "explanation": s["explanation"], "benefit": s["benefit"]}
    return out


def _next_ref(db: Session) -> str:
    today = date.today().strftime("%Y%m%d")
    count = db.scalar(select(func.count(Simulation.id)).where(Simulation.simulation_ref.like(f"SIM-{today}-%"))) or 0
    return f"SIM-{today}-{count + 1:05d}"


def _result_row(scenario: str, r: ScenarioResult) -> SimulationResult:
    return SimulationResult(
        scenario=scenario, principal_outstanding=r.principal_outstanding, interest_rate=r.interest_rate,
        emi=r.emi, remaining_tenure=r.remaining_tenure, total_future_interest=r.total_future_interest,
        total_future_repayment=r.total_future_repayment, overdue_total=r.overdue_total,
        overdue_capitalised=r.overdue_capitalised, overdue_payable_separately=r.overdue_payable_separately,
        processing_fee=r.processing_fee, maturity_date=r.maturity_date, result_json=r.to_dict(include_schedule=False),
    )


def create_simulation(db: Session, data: SimulationCreate, user: User, branch_id: Optional[list[int]],
                      parent: Optional[Simulation] = None) -> Simulation:
    loan = get_loan(db, data.loan_account_id, branch_id)
    ensure_no_relief_given(db, loan)
    version = get_version(db, data.scheme_version_id)
    snap = loan_snapshot(loan)
    state = state_from_snapshot(snap)
    res = run_scenario(state, policy_of(version), to_proposal(data.params))
    proposed: ScenarioResult = res["proposed"]

    sim = Simulation(
        simulation_ref=_next_ref(db), loan_account_id=loan.id, scheme_version_id=version.id,
        scheme_type=version.scheme.scheme_type, status="DRAFT", engine_version=res["engine_version"],
        input_snapshot={"loan": snap, "params": data.params.model_dump(mode="json"),
                        "comparison": res["comparison"].to_dict(), "benefit": res["benefit"],
                        "generated_explanation": res["explanation"]},
        explanation_text=data.explanation_text or res["explanation"],
        explanation_edited=bool(data.explanation_text and data.explanation_text != res["explanation"]),
        has_blocking_violations=proposed.has_blocking_violations, created_by=user.id,
        revision_no=(parent.revision_no + 1) if parent else 1,
        parent_simulation_id=parent.id if parent else None,
    )
    for k, v in data.params.model_dump(mode="json").items():
        sim.parameters.append(SimulationParameter(param_key=k, param_value=None if v is None else str(v)))
    sim.workflow = ApprovalWorkflow(current_status="DRAFT", maker_id=user.id)
    sim.results.append(_result_row("EXISTING", res["existing"]))
    sim.results.append(_result_row("PROPOSED", proposed))
    db.add(sim)
    db.flush()
    for scen, r in (("EXISTING", res["existing"]), ("PROPOSED", proposed)):
        db.add_all([ProposedRepaymentSchedule(
            simulation_id=sim.id, scenario=scen, instalment_no=row.instalment_no, due_date=row.due_date,
            opening_principal=row.opening_principal, emi=row.emi, principal_component=row.principal_component,
            interest_component=row.interest_component, closing_principal=row.closing_principal,
            cumulative_interest=row.cumulative_interest) for row in r.schedule.rows])
    db.flush()
    db.refresh(sim)
    return sim


def get_simulation(db: Session, sim_id: int, branch_id: Optional[list[int]] = None) -> Simulation:
    sim = db.get(Simulation, sim_id)
    if not sim or sim.is_deleted:
        raise NotFound("Simulation")
    if branch_id is not None and sim.loan.branch_id not in branch_id:
        raise NotFound("Simulation")
    return sim


def selection_summary(db: Session, ids: list[int], branch_id: Optional[list[int]], user: User) -> dict[str, Any]:
    """Totals over a set of saved proposals, read from their stored results (nothing is recalculated).

    Used before a bulk approval; ``will_approve`` / ``skipped`` apply the same rules as the approval itself."""
    q = (select(Simulation).join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .where(Simulation.id.in_(ids), Simulation.is_deleted.is_(False))
         .options(selectinload(Simulation.results), selectinload(Simulation.workflow)))
    if branch_id is not None:
        q = q.where(LoanAccount.branch_id.in_(branch_id))
    sims = db.scalars(q).unique().all()

    zero = Decimal("0")
    skipped = {k: 0 for k in BULK_SKIP_REASONS}
    principal_now = principal_after = principal_max = zero
    overdue_cap = mora_cap = extra_total = zero
    extra_max: Optional[Decimal] = None
    emi_now = emi_after = emi_first = zero
    max_tenure = max_ext = ext_total = 0
    latest: Optional[date] = None
    latest_ref = None
    latest_now: Optional[date] = None
    latest_now_ref = None
    pushed_later = resched = restruct = with_mora = with_reduced = max_mora = 0
    in_relief = max_relief = min_relief = 0
    for sim in sims:
        reason = bulk_approve_blocker(sim, user)
        if reason:
            skipped[reason] += 1
        if sim.scheme_type == "RESCHEDULING":
            resched += 1
        else:
            restruct += 1
        res = {r.scenario: r for r in sim.results}
        e, p = res.get("EXISTING"), res.get("PROPOSED")
        if not (e and p):
            continue
        pj = p.result_json or {}
        principal_now += e.principal_outstanding
        principal_after += p.principal_outstanding
        principal_max = max(principal_max, p.principal_outstanding)
        overdue_cap += p.overdue_capitalised
        if pj.get("moratorium_interest") == "CAPITALISE":
            mora_cap += Decimal(str(pj.get("moratorium_interest_amount") or 0))
        extra = p.total_future_interest - e.total_future_interest
        extra_total += extra
        extra_max = extra if extra_max is None else max(extra_max, extra)
        emi_now += e.emi
        emi_first += p.emi
        after = pj.get("emi_after_period")
        emi_after += Decimal(str(after)) if after is not None else p.emi
        ext = p.remaining_tenure - e.remaining_tenure
        max_tenure = max(max_tenure, p.remaining_tenure)
        max_ext = max(max_ext, ext)
        ext_total += ext
        if p.maturity_date and (latest is None or p.maturity_date > latest):
            latest, latest_ref = p.maturity_date, sim.simulation_ref
        if e.maturity_date and (latest_now is None or e.maturity_date > latest_now):
            latest_now, latest_now_ref = e.maturity_date, sim.simulation_ref
        if p.maturity_date and e.maturity_date and p.maturity_date > e.maturity_date:
            pushed_later += 1
        mora = max(int(pj.get("moratorium_months") or 0), int(pj.get("pre_moratorium_months") or 0))
        if mora:
            with_mora += 1
            max_mora = max(max_mora, mora)
        if pj.get("reduced_emi_months"):
            with_reduced += 1
        # Months at a lower EMI before the regular EMI applies: moratorium, or (moratorium +) reduced-EMI period.
        relief = int(pj.get("moratorium_months") or 0) + int(pj.get("pre_moratorium_months") or 0) \
            + int(pj.get("reduced_emi_months") or 0)
        if relief:
            in_relief += 1
            max_relief = max(max_relief, relief)
            min_relief = relief if in_relief == 1 else min(min_relief, relief)

    n = len(sims)
    s = lambda d: str(d.quantize(Decimal("0.01")))  # noqa: E731
    return {
        "count": n, "not_found": len(set(ids)) - n,
        "will_approve": n - sum(skipped.values()),
        "skipped": [{"key": k, "label": BULK_SKIP_REASONS[k], "count": c} for k, c in skipped.items() if c],
        "principal_existing": s(principal_now), "principal_proposed": s(principal_after), "principal_max": s(principal_max),
        "overdue_capitalised": s(overdue_cap), "moratorium_interest_capitalised": s(mora_cap),
        "interest_capitalised": s(overdue_cap + mora_cap),
        "additional_interest": s(extra_total), "additional_interest_max": s(extra_max or zero),
        "additional_interest_avg": s(extra_total / n if n else zero),
        "max_tenure": max_tenure, "max_extension": max_ext, "avg_extension": round(ext_total / n, 1) if n else 0,
        "latest_maturity": latest.isoformat() if latest else None, "latest_maturity_ref": latest_ref,
        # The same, before relief: the latest maturity across these loans on their current terms.
        "latest_maturity_existing": latest_now.isoformat() if latest_now else None,
        "latest_maturity_existing_ref": latest_now_ref,
        "maturity_pushed_later": pushed_later,
        "emi_existing": s(emi_now), "emi_proposed": s(emi_after), "emi_first_instalment": s(emi_first),
        # Loans with a moratorium / reduced-EMI period, and how long it lasts (months, shortest and longest).
        "in_relief": in_relief, "min_relief_months": min_relief, "max_relief_months": max_relief,
        "rescheduling": resched, "restructuring": restruct,
        "with_moratorium": with_mora, "max_moratorium_months": max_mora, "with_reduced_emi": with_reduced,
    }


def schedule_rows(db: Session, sim_id: int, scenario: str) -> list[dict]:
    rows = db.scalars(select(ProposedRepaymentSchedule).options(undefer(ProposedRepaymentSchedule.report_instalment_no)).where(
        ProposedRepaymentSchedule.simulation_id == sim_id, ProposedRepaymentSchedule.scenario == scenario)
        .order_by(ProposedRepaymentSchedule.instalment_no)).all()
    return [{"instalment_no": r.report_instalment_no, "due_date": r.due_date.isoformat(),
             "opening_principal": str(r.opening_principal), "emi": str(r.emi),
             "principal_component": str(r.principal_component), "interest_component": str(r.interest_component),
             "closing_principal": str(r.closing_principal), "cumulative_interest": str(r.cumulative_interest)}
            for r in rows]


def simulation_summary(sim: Simulation) -> dict[str, Any]:
    res = {r.scenario: r for r in sim.results}
    e, p = res.get("EXISTING"), res.get("PROPOSED")
    wf = sim.workflow
    impl = implemented_on(sim)
    pj = (p.result_json or {}) if p else {}
    return {
        "id": sim.id, "simulation_ref": sim.simulation_ref, "scheme_type": sim.scheme_type,
        "status": wf.current_status if wf else sim.status, "revision_no": sim.revision_no,
        "is_locked": sim.is_locked, "loan_account_id": sim.loan_account_id,
        "loan_account_number": sim.loan.loan_account_number, "customer_name": sim.loan.borrower.name,
        "branch": sim.loan.branch.name, "product": sim.loan.product.name,
        "scheme_name": sim.scheme_version.scheme.name, "scheme_version_no": sim.scheme_version.version_no,
        "existing_emi": str(e.emi) if e else None, "proposed_emi": str(p.emi) if p else None,
        # proposed_emi applies only to the first moratorium / reduced-EMI instalments when these are set.
        "moratorium_months": pj.get("moratorium_months") or 0,
        "reduced_emi_months": pj.get("reduced_emi_months") or 0,
        "pre_moratorium_months": pj.get("pre_moratorium_months") or 0,   # no-EMI months before the reduced period
        "emi_after_period": pj.get("emi_after_period"),
        "overdue_capitalised": str(p.overdue_capitalised) if p else None,
        "additional_interest": str(p.total_future_interest - e.total_future_interest) if e and p else None,
        "has_blocking_violations": sim.has_blocking_violations,
        "existing_tenure": e.remaining_tenure if e else None, "proposed_tenure": p.remaining_tenure if p else None,
        "implementation_reference": wf.implementation_reference if wf else None,
        "implemented_on": impl.isoformat() if impl else None,
        "signed_copy": bool(sim.signed_acceptances),
        "batch_id": sim.batch_id,
        "created_by": sim.creator.full_name, "created_at": sim.created_at.isoformat() if sim.created_at else None,
    }


def simulation_detail(db: Session, sim: Simulation) -> dict[str, Any]:
    res = {r.scenario: r for r in sim.results}
    wf = sim.workflow
    loan_snapshot = dict(sim.input_snapshot.get("loan") or {})
    # Older saved proposals lack this display/numbering field; use the linked loan as a fallback.
    loan_snapshot.setdefault("original_tenure", sim.loan.original_tenure)
    return {
        **simulation_summary(sim),
        "engine_version": sim.engine_version,
        "scheme_version_id": sim.scheme_version_id,
        "scheme_config": sim.scheme_version.config,
        "loan_snapshot": loan_snapshot,
        "params": sim.input_snapshot.get("params"),
        "comparison": sim.input_snapshot.get("comparison"),
        "benefit": sim.input_snapshot.get("benefit"),
        "generated_explanation": sim.input_snapshot.get("generated_explanation"),
        "explanation_text": sim.explanation_text,
        "explanation_edited": sim.explanation_edited,
        "existing": res["EXISTING"].result_json if "EXISTING" in res else None,
        "proposed": res["PROPOSED"].result_json if "PROPOSED" in res else None,
        "existing_schedule": schedule_rows(db, sim.id, "EXISTING"),
        "proposed_schedule": schedule_rows(db, sim.id, "PROPOSED"),
        "workflow": {
            "status": wf.current_status, "maker_id": wf.maker_id, "checker_id": wf.checker_id,
            "checker_verified": wf.checker_verified, "approver_id": wf.approver_id,
            "submitted_at": wf.submitted_at.isoformat() if wf.submitted_at else None,
            "decided_at": wf.decided_at.isoformat() if wf.decided_at else None,
            "implementation_reference": wf.implementation_reference,
            "history": [{"action": h.action, "from_status": h.from_status, "to_status": h.to_status,
                         "remarks": h.remarks, "acted_by": h.actor.full_name,
                         # the actor's current role and code (roles are not versioned per action)
                         "actor_role": h.actor.role.name if h.actor.role else None,
                         "actor_code": h.actor.employee_code,
                         "segregation_override": ov,
                         "acted_at": h.acted_at.isoformat()}
                        for h, ov in zip(wf.history, history_overrides(wf.maker_id, wf.history))],
        } if wf else None,
        "signed_acceptances": [signed_acceptance_out(a) for a in reversed(sim.signed_acceptances)],
    }


def signed_acceptance_out(a: SignedAcceptance) -> dict[str, Any]:
    return {"id": a.id, "file_name": a.original_filename, "content_type": a.content_type, "file_size": a.file_size,
            "sha256": a.file_sha256, "signed_on": a.signed_on.isoformat() if a.signed_on else None,
            "remarks": a.remarks, "uploaded_by": a.uploader.full_name,
            "uploaded_at": a.created_at.isoformat() if a.created_at else None}


def verify_reproducibility(db: Session, sim: Simulation) -> dict[str, Any]:
    """Re-run the engine from the frozen snapshot + original scheme version and diff key figures."""
    state = state_from_snapshot(sim.input_snapshot["loan"])
    params = ProposalParams(**sim.input_snapshot["params"])
    # validity is judged on the day the simulation was saved, not the day it is re-checked
    run_on = sim.created_at.date() if sim.created_at else None
    res = run_scenario(state, policy_of(sim.scheme_version), to_proposal(params, run_on))
    stored = {r.scenario: r for r in sim.results}
    diffs = []
    for scen, r in (("EXISTING", res["existing"]), ("PROPOSED", res["proposed"])):
        s = stored[scen]
        for f in ("principal_outstanding", "emi", "remaining_tenure", "total_future_interest",
                  "total_future_repayment", "overdue_capitalised"):
            a, b = getattr(s, f), getattr(r, f)
            if Decimal(str(a)) != Decimal(str(b)):
                diffs.append({"scenario": scen, "field": f, "stored": str(a), "recomputed": str(b)})
    return {"reproducible": not diffs, "differences": diffs, "engine_version_stored": sim.engine_version,
            "engine_version_now": res["engine_version"], "checked_at": datetime.now(timezone.utc).isoformat()}


def update_explanation(sim: Simulation, text: str) -> None:
    if sim.is_locked or (sim.workflow and sim.workflow.current_status not in ("DRAFT",)):
        raise AppError("Explanation can only be edited while the proposal is in Draft", "LOCKED", 409)
    sim.explanation_text = text
    sim.explanation_edited = text != sim.input_snapshot.get("generated_explanation")

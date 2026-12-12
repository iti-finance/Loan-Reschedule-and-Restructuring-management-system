"""Maker-checker-approver state machine.

DRAFT -> SUBMITTED -> UNDER_REVIEW -> APPROVED | REJECTED -> COMMUNICATED -> IMPLEMENTED
The checker VERIFIES a submitted proposal in one step: it becomes its checker and the proposal moves to
UNDER_REVIEW, verified, waiting for the approver. (START_REVIEW, the former separate "pick it up" step, is still
accepted for API clients but no longer offered; proposals already under review unverified are verified as before.)
Checker may RETURN to DRAFT for correction; the maker may WITHDRAW a submission until it is verified. Approved/rejected proposals are locked;
changes require a controlled revision (new simulation, revision_no + 1).
IMPLEMENT only records the LMS reference; it never modifies the live loan. The borrower-signed proposal
is not required for it: it may be uploaded afterwards, and until then the proposal shows "signed copy pending".
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.core.exceptions import AppError, Forbidden
from app.models import ApprovalHistory, Simulation, User
from app.schemas import WorkflowAction
from app.services.audit import write_audit


@dataclass(frozen=True)
class Transition:
    from_states: tuple[str, ...]
    to_state: Optional[str]          # None = status unchanged
    permission: str
    remarks_required: bool = False


TRANSITIONS: dict[str, Transition] = {
    "SUBMIT": Transition(("DRAFT",), "SUBMITTED", "workflow:submit"),
    # The maker may pull a submission back to DRAFT until a checker has verified it.
    "WITHDRAW": Transition(("SUBMITTED",), "DRAFT", "workflow:submit"),
    "START_REVIEW": Transition(("SUBMITTED",), "UNDER_REVIEW", "workflow:check"),
    # from SUBMITTED: claim + verify in one step (to UNDER_REVIEW); from UNDER_REVIEW: status unchanged
    "VERIFY": Transition(("SUBMITTED", "UNDER_REVIEW"), "UNDER_REVIEW", "workflow:check"),
    "RETURN": Transition(("SUBMITTED", "UNDER_REVIEW"), "DRAFT", "workflow:check", remarks_required=True),
    "APPROVE": Transition(("UNDER_REVIEW",), "APPROVED", "workflow:approve"),
    "REJECT": Transition(("UNDER_REVIEW",), "REJECTED", "workflow:approve", remarks_required=True),
    "COMMUNICATE": Transition(("APPROVED",), "COMMUNICATED", "workflow:submit"),
    "IMPLEMENT": Transition(("COMMUNICATED",), "IMPLEMENTED", "workflow:implement"),
}


HIDDEN_ACTIONS = {"START_REVIEW"}   # still accepted, but VERIFY covers it: never offered as a button

# A revision in one of these states replaces the proposal it was revised from (and that one's ancestors).
SUPERSEDING_STATES = ("APPROVED", "COMMUNICATED", "IMPLEMENTED")
# Actions refused on a superseded proposal: the borrower gets the newer revision, never the older one.
BLOCKED_WHEN_SUPERSEDED = ("COMMUNICATE", "IMPLEMENT")


def superseded_by(db: Session, sim_ids: list[int]) -> dict[int, str]:
    """For each given proposal that a later revision has replaced, that revision's reference.

    A proposal is superseded once any revision made from it, directly or through further revisions, has been
    approved (or gone further). A revision still in draft, under review or rejected supersedes nothing, so the
    approved original stays usable until its replacement is approved. Where several qualify, the newest wins."""
    asked = set(sim_ids)
    parent_of: dict[int, int] = {}             # every revision made from an asked proposal, at any depth
    live: list[tuple[int, str]] = []           # those of them approved or further: (id, ref)
    seen, frontier = set(asked), list(asked)
    for _ in range(50):                        # revision chains are short; the bound only guards against cycles
        if not frontier:
            break
        rows = db.execute(select(Simulation.id, Simulation.parent_simulation_id, Simulation.simulation_ref,
                                 Simulation.status)
                          .where(Simulation.parent_simulation_id.in_(frontier), Simulation.is_deleted.is_(False))).all()
        frontier = []
        for cid, pid, ref, status in rows:
            parent_of[cid] = pid
            if status in SUPERSEDING_STATES:
                live.append((cid, ref))
            if cid not in seen:
                seen.add(cid)
                frontier.append(cid)
    out: dict[int, tuple[int, str]] = {}
    for cid, ref in live:                      # credit each live revision to every asked proposal above it
        node, hops = parent_of.get(cid), 0
        while node is not None and hops < 50:
            if node in asked and (node not in out or cid > out[node][0]):
                out[node] = (cid, ref)
            node, hops = parent_of.get(node), hops + 1
    return {k: ref for k, (_, ref) in out.items()}


def allowed_actions(sim: Simulation, user: User) -> list[str]:
    wf = sim.workflow
    out = []
    for name, t in TRANSITIONS.items():
        if name in HIDDEN_ACTIONS:
            continue
        if wf.current_status in t.from_states and t.permission in user.permission_codes:
            try:
                _guard(name, sim, user, WorkflowAction(action=name, remarks="x", implementation_reference="x"))
                out.append(name)
            except AppError:
                pass
    return out


SEGREGATION_OVERRIDE = "workflow:override_segregation"


def _segregation_override(action: str, sim: Simulation, user: User) -> bool:
    """True when this action is allowed only because the user holds the override permission,
    i.e. they are acting in more than one workflow role on the same proposal."""
    wf = sim.workflow
    if SEGREGATION_OVERRIDE not in user.permission_codes:
        return False
    if action in ("SUBMIT", "WITHDRAW"):
        return user.id != wf.maker_id
    if action in ("START_REVIEW", "VERIFY", "RETURN"):
        return user.id == wf.maker_id
    if action in ("APPROVE", "REJECT"):
        return user.id in (wf.maker_id, wf.checker_id)
    return False


def history_overrides(maker_id: int, history: list) -> list[bool]:
    """Per history row (oldest first): whether that action needed the segregation override.

    Replays the same rule as `_segregation_override`, tracking the checker as it was at each step
    (SUBMIT clears it, START_REVIEW sets it), so past rows are flagged exactly without storing a flag."""
    checker = None
    out = []
    for h in history:
        actor, a = h.acted_by, h.action
        if a in ("SUBMIT", "WITHDRAW"):
            out.append(actor != maker_id)
        elif a in ("START_REVIEW", "VERIFY", "RETURN"):
            out.append(actor == maker_id)
        elif a in ("APPROVE", "REJECT"):
            out.append(actor in (maker_id, checker))
        else:
            out.append(False)
        if a == "SUBMIT":
            checker = None
        elif a == "START_REVIEW" or (a == "VERIFY" and checker is None):   # VERIFY straight from SUBMITTED
            checker = actor
    return out


def over_authority_limit(sim: Simulation):
    """The scheme's approval authority limit when the revised principal exceeds it, else None."""
    limit = sim.scheme_version.config.get("approval_authority_limit")
    proposed = next((r for r in sim.results if r.scenario == "PROPOSED"), None)
    if limit and proposed and Decimal(str(proposed.principal_outstanding)) > Decimal(str(limit)):
        return limit
    return None


# Reasons a bulk "review, verify and approve" by an administrator would skip a proposal (see bulk_approve).
BULK_SKIP_REASONS = {
    "STATUS": "Not submitted or under review",
    "OTHER_CHECKER": "Under review by another checker who has not verified it",
    "POLICY": "Blocking policy violations",
    "LIMIT": "Above the approval authority limit",
}


def bulk_approve_blocker(sim: Simulation, user: User) -> Optional[str]:
    """Which BULK_SKIP_REASONS key would stop an override holder taking this proposal to APPROVED, if any.
    Mirrors the checks `apply_action` makes on START_REVIEW, VERIFY and APPROVE."""
    wf = sim.workflow
    if wf.current_status not in ("SUBMITTED", "UNDER_REVIEW"):
        return "STATUS"
    if wf.current_status == "UNDER_REVIEW" and not wf.checker_verified and wf.checker_id != user.id:
        return "OTHER_CHECKER"
    if sim.has_blocking_violations:
        return "POLICY"
    if over_authority_limit(sim) is not None:
        return "LIMIT"
    return None


def _guard(action: str, sim: Simulation, user: User, data: WorkflowAction) -> None:
    wf = sim.workflow
    # Holders of the override permission (Administrator) may act as maker, checker and
    # approver on the same proposal. Every other workflow rule still applies.
    override = SEGREGATION_OVERRIDE in user.permission_codes
    if action == "SUBMIT":
        if user.id != wf.maker_id and not override:
            raise Forbidden("Only the maker who created the proposal can submit it")
        if sim.has_blocking_violations:
            raise AppError("Proposal has blocking policy violations and cannot be submitted", "POLICY_VIOLATION", 422)
        if not (sim.explanation_text or "").strip():
            raise AppError("Borrower explanation is required before submission", "MISSING_EXPLANATION", 422)
    elif action == "WITHDRAW":
        if user.id != wf.maker_id and not override:
            raise Forbidden("Only the maker who submitted the proposal can withdraw it")
    elif action in ("START_REVIEW", "VERIFY", "RETURN"):
        if user.id == wf.maker_id and not override:
            raise Forbidden("Maker cannot review their own proposal")
        if action == "VERIFY":
            # a submitted proposal has no checker yet: whoever verifies it becomes the checker
            if wf.current_status == "UNDER_REVIEW" and wf.checker_id != user.id:
                raise Forbidden("Only the assigned checker can verify")
            if wf.checker_verified:
                raise AppError("Proposal is already verified", "ALREADY_VERIFIED", 409)
        if action == "RETURN" and wf.current_status == "UNDER_REVIEW" and wf.checker_id not in (None, user.id):
            raise Forbidden("Only the assigned checker can return this proposal")
    elif action in ("APPROVE", "REJECT"):
        if user.id == wf.maker_id and not override:
            raise Forbidden("Maker cannot approve or reject their own proposal")
        if user.id == wf.checker_id and not override:
            raise Forbidden("Checker cannot also approve the same proposal")
        if not wf.checker_verified:
            raise AppError("Checker verification is pending", "NOT_VERIFIED", 422)
        if action == "APPROVE":
            if sim.has_blocking_violations:
                raise AppError("Proposal has blocking policy violations", "POLICY_VIOLATION", 422)
            limit = over_authority_limit(sim)
            if limit is not None:
                raise Forbidden(f"Revised principal exceeds approval authority limit of {limit}; escalate as per policy")
    if action in BLOCKED_WHEN_SUPERSEDED:
        db = object_session(sim)
        newer = db and superseded_by(db, [sim.id]).get(sim.id)
        if newer:
            raise AppError(f"Superseded by revision {newer}, which has been approved; "
                           f"{'communicate' if action == 'COMMUNICATE' else 'implement'} that revision instead",
                           "SUPERSEDED", 409)
    if action == "IMPLEMENT":
        # Relief is given only once per loan: a proposal made before another one on the same loan was
        # implemented can no longer be implemented itself.
        db = object_session(sim)
        done = db and db.scalar(select(Simulation.simulation_ref).where(
            Simulation.loan_account_id == sim.loan_account_id, Simulation.id != sim.id,
            Simulation.is_deleted.is_(False), Simulation.status == "IMPLEMENTED").limit(1))
        if done:
            raise AppError(f"Relief on this loan was already implemented under proposal {done}; "
                           "relief is allowed only once per loan", "RELIEF_ALREADY_GIVEN", 409)
        if not data.implementation_reference:
            raise AppError("LMS implementation reference is required", "MISSING_REFERENCE", 422)


def apply_action(db: Session, sim: Simulation, user: User, data: WorkflowAction,
                 request: Optional[Request] = None) -> Simulation:
    wf = sim.workflow
    t = TRANSITIONS[data.action]
    if wf.current_status not in t.from_states:
        raise AppError(f"Action {data.action} is not allowed when status is {wf.current_status}", "INVALID_TRANSITION", 409)
    if t.permission not in user.permission_codes:
        raise Forbidden(f"Missing permission {t.permission}")
    if t.remarks_required and not (data.remarks or "").strip():
        raise AppError("Remarks are required for this action", "REMARKS_REQUIRED", 422)
    _guard(data.action, sim, user, data)
    overridden = _segregation_override(data.action, sim, user)

    now = datetime.now(timezone.utc)
    from_status = wf.current_status
    to_status = t.to_state or from_status
    if data.action == "SUBMIT":
        wf.submitted_at = now
        wf.checker_id, wf.checker_verified = None, False
    elif data.action == "WITHDRAW":
        wf.submitted_at = None
    elif data.action == "START_REVIEW":
        wf.checker_id = user.id
    elif data.action == "VERIFY":
        if from_status == "SUBMITTED":
            wf.checker_id = user.id
        wf.checker_verified = True
    elif data.action == "RETURN":
        wf.checker_verified = False
    elif data.action in ("APPROVE", "REJECT"):
        wf.approver_id, wf.decided_at = user.id, now
        sim.is_locked = True
    elif data.action == "IMPLEMENT":
        wf.implementation_reference = data.implementation_reference
    wf.current_status = to_status
    sim.status = to_status
    wf.history.append(ApprovalHistory(action=data.action, from_status=from_status, to_status=to_status,
                                      remarks=data.remarks, acted_by=user.id, acted_at=now))
    write_audit(db, f"WORKFLOW_{data.action}", user, "simulation", sim.id,
                {"status": from_status}, {"status": to_status, "remarks": data.remarks,
                                          "implementation_reference": data.implementation_reference,
                                          "segregation_override": overridden}, request)
    db.flush()
    return sim

import hashlib
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import branch_scope, csv_list, get_current_user, require_permission
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError, Forbidden, NotFound
from app.models import (ApprovalWorkflow, Borrower, Branch, BorrowerProposal, LoanAccount, SignedAcceptance, Simulation,
                        User)
from app.schemas import (BulkApprove, BulkWorkflow, ExplanationUpdate, PreviewRequest, ProposalParams, SimulationCreate,
                         SimulationIds, WorkflowAction)
from app.services import documents
from app.services import simulations as svc
from app.services.audit import write_audit
from app.services.reports import DPD_BUCKETS, attention_simulation_ids, last_action_is
from app.services.uploads import read_table
from app.services.workflow import SEGREGATION_OVERRIDE, TRANSITIONS, allowed_actions, apply_action, superseded_by

router = APIRouter(prefix="/simulations", tags=["simulations"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Statuses each bulk action applies to (the "select all" lists of the Proposals page).
BULK_ACTION_STATES = {"APPROVE": ("SUBMITTED", "UNDER_REVIEW"), "COMMUNICATE": ("APPROVED",),
                      "IMPLEMENT": ("COMMUNICATED",)}


@router.post("/preview")
def preview(req: PreviewRequest, db: Session = Depends(get_db),
            user: User = Depends(require_permission("simulation:create"))):
    """Instant backend recalculation for the interactive three-column simulator (not saved)."""
    return svc.preview(db, req, branch_scope(user))


@router.post("/preview/schedules.{fmt}")
def preview_schedules_export(fmt: str, req: PreviewRequest, db: Session = Depends(get_db),
                             user: User = Depends(require_permission("simulation:create"))):
    """Download the simulator's repayment schedules (not saved): Existing plus each proposed scheme."""
    if fmt not in ("xlsx", "pdf"):
        raise AppError("Format must be xlsx or pdf", "INVALID_FORMAT", 422)
    loan = db.get(LoanAccount, req.loan_account_id)
    out = svc.preview(db, req.model_copy(update={"include_schedules": True}), branch_scope(user))
    schemes = [(label, out[key]) for key, label in (("rescheduling", "Rescheduled"), ("restructuring", "Restructured"))
               if out[key]]
    sections = [("Existing loan", out["existing"]["schedule"])] + [
        (f"{label} loan", r["proposed"]["schedule"]) for label, r in schemes]
    lan = loan.loan_account_number if loan else str(req.loan_account_id)
    name = f"{lan}_simulated_schedules.{fmt}"
    if fmt == "xlsx":
        # one row per metric: existing value, then each proposed scheme's value
        metrics: dict[str, list] = {}
        for i, (_, r) in enumerate(schemes):
            for m in r["comparison"]["metrics"]:
                row = metrics.setdefault(m["metric"], [m["label"], m["existing"]] + [""] * len(schemes))
                row[2 + i] = m["proposed"]
        summary = [["Metric", "Existing"] + [f"{label} ({r['scheme_name']} v{r['version_no']})" for label, r in schemes]]
        summary += list(metrics.values())
        return Response(documents.schedules_xlsx(sections, summary if schemes else None, lan), media_type=XLSX,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    data = documents.schedules_pdf(f"Simulated repayment schedules - {lan} (not saved)", sections)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("", status_code=201)
def create(data: SimulationCreate, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("simulation:create"))):
    sim = svc.create_simulation(db, data, user, branch_scope(user))
    write_audit(db, "SIMULATION_CREATED", user, "simulation", sim.id,
                new={"ref": sim.simulation_ref, "scheme_version_id": sim.scheme_version_id,
                     "params": data.params.model_dump(mode="json")}, request=request)
    return svc.simulation_detail(db, sim)


@router.get("")
def list_sims(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
              status: Optional[str] = None, scheme_type: Optional[str] = None,
              loan_account_id: Optional[int] = None, mine: bool = False, queue: Optional[str] = None,
              date_from: Optional[date] = None, date_to: Optional[date] = None, branch_id: Optional[str] = None,
              state: Optional[str] = None, product_id: Optional[str] = None, attention: Optional[str] = None,
              dpd_bucket: Optional[str] = None, returned: bool = False, batch_id: Optional[int] = None,
              approvable_ids: bool = False, actionable: Optional[str] = None,
              loan_number: Optional[str] = Query(None, max_length=40),
              search: Optional[str] = Query(None, max_length=60),
              db: Session = Depends(get_db), user: User = Depends(require_permission("simulation:read"))):
    """Dates select by creation day, as on the dashboard; ``attention`` is one of the dashboard's action-centre keys.

    ``loan_number``: part of the loan account number, ignoring case (e.g. "433948" or "lvgon17525").
    ``search``: part of the loan account number, the borrower's name or the proposal reference, ignoring case.

    Each item carries ``superseded_by``: the reference of an approved later revision that replaces it, or null.

    ``actionable`` (APPROVE, COMMUNICATE or IMPLEMENT): instead of a page, the ids of every proposal matching the
    filters that the bulk action could take (newest first, at most BATCH_ACTION_LIMIT), for "select all".
    ``approvable_ids`` is the same as ``actionable=APPROVE``."""
    if approvable_ids:
        actionable = "APPROVE"
    if actionable and actionable not in BULK_ACTION_STATES:
        raise AppError(f"actionable must be one of {', '.join(BULK_ACTION_STATES)}", "INVALID_FILTER", 422)
    q = (select(Simulation)
         .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
         .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .where(Simulation.is_deleted.is_(False)))
    scope = branch_scope(user)
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
    if date_from:
        q = q.where(Simulation.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        q = q.where(Simulation.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    # list filters take one value or several, comma-separated; a proposal matching any of them is kept
    branches, states, products = csv_list(branch_id, "branch_id", True), csv_list(state, "state"), \
        csv_list(product_id, "product_id", True)
    buckets, statuses, types = csv_list(dpd_bucket, "dpd_bucket"), csv_list(status, "status"), \
        csv_list(scheme_type, "scheme_type")
    if branches:
        q = q.where(LoanAccount.branch_id.in_(branches))
    if states:
        q = q.where(LoanAccount.branch_id.in_(select(Branch.id).where(Branch.state.in_(states))))
    if products:
        q = q.where(LoanAccount.product_id.in_(products))
    if attention:
        q = q.where(Simulation.id.in_(attention_simulation_ids(attention, scope)))
    if buckets:
        if any(b not in DPD_BUCKETS for b in buckets):
            raise AppError("Invalid DPD bucket", "INVALID_FILTER", 422)
        q = q.where(or_(*(LoanAccount.current_dpd.between(*DPD_BUCKETS[b]) for b in buckets)))
    if returned:  # last sent back by the checker
        q = q.where(last_action_is("RETURN"))
    if statuses:
        q = q.where(ApprovalWorkflow.current_status.in_(statuses))
    if types:
        q = q.where(Simulation.scheme_type.in_(types))
    if loan_account_id:
        q = q.where(Simulation.loan_account_id == loan_account_id)
    if loan_number and loan_number.strip():
        q = q.where(func.lower(LoanAccount.loan_account_number).contains(loan_number.strip().lower(), autoescape=True))
    if search and search.strip():
        term = " ".join(search.split()).lower()
        q = q.where(or_(func.lower(LoanAccount.loan_account_number).contains(term, autoescape=True),
                        func.lower(Simulation.simulation_ref).contains(term, autoescape=True),
                        LoanAccount.borrower_id.in_(select(Borrower.id).where(
                            func.lower(Borrower.name).contains(term, autoescape=True)))))
    if batch_id:
        q = q.where(Simulation.batch_id == batch_id)
    if mine:
        q = q.where(Simulation.created_by == user.id)
    if queue == "checker":
        q = q.where(ApprovalWorkflow.current_status.in_(["SUBMITTED", "UNDER_REVIEW"]),
                    ApprovalWorkflow.maker_id != user.id)
    elif queue == "approver":
        q = q.where(ApprovalWorkflow.current_status == "UNDER_REVIEW", ApprovalWorkflow.checker_verified.is_(True),
                    ApprovalWorkflow.maker_id != user.id)
    if actionable:
        q = q.where(ApprovalWorkflow.current_status.in_(BULK_ACTION_STATES[actionable]))
        total = db.scalar(select(func.count()).select_from(q.subquery()))
        ids = list(db.scalars(q.with_only_columns(Simulation.id).order_by(Simulation.id.desc())
                              .limit(settings.BATCH_ACTION_LIMIT)).all())
        if actionable in ("COMMUNICATE", "IMPLEMENT"):   # superseded revisions are refused, so never offered
            stale = superseded_by(db, ids)
            ids = [i for i in ids if i not in stale]
            total -= len(stale)
        return {"total": total, "ids": ids, "limit": settings.BATCH_ACTION_LIMIT}
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    sims = db.scalars(q.order_by(Simulation.id.desc()).limit(page_size).offset((page - 1) * page_size)).unique().all()
    newer = superseded_by(db, [s.id for s in sims])
    return {"total": total, "page": page, "page_size": page_size,
            "items": [{**svc.simulation_summary(s), "superseded_by": newer.get(s.id)} for s in sims]}


@router.get("/{sim_id}")
def detail(sim_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("simulation:read"))):
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    d = svc.simulation_detail(db, sim)
    d["allowed_actions"] = allowed_actions(sim, user)
    d["superseded_by"] = superseded_by(db, [sim.id]).get(sim.id)
    return d


@router.get("/{sim_id}/verify")
def verify(sim_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("simulation:read"))):
    """Independently recompute from the frozen inputs and scheme version; report any difference."""
    return svc.verify_reproducibility(db, svc.get_simulation(db, sim_id, branch_scope(user)))


@router.put("/{sim_id}/explanation")
def edit_explanation(sim_id: int, data: ExplanationUpdate, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("simulation:create"))):
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    if sim.created_by != user.id:
        raise Forbidden("Only the maker can edit the borrower explanation")
    old = sim.explanation_text
    svc.update_explanation(sim, data.explanation_text)
    write_audit(db, "EXPLANATION_EDITED", user, "simulation", sim.id, {"text": old}, {"text": data.explanation_text}, request)
    return {"explanation_text": sim.explanation_text, "explanation_edited": sim.explanation_edited}


@router.post("/{sim_id}/revise", status_code=201)
def revise(sim_id: int, params: ProposalParams, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("simulation:create"))):
    """Controlled revision: approved/rejected/returned proposals are never edited; a new revision is created."""
    parent = svc.get_simulation(db, sim_id, branch_scope(user))
    if parent.workflow.current_status not in ("DRAFT", "APPROVED", "REJECTED", "COMMUNICATED"):
        raise AppError("Proposal can be revised only when Draft, Approved, Rejected or Communicated", "INVALID_STATE", 409)
    new = svc.create_simulation(db, SimulationCreate(loan_account_id=parent.loan_account_id,
                                                     scheme_version_id=parent.scheme_version_id, params=params),
                                user, branch_scope(user), parent=parent)
    write_audit(db, "SIMULATION_REVISED", user, "simulation", new.id,
                {"parent": parent.simulation_ref}, {"ref": new.simulation_ref, "revision": new.revision_no}, request)
    return svc.simulation_detail(db, new)


@router.post("/{sim_id}/workflow")
def workflow(sim_id: int, data: WorkflowAction, request: Request, db: Session = Depends(get_db),
             user: User = Depends(get_current_user)):
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    apply_action(db, sim, user, data, request)
    d = svc.simulation_detail(db, sim)
    d["allowed_actions"] = allowed_actions(sim, user)
    return d


@router.post("/selection-summary")
def selection_summary(data: SimulationIds, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("workflow:check", "workflow:approve", SEGREGATION_OVERRIDE))):
    """KPIs over the proposals ticked for a bulk approval, including how many the approval would skip and why."""
    ids = list(dict.fromkeys(data.ids))
    if len(ids) > settings.BATCH_ACTION_LIMIT:
        raise AppError(f"Select at most {settings.BATCH_ACTION_LIMIT} proposals at a time", "TOO_MANY", 422)
    return svc.selection_summary(db, ids, branch_scope(user), user)


@router.post("/bulk-approve")
def bulk_approve(data: BulkApprove, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("workflow:check", "workflow:approve", SEGREGATION_OVERRIDE))):
    """Administrator only: take each proposal through VERIFY and APPROVE as needed.

    Every step goes through the normal workflow, so each is recorded in the proposal's history and the
    audit log (flagged as a segregation override where it is one), and every rule still applies: a
    proposal with blocking policy violations, over the approval authority limit, under review by another
    checker who has not verified it, or not awaiting approval is skipped with the reason. Each proposal
    is approved or left untouched as a whole."""
    ids = list(dict.fromkeys(data.ids))
    if len(ids) > settings.BATCH_ACTION_LIMIT:
        raise AppError(f"Select at most {settings.BATCH_ACTION_LIMIT} proposals at a time", "TOO_MANY", 422)
    remarks = (data.remarks or "").strip() or "Bulk review, verification and approval by administrator"
    scope = branch_scope(user)
    approved, skipped = [], []
    for sim_id in ids:
        ref = str(sim_id)
        try:
            sim = svc.get_simulation(db, sim_id, scope)
            ref = sim.simulation_ref
            with db.begin_nested():
                wf = sim.workflow
                # VERIFY takes a submitted proposal straight to verified (no separate start of review)
                if not wf.checker_verified:
                    apply_action(db, sim, user, WorkflowAction(action="VERIFY", remarks=remarks), request)
                apply_action(db, sim, user, WorkflowAction(action="APPROVE", remarks=remarks), request)
            approved.append(ref)
        except Exception as exc:  # one bad proposal must not stop the rest
            db.expire_all()
            skipped.append({"simulation_ref": ref, "reason": getattr(exc, "message", str(exc))})
    return {"approved": approved, "skipped": skipped}


def _bulk_steps(db: Session, user: User, request: Request, action: str, steps: list[tuple[object, Optional[WorkflowAction]]]) -> dict:
    """Apply one workflow action to each proposal: an id, a Simulation already looked up, or a (ref, reason)
    pair for an upload row that could not be used. Each goes through the normal workflow and its rules, so it is
    recorded in the proposal's history and the audit log; one that fails is skipped with the reason."""
    if len(steps) > settings.BATCH_ACTION_LIMIT:
        raise AppError(f"Select at most {settings.BATCH_ACTION_LIMIT} proposals at a time", "TOO_MANY", 422)
    if TRANSITIONS[action].permission not in user.permission_codes:
        raise Forbidden(f"Missing permission {TRANSITIONS[action].permission}")
    scope = branch_scope(user)
    done, skipped = [], []
    for target, data in steps:
        if isinstance(target, tuple):
            skipped.append({"simulation_ref": target[0], "reason": target[1]})
            continue
        ref = target.simulation_ref if isinstance(target, Simulation) else str(target)
        try:
            sim = target if isinstance(target, Simulation) else svc.get_simulation(db, target, scope)
            ref = sim.simulation_ref
            with db.begin_nested():
                apply_action(db, sim, user, data, request)
            done.append(ref)
        except Exception as exc:  # one bad proposal must not stop the rest
            db.expire_all()
            skipped.append({"simulation_ref": ref, "reason": getattr(exc, "message", str(exc))})
    return {"done": done, "skipped": skipped}


@router.post("/bulk-workflow")
def bulk_workflow(data: BulkWorkflow, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Mark several approved proposals as communicated to the borrower, or record LMS implementation of several
    communicated ones under one LMS reference. Proposals in another status are skipped with the reason.
    The borrower-signed copy is not required to implement; it can be uploaded afterwards."""
    ref = (data.implementation_reference or "").strip()
    if data.action == "IMPLEMENT" and not ref:
        raise AppError("LMS implementation reference is required", "MISSING_REFERENCE", 422)
    remarks = (data.remarks or "").strip() or None
    step = WorkflowAction(action=data.action, remarks=remarks, implementation_reference=ref or None)
    return _bulk_steps(db, user, request, data.action, [(i, step) for i in dict.fromkeys(data.ids)])


IMPLEMENT_HEADERS = ["Simulation_Ref", "Loan_No", "Customer_Name", "Branch", "Status", "Signed_Copy", "LMS_Reference"]


@router.post("/implement-template.xlsx")
def implement_template(data: SimulationIds, db: Session = Depends(get_db),
                       user: User = Depends(require_permission("workflow:implement"))):
    """Excel sheet of the selected proposals with an empty LMS_Reference column, to fill in and upload back."""
    ids = list(dict.fromkeys(data.ids))
    if len(ids) > settings.BATCH_ACTION_LIMIT:
        raise AppError(f"Select at most {settings.BATCH_ACTION_LIMIT} proposals at a time", "TOO_MANY", 422)
    q = (select(Simulation).join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .where(Simulation.id.in_(ids), Simulation.is_deleted.is_(False)).order_by(Simulation.id))
    scope = branch_scope(user)
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
    rows = [[s.simulation_ref, s.loan.loan_account_number, s.loan.borrower.name, s.loan.branch.name,
             s.workflow.current_status, "Yes" if s.signed_acceptances else "No", s.workflow.implementation_reference or ""]
            for s in db.scalars(q).unique().all()]
    content = documents.table_xlsx("LMS implementation", IMPLEMENT_HEADERS, rows)
    return Response(content, media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="lms_implementation_{date.today():%d-%m-%Y}.xlsx"'})


@router.post("/bulk-implement-upload")
async def bulk_implement_upload(request: Request, file: UploadFile = File(...), remarks: Optional[str] = Form(None),
                                db: Session = Depends(get_db), user: User = Depends(require_permission("workflow:implement"))):
    """Record LMS implementation from the filled-in template: one row per proposal, Simulation_Ref and its
    LMS_Reference. Rows without a reference are left alone; the others are implemented or skipped with the reason."""
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(f"File exceeds {settings.MAX_UPLOAD_MB} MB", "FILE_TOO_LARGE", 413)
    headers, rows = read_table(file.filename or "", content, max_rows=settings.BATCH_ACTION_LIMIT)
    if not {"simulation_ref", "lms_reference"} <= set(headers):
        raise AppError("The file needs the columns Simulation_Ref and LMS_Reference (download the template)",
                       "MISSING_COLUMNS", 422)
    wanted = [(str(r.get("simulation_ref") or "").strip(), str(r.get("lms_reference") or "").strip()) for r in rows]
    wanted = [(s, ref) for s, ref in wanted if s and ref]
    if not wanted:
        raise AppError("No row has both a Simulation_Ref and an LMS_Reference", "EMPTY_FILE", 422)
    q = select(Simulation).join(LoanAccount, LoanAccount.id == Simulation.loan_account_id).where(
        Simulation.simulation_ref.in_([s for s, _ in wanted]), Simulation.is_deleted.is_(False))
    scope = branch_scope(user)
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
    found = {s.simulation_ref: s for s in db.scalars(q).unique().all()}
    note = (remarks or "").strip() or None
    steps: list[tuple[object, Optional[WorkflowAction]]] = []
    seen: dict[str, str] = {}
    for sref, ref in wanted:
        if sref in seen:
            if seen[sref] != ref:
                steps.append(((sref, f"Listed again with LMS reference {ref}: only the first row ({seen[sref]}) is used"), None))
            continue
        seen[sref] = ref
        if len(ref) > 100:
            steps.append(((sref, "LMS reference is longer than 100 characters"), None))
        elif sref not in found:
            steps.append(((sref, "No such proposal"), None))
        else:
            steps.append((found[sref], WorkflowAction(action="IMPLEMENT", remarks=note, implementation_reference=ref)))
    return _bulk_steps(db, user, request, "IMPLEMENT", steps)


# ---------------------------------------------------------------- documents

def _person(u: Optional[User]) -> Optional[dict]:
    return {"name": u.full_name, "designation": u.designation or "", "code": u.employee_code or ""} if u else None


@router.get("/{sim_id}/proposal.pdf")
def proposal_pdf(sim_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("proposal:generate"))):
    """Borrower proposal PDF. Issued by head office only: branch users (with a home branch) cannot download it."""
    if user.branch_id is not None:
        raise AppError("The proposal PDF can be downloaded by head office users only", "HEAD_OFFICE_ONLY", 403)
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    detail = svc.simulation_detail(db, sim)
    wf = sim.workflow
    approver = db.get(User, wf.approver_id) if wf.approver_id and wf.current_status in ("APPROVED", "COMMUNICATED", "IMPLEMENTED") else None
    pdf = documents.proposal_pdf(detail, _person(sim.creator), _person(approver))
    sha = hashlib.sha256(pdf).hexdigest()
    final = approver is not None
    version = (db.scalar(select(func.count(BorrowerProposal.id)).where(BorrowerProposal.simulation_id == sim.id)) or 0) + 1
    path = None
    if final:
        os.makedirs(settings.OUTPUT_DIR, exist_ok=True)
        path = os.path.join(settings.OUTPUT_DIR, f"{sim.simulation_ref}_v{version}.pdf")
        with open(path, "wb") as fh:
            fh.write(pdf)
    db.add(BorrowerProposal(simulation_id=sim.id, version_no=version, explanation_text=sim.explanation_text or "",
                            is_final=final, file_path=path, file_sha256=sha, generated_by=user.id))
    write_audit(db, "PROPOSAL_GENERATED", user, "simulation", sim.id,
                new={"final": final, "sha256": sha, "version": version}, request=request)
    name = f"{sim.simulation_ref}_{'FINAL' if final else 'DRAFT'}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# ------------------------------------------------- borrower-signed proposal

SIGNED_TYPES = {  # magic bytes -> (content type, extension); the file's own name is not trusted
    b"%PDF": ("application/pdf", "pdf"),
    b"\x89PNG": ("image/png", "png"),
    b"\xff\xd8\xff": ("image/jpeg", "jpg"),
}
SIGNED_UPLOAD_STATES = ("APPROVED", "COMMUNICATED", "IMPLEMENTED")  # may arrive after LMS implementation


@router.post("/{sim_id}/signed-acceptances", status_code=201)
async def upload_signed_acceptance(sim_id: int, request: Request, file: UploadFile = File(...),
                                   signed_on: Optional[date] = Form(None), remarks: Optional[str] = Form(None),
                                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Upload the proposal signed by the borrower (PDF, JPG or PNG scan). A re-upload is kept as a new
    version; earlier files are never overwritten."""
    if not {"workflow:submit", "workflow:implement"} & set(user.permission_codes):
        raise Forbidden("Missing permission workflow:submit")
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    wf = sim.workflow
    if wf.current_status not in SIGNED_UPLOAD_STATES:
        raise AppError("The signed copy can be uploaded only once the proposal is approved",
                       "INVALID_STATE", 409)
    content = await file.read()
    if not content:
        raise AppError("The file is empty", "EMPTY_FILE", 422)
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(f"File exceeds {settings.MAX_UPLOAD_MB} MB", "FILE_TOO_LARGE", 413)
    kind = next((v for magic, v in SIGNED_TYPES.items() if content.startswith(magic)), None)
    if not kind:
        raise AppError("Upload the signed copy as a PDF, JPG or PNG file", "INVALID_FILE_TYPE", 422)
    if signed_on:
        if signed_on > date.today():
            raise AppError("Signed date cannot be in the future", "INVALID_DATE", 422)
        if wf.decided_at and signed_on < wf.decided_at.date():
            raise AppError("Signed date cannot be before the approval date", "INVALID_DATE", 422)
    sha = hashlib.sha256(content).hexdigest()
    folder = os.path.join(settings.UPLOAD_DIR, "signed")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{sim.simulation_ref}_signed_{len(sim.signed_acceptances) + 1}_{sha[:8]}.{kind[1]}")
    with open(path, "wb") as fh:
        fh.write(content)
    doc = SignedAcceptance(simulation_id=sim.id, original_filename=(file.filename or f"signed.{kind[1]}")[:255],
                           content_type=kind[0], file_size=len(content), file_path=path, file_sha256=sha,
                           signed_on=signed_on, remarks=(remarks or "").strip() or None, uploaded_by=user.id)
    sim.signed_acceptances.append(doc)
    db.flush()
    write_audit(db, "SIGNED_ACCEPTANCE_UPLOADED", user, "simulation", sim.id,
                new={"file": doc.original_filename, "sha256": sha, "size": len(content),
                     "signed_on": signed_on, "version": len(sim.signed_acceptances)}, request=request)
    d = svc.simulation_detail(db, sim)
    d["allowed_actions"] = allowed_actions(sim, user)
    return d


@router.get("/{sim_id}/signed-acceptances/{doc_id}")
def download_signed_acceptance(sim_id: int, doc_id: int, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(require_permission("simulation:read"))):
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    doc = next((a for a in sim.signed_acceptances if a.id == doc_id), None)
    if not doc or not os.path.isfile(doc.file_path):
        raise NotFound("Signed document")
    with open(doc.file_path, "rb") as fh:
        content = fh.read()
    if hashlib.sha256(content).hexdigest() != doc.file_sha256:
        raise AppError("The stored file does not match its recorded checksum; contact the administrator",
                       "INTEGRITY_ERROR", 409)
    write_audit(db, "SIGNED_ACCEPTANCE_VIEWED", user, "simulation", sim.id, new={"document_id": doc.id}, request=request)
    safe = "".join(c for c in doc.original_filename if c.isalnum() or c in "._- ") or "signed"
    return Response(content, media_type=doc.content_type, headers={"Content-Disposition": f'inline; filename="{safe}"'})


@router.get("/{sim_id}/schedules.{fmt}")
def schedules_export(sim_id: int, fmt: str, proposed_only: bool = False, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("simulation:read"))):
    """Existing and proposed schedules; ``proposed_only`` leaves out the existing (current loan) schedule."""
    sim = svc.get_simulation(db, sim_id, branch_scope(user))
    d = svc.simulation_detail(db, sim)
    label = "Rescheduled" if sim.scheme_type == "RESCHEDULING" else "Restructured"
    sections = ([] if proposed_only else [("Existing loan", d["existing_schedule"])]) + \
        [(f"{label} loan", d["proposed_schedule"])]
    stem = f"{sim.simulation_ref}_{'proposed_schedule' if proposed_only else 'schedules'}"
    if fmt == "xlsx":
        summary = [["Metric", "Existing", "Proposed", "Change", "Impact"]] + [
            [m["label"], m["existing"], m["proposed"], m["change"], m["direction"]] for m in d["comparison"]["metrics"]]
        data = documents.schedules_xlsx(sections, summary, sim.loan.loan_account_number)
        return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{stem}.xlsx"'})
    if fmt == "pdf":
        title = "Proposed repayment schedule" if proposed_only else "Repayment schedules"
        data = documents.schedules_pdf(f"{title} - {sim.simulation_ref} - {sim.loan.loan_account_number}", sections)
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{stem}.pdf"'})
    raise AppError("Format must be xlsx or pdf", "INVALID_FORMAT", 422)

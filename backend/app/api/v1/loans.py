from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, aliased, selectinload

from app.api.deps import branch_scope, require_permission
from app.core.database import get_db
from app.core.exceptions import AppError, NotFound
from app.engine.core import schedule_from_actual
from app.models import Borrower, BulkUploadHistory, LoanAccount, LoanOverdueComponent, User
from app.schemas import LoanIn, LoanOut, Page, ScheduleIn
from app.services import documents, uploads
from app.services.audit import write_audit
from app.services.loans import (delete_loan, get_loan, replace_schedule, restructure_filter, upsert_loan,
                                with_customer_loans, with_restructure)

router = APIRouter(tags=["loans"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


EXPORT_LIMIT = 50000

# Loan_Dpd buckets for the Loan Accounts filter: (lowest dpd, highest dpd or None for no upper limit).
DPD_BUCKETS = {"0": (0, 0), "1-30": (1, 30), "31-60": (31, 60), "61-90": (61, 90), "90+": (91, None)}


def _dpd_filter(q, dpd: Optional[str]):
    if not dpd:
        return q
    if dpd not in DPD_BUCKETS:
        raise AppError(f"DPD bucket must be one of {', '.join(DPD_BUCKETS)}", "INVALID_FILTER", 422)
    lo, hi = DPD_BUCKETS[dpd]
    q = q.where(LoanAccount.current_dpd >= lo)
    return q.where(LoanAccount.current_dpd <= hi) if hi is not None else q


def branch_filter(branch_id: Optional[int] = None,
                  branch_ids: Optional[str] = Query(None, max_length=2000, description="Comma-separated branch ids")
                  ) -> list[int]:
    """Hub_Branch filter of the Loan Accounts list: one branch_id, or several as branch_ids=1,2,3."""
    ids = [branch_id] if branch_id else []
    for part in (branch_ids or "").split(","):
        if part.strip():
            if not part.strip().isdigit():
                raise AppError("branch_ids must be comma-separated numbers", "INVALID_FILTER", 422)
            ids.append(int(part))
    return sorted(set(ids))


def _loan_query(user: User, search: Optional[str], branch_ids: Optional[list[int]], product_id: Optional[int],
                flagged: bool, restructure: Optional[str] = None, dpd: Optional[str] = None):
    """Loan Accounts list filters, shared by the list, its tab counts, its Excel export and bulk delete."""
    q = select(LoanAccount).join(Borrower, Borrower.id == LoanAccount.borrower_id).where(LoanAccount.is_deleted.is_(False))
    scope = branch_scope(user)
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
        if branch_ids:  # a user with several branches can narrow to some of them
            q = q.where(LoanAccount.branch_id.in_(branch_ids))
    elif branch_ids:
        q = q.where(LoanAccount.branch_id.in_(branch_ids))
    if product_id:
        q = q.where(LoanAccount.product_id == product_id)
    if flagged:  # loans with data issues (see schemas.loan_flags): zero balance or no future EMIs
        q = q.where(or_(LoanAccount.emis_pending <= 0, LoanAccount.principal_outstanding <= 0))
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(LoanAccount.loan_account_number.ilike(like), Borrower.name.ilike(like),
                        Borrower.customer_id.ilike(like), LoanAccount.vehicle_registration_number.ilike(like)))
    q = restructure_filter(q, restructure)
    q = _dpd_filter(q, dpd)
    return q.order_by(LoanAccount.updated_at.desc(), LoanAccount.id.desc())


SORTS = ("customer_loans", "total_pos", "dpd", "emi")


def _sorted(q, user: User, sort: Optional[str]):
    """Order the Loan Accounts list by a column: "dpd" ascending, "-dpd" descending. Ties keep the default order."""
    if not sort:
        return q
    desc = sort.startswith("-")
    key = sort.lstrip("-")
    if key not in SORTS:
        raise AppError(f"Sort must be one of {', '.join(SORTS)} (prefix - for descending)", "INVALID_SORT", 422)
    if key == "dpd":
        col = LoanAccount.current_dpd
    elif key == "emi":
        col = LoanAccount.emi_amount
    elif key == "total_pos":  # Loan_Balance + O_S_Principal, as shown in the list
        od = (select(func.coalesce(func.sum(LoanOverdueComponent.amount), 0))
              .where(LoanOverdueComponent.loan_account_id == LoanAccount.id,
                     LoanOverdueComponent.component_code == "OVERDUE_PRINCIPAL").scalar_subquery())
        col = LoanAccount.principal_outstanding + od
    else:  # same count as the Customer_Loans column: active loans of the customer (in the user's branch, if scoped)
        other = aliased(LoanAccount)
        conds = [other.borrower_id == LoanAccount.borrower_id, other.is_deleted.is_(False)]
        if branch_scope(user) is not None:
            conds.append(other.branch_id.in_(branch_scope(user)))
        col = select(func.count(other.id)).where(*conds).correlate(LoanAccount).scalar_subquery()
    return q.order_by(None).order_by(col.desc() if desc else col.asc(), LoanAccount.updated_at.desc(), LoanAccount.id.desc())


def _count(db: Session, q) -> int:
    return db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))


@router.get("/loans", response_model=Page[LoanOut])
def list_loans(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
               search: Optional[str] = Query(None, max_length=60), branches: list[int] = Depends(branch_filter),
               product_id: Optional[int] = None, flagged: bool = False, restructure: Optional[str] = None,
               dpd: Optional[str] = None, sort: Optional[str] = Query(None, max_length=30),
               db: Session = Depends(get_db), user: User = Depends(require_permission("loan:read"))):
    q = _sorted(_loan_query(user, search, branches, product_id, flagged, restructure, dpd), user, sort)
    total = _count(db, q)
    items = db.scalars(q.limit(page_size).offset((page - 1) * page_size)).unique().all()
    return Page(items=with_customer_loans(db, list(items), branch_scope(user)), total=total, page=page, page_size=page_size)


@router.get("/loans/counts")
def loan_counts(search: Optional[str] = Query(None, max_length=60), branches: list[int] = Depends(branch_filter),
                product_id: Optional[int] = None, flagged: bool = False, dpd: Optional[str] = None,
                db: Session = Depends(get_db), user: User = Depends(require_permission("loan:read"))):
    """Number of loans on each Loan Accounts tab (restructure status, and Flagged), with the other filters applied."""
    tabs = {"ALL": None, "PENDING": "PENDING", "IN_PROGRESS": "IN_PROGRESS", "RESCHEDULED": "RESCHEDULED", "RESTRUCTURED": "RESTRUCTURED"}
    out = {k: _count(db, _loan_query(user, search, branches, product_id, flagged, v, dpd)) for k, v in tabs.items()}
    out["FLAGGED"] = _count(db, _loan_query(user, search, branches, product_id, True, None, dpd))
    return out


# Same names and order as the Loan Accounts table (and the bulk upload template), plus Total POS and Flags.
EXPORT_HEADERS = [
    "Loan_No", "Customer_Id", "Customer_Loans", "Spoke_Branch", "Hub_Branch", "State", "Vehicle_No", "Customer_Name", "Contact_Number",
    "Old_New", "Manufacturer", "Loan_Status", "Closure_Date", "Original_Loan_Amount", "First_Disbursement_Date",
    "Emi_Start_Date", "Emi_End_Date", "Due_Day", "Emi_Receivable_Due_During_Period_No_Of_Emi",
    "Emi_Received_During_The_Period_No_Of_Emi", "Emi_Balance_Outstanding_No_Of_Emi", "Last_Payment_Received_Date",
    "Current_Interest_Rate", "Original_Loan_Tenure", "Loan_Product", "Npa_Flag", "Npa Sub Classification", "NACH", "NACH end date",
    "Original_Emi_Amount", "Loan_Balance", "O_S_Principal", "O_S_Interest", "Loan_Dpd", "Total POS",
    "Penal_Interest", "Bounce_Charges", "Other_Charges", "Data_As_Of_Date", "Schedule", "Flags",
    "Restructure_Status", "Restructured_On", "Restructure_Ref", "Proposal_In_Progress",
]
EXPORT_MONEY = [EXPORT_HEADERS.index(h) for h in (
    "Original_Loan_Amount", "Original_Emi_Amount", "Loan_Balance", "O_S_Principal", "O_S_Interest", "Total POS",
    "Penal_Interest", "Bounce_Charges", "Other_Charges")]
EXPORT_DATES = [EXPORT_HEADERS.index(h) for h in (
    "Closure_Date", "First_Disbursement_Date", "Emi_Start_Date", "Emi_End_Date", "Last_Payment_Received_Date",
    "NACH end date", "Data_As_Of_Date", "Restructured_On")]


def _export_row(x: LoanOut) -> list:
    od = {o.component_code: o.amount for o in x.overdue_components}
    return [
        x.loan_account_number, x.customer_id, x.customer_loan_count, x.spoke_branch, x.branch.name, x.branch.state,
        x.vehicle_registration_number, x.customer_name, x.mobile_number, x.vehicle_condition, x.manufacturer,
        x.loan_status, x.closure_date, x.original_loan_amount, x.disbursement_date, x.first_emi_date,
        x.maturity_date, x.due_day, x.emis_due, x.emis_paid, x.emis_balance, x.last_payment_date,
        x.interest_rate, x.original_tenure, x.product.name, x.npa_flag, x.npa_sub_class,
        {"Y": "Yes", "N": "No"}.get(x.nach_flag), x.nach_end_date, x.emi_amount,
        x.principal_outstanding, od.get("OVERDUE_PRINCIPAL"), od.get("OVERDUE_INTEREST"), x.current_dpd,
        x.principal_outstanding + od.get("OVERDUE_PRINCIPAL", 0),  # Total POS = Loan_Balance + O_S_Principal
        od.get("PENAL_INTEREST"), od.get("BOUNCE_CHARGES"), od.get("OTHER_CHARGES"), x.data_as_of_date,
        "Actual" if x.has_actual_schedule else "Projected", "; ".join(x.flags) or None,
        x.restructure_status.title(), x.restructured_on, x.restructure_ref, x.in_progress_ref,
    ]


@router.get("/loans/export")
def export_loans(request: Request, search: Optional[str] = Query(None, max_length=60),
                 branches: list[int] = Depends(branch_filter), product_id: Optional[int] = None, flagged: bool = False,
                 restructure: Optional[str] = None, dpd: Optional[str] = None,
                 sort: Optional[str] = Query(None, max_length=30),
                 db: Session = Depends(get_db), user: User = Depends(require_permission("loan:read"))):
    """Excel export of the Loan Accounts list with the same filters and sort order, all pages."""
    q = _sorted(_loan_query(user, search, branches, product_id, flagged, restructure, dpd), user, sort)
    total = _count(db, q)
    if total > EXPORT_LIMIT:
        raise AppError(f"Export limited to {EXPORT_LIMIT} loans; narrow the filters", "EXPORT_TOO_LARGE", 422)
    loans = db.scalars(q.options(selectinload(LoanAccount.schedule_rows))).unique().all()
    rows = [_export_row(x) for x in with_customer_loans(db, list(loans), branch_scope(user))]
    write_audit(db, "LOANS_EXPORTED", user, "loan_account", None, request=request, new={
        "rows": len(rows), "filters": {"search": search, "branch_ids": branches, "product_id": product_id,
                                       "flagged": flagged, "restructure": restructure, "dpd": dpd}})
    db.commit()
    content = documents.table_xlsx("Loan Accounts", EXPORT_HEADERS, rows, EXPORT_MONEY, EXPORT_DATES)
    name = f"loan_accounts_{date.today():%d-%m-%Y}.xlsx"
    return Response(content, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/loans/{loan_id}", response_model=LoanOut)
def get_one(loan_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("loan:read"))):
    return with_restructure(db, [get_loan(db, loan_id, branch_scope(user))])[0]


@router.post("/loans", response_model=LoanOut, status_code=201)
def create_loan(data: LoanIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("loan:write"))):
    if branch_scope(user) is not None:
        _assert_own_branch(db, user, data.branch_code)
    loan, old, new = upsert_loan(db, data, user, "MANUAL")
    write_audit(db, "LOAN_CREATED", user, "loan_account", loan.id, None, new, request)
    db.refresh(loan)
    return LoanOut.model_validate(loan)


@router.put("/loans/{loan_id}", response_model=LoanOut)
def update_loan(loan_id: int, data: LoanIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("loan:write"))):
    loan = get_loan(db, loan_id, branch_scope(user))
    if branch_scope(user) is not None:
        _assert_own_branch(db, user, data.branch_code)
    loan, old, new = upsert_loan(db, data, user, loan.source, loan.upload_id, existing=loan)
    write_audit(db, "LOAN_UPDATED", user, "loan_account", loan.id, old, new, request)
    db.refresh(loan)
    return with_restructure(db, [loan])[0]


@router.delete("/loans/{loan_id}")
def remove_loan(loan_id: int, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_permission("loan:delete"))):
    """Soft delete: the loan leaves every list, but its audit trail and finished proposals are kept.
    Uploading or creating the same Loan_No again creates a fresh loan record."""
    loan = get_loan(db, loan_id, branch_scope(user))
    old = delete_loan(db, loan)
    write_audit(db, "LOAN_DELETED", user, "loan_account", loan.id, old, None, request)
    return {"message": f"Loan {loan.loan_account_number} deleted",
            "draft_simulations_deleted": old["draft_simulations_deleted"]}


BULK_DELETE_LIMIT = 500           # loans picked one by one
BULK_DELETE_FILTER_LIMIT = 5000   # "all loans matching the filters"


class LoanFilterIn(BaseModel):
    """Same filters as the Loan Accounts list and its export."""
    search: Optional[str] = Field(default=None, max_length=60)
    branch_id: Optional[int] = None
    branch_ids: Optional[list[int]] = Field(default=None, max_length=1000)
    product_id: Optional[int] = None
    flagged: bool = False
    restructure: Optional[str] = None
    dpd: Optional[str] = None


class BulkDeleteIn(BaseModel):
    """Either explicit ids, or every loan matching `filters`. With filters, `expected_total` must equal the
    number of matching loans the user was shown, so nothing is deleted if the list changed meanwhile."""
    ids: Optional[list[int]] = Field(default=None, min_length=1, max_length=BULK_DELETE_LIMIT)
    filters: Optional[LoanFilterIn] = None
    expected_total: Optional[int] = Field(default=None, ge=1)

    @model_validator(mode="after")
    def one_mode(self):
        if (self.ids is None) == (self.filters is None):
            raise ValueError("Give either ids or filters")
        if self.filters is not None and self.expected_total is None:
            raise ValueError("expected_total is required with filters")
        return self


@router.post("/loans/bulk-delete")
def bulk_delete_loans(data: BulkDeleteIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_permission("loan:delete"))):
    """Soft-delete several loans. Each loan is checked on its own: those that cannot be deleted (not found /
    other branch, or a proposal in progress) are skipped with a reason, the rest are deleted."""
    deleted: list[str] = []
    skipped: list[dict] = []
    drafts = 0
    scope = branch_scope(user)
    if data.filters is not None:
        f = data.filters
        branches = sorted({*(f.branch_ids or []), *([f.branch_id] if f.branch_id else [])})
        q = _loan_query(user, f.search, branches, f.product_id, f.flagged, f.restructure, f.dpd)
        ids = list(db.scalars(q.with_only_columns(LoanAccount.id)).all())
        if len(ids) != data.expected_total:
            raise AppError(f"The list has changed: {len(ids)} loans now match the filters, not {data.expected_total}. "
                           "Review the list and try again.", "LIST_CHANGED", 409, {"total": len(ids)})
        if len(ids) > BULK_DELETE_FILTER_LIMIT:
            raise AppError(f"At most {BULK_DELETE_FILTER_LIMIT} loans can be deleted at once; narrow the filters",
                           "TOO_MANY_LOANS", 422)
    else:
        ids = list(dict.fromkeys(data.ids))  # de-duplicated, order kept
    for loan_id in ids:
        try:
            with db.begin_nested():
                loan = get_loan(db, loan_id, scope)
                old = delete_loan(db, loan)
                write_audit(db, "LOAN_DELETED", user, "loan_account", loan.id, {**old, "bulk": True}, None, request)
        except AppError as exc:
            skipped.append({"id": loan_id, "loan_account_number": _lan(db, loan_id, scope), "reason": exc.message})
            continue
        deleted.append(loan.loan_account_number)
        drafts += len(old["draft_simulations_deleted"])
    return {"deleted": deleted, "skipped": skipped, "draft_simulations_deleted": drafts}


def _lan(db: Session, loan_id: int, scope: Optional[list[int]]) -> Optional[str]:
    """Loan number for a skipped row, without revealing loans outside the user's branch."""
    loan = db.get(LoanAccount, loan_id)
    return loan.loan_account_number if loan and not loan.is_deleted and (scope is None or loan.branch_id in scope) else None


def _assert_own_branch(db: Session, user: User, branch_code: str) -> None:
    if branch_code not in {b.code for b in user.all_branches}:
        raise AppError("You can only maintain loans of your own branches", "BRANCH_SCOPE", 403)


# ---------------------------------------------------------------- actual existing schedule

@router.get("/loans/{loan_id}/schedule")
def get_schedule(loan_id: int, db: Session = Depends(get_db), user: User = Depends(require_permission("loan:read"))):
    loan = get_loan(db, loan_id, branch_scope(user))
    rows = [{"instalment_no": r.instalment_no, "due_date": r.due_date.isoformat(),
             "opening_principal": str(r.opening_principal) if r.opening_principal is not None else None,
             "emi": str(r.emi), "principal_component": str(r.principal_component),
             "interest_component": str(r.interest_component),
             "closing_principal": str(r.closing_principal) if r.closing_principal is not None else None,
             "status": r.status} for r in loan.schedule_rows]
    pending = [r for r in rows if r["status"] == "FUTURE"]
    validation = schedule_from_actual(pending).notes if pending else []
    return {"rows": rows, "validation_notes": validation}


@router.put("/loans/{loan_id}/schedule")
def put_schedule(loan_id: int, data: ScheduleIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("loan:write"))):
    loan = get_loan(db, loan_id, branch_scope(user))
    n = replace_schedule(db, loan, data)
    notes = schedule_from_actual([r.model_dump() for r in data.rows if r.status == "FUTURE"]).notes \
        if any(r.status == "FUTURE" for r in data.rows) else []
    write_audit(db, "LOAN_SCHEDULE_REPLACED", user, "loan_account", loan.id, new={"rows": n}, request=request)
    return {"rows": n, "validation_notes": notes}


@router.post("/loans/{loan_id}/schedule/upload")
async def upload_schedule(loan_id: int, request: Request, file: UploadFile = File(...),
                          db: Session = Depends(get_db), user: User = Depends(require_permission("loan:upload"))):
    loan = get_loan(db, loan_id, branch_scope(user))
    content = await file.read()
    rows, warnings, notes = uploads.parse_loan_schedule(db, loan, file.filename or "schedule.csv", content)
    data = ScheduleIn(rows=rows)
    old_rows = len(loan.schedule_rows)
    n = replace_schedule(db, loan, data)
    pending = [r.model_dump() for r in rows if r.status == "FUTURE"]
    validation = schedule_from_actual(pending).notes if pending else []
    write_audit(db, "LOAN_SCHEDULE_UPLOADED", user, "loan_account", loan.id,
                old={"rows": old_rows} if old_rows else None,
                new={"rows": n, "file": file.filename, "billed": sum(r.status == "BILLED" for r in rows),
                     "future": sum(r.status == "FUTURE" for r in rows)}, request=request)
    return {"rows": n, "validation_notes": validation, "warnings": warnings, "notes": notes}


# ---------------------------------------------------------------- bulk upload

@router.get("/uploads/templates/{kind}")
def template(kind: str, _: User = Depends(require_permission("loan:read"))):
    if kind == "loans":
        data, name = uploads.loan_template(), "lrms_loan_upload_template.xlsx"
    elif kind == "schedule":
        data, name = uploads.schedule_template(), "lrms_schedule_upload_template.xlsx"
    elif kind == "schedules":
        data, name = uploads.schedules_template(), "lrms_repayment_schedule_template.xlsx"
    else:
        raise NotFound("Template")
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/uploads/loans")
async def upload_loans(file: UploadFile = File(...), update_existing: bool = Form(False),
                       db: Session = Depends(get_db), user: User = Depends(require_permission("loan:upload"))):
    content = await file.read()
    rec = uploads.create_upload(db, user, file.filename or "upload", content, update_existing)
    return _upload_out(rec, include_rows=True)


@router.post("/uploads/schedules")
async def upload_schedules(file: UploadFile = File(...), db: Session = Depends(get_db),
                           user: User = Depends(require_permission("loan:upload"))):
    """Bulk repayment schedules (LMS extract): validated per loan; import with /uploads/{id}/process."""
    content = await file.read()
    rec = uploads.create_schedule_upload(db, user, file.filename or "upload", content, branch_scope(user))
    return _upload_out(rec, include_rows=True)


@router.post("/uploads/{upload_id}/process")
def process(upload_id: int, background: BackgroundTasks, db: Session = Depends(get_db),
            user: User = Depends(require_permission("loan:upload"))):
    rec = db.get(BulkUploadHistory, upload_id)
    if not rec:
        raise NotFound("Upload")
    if rec.status != "VALIDATED":
        raise AppError(f"Upload is already {rec.status}", "INVALID_STATE", 409)
    if rec.valid_rows == 0:
        raise AppError("No valid rows to process", "NO_VALID_ROWS", 422)
    rec.status = "PROCESSING"
    write_audit(db, "BULK_UPLOAD_PROCESS", user, "bulk_upload", rec.id, new={"valid_rows": rec.valid_rows})
    db.commit()
    background.add_task(uploads.process_upload, rec.id, user.id)
    return {"id": rec.id, "status": rec.status}


@router.get("/uploads")
def upload_history(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                   upload_type: Optional[str] = Query(None, pattern="^(LOANS|SCHEDULE)$"),
                   db: Session = Depends(get_db), _: User = Depends(require_permission("loan:upload"))):
    where = [BulkUploadHistory.upload_type == upload_type] if upload_type else []
    q = select(BulkUploadHistory).where(*where).order_by(BulkUploadHistory.id.desc())
    total = db.scalar(select(func.count(BulkUploadHistory.id)).where(*where))
    rows = db.scalars(q.limit(page_size).offset((page - 1) * page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [_upload_out(r) for r in rows]}


@router.delete("/uploads")
def clear_upload_history(request: Request, upload_type: Optional[str] = Query(None, pattern="^(LOANS|SCHEDULE)$"),
                         db: Session = Depends(get_db), user: User = Depends(require_permission("loan:upload"))):
    """Delete upload history records (of one upload type, or all). Uploads still being imported are kept.
    Imported loans and schedules stay; loans only lose the link to the upload record (source remains UPLOAD)."""
    where = [BulkUploadHistory.upload_type == upload_type] if upload_type else []
    ids = list(db.scalars(select(BulkUploadHistory.id).where(BulkUploadHistory.status != "PROCESSING", *where)))
    if ids:
        db.execute(update(LoanAccount).where(LoanAccount.upload_id.in_(ids)).values(upload_id=None)
                   .execution_options(synchronize_session=False))
        db.execute(delete(BulkUploadHistory).where(BulkUploadHistory.id.in_(ids))
                   .execution_options(synchronize_session=False))
    kept = db.scalar(select(func.count(BulkUploadHistory.id)).where(*where))
    write_audit(db, "BULK_UPLOAD_HISTORY_CLEARED", user, "bulk_upload", None,
                new={"deleted": len(ids), "kept_processing": kept, "upload_type": upload_type}, request=request)
    db.commit()
    return {"deleted": len(ids), "kept_processing": kept}


@router.delete("/uploads/{upload_id}")
def delete_upload(upload_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("loan:upload"))):
    """Delete one upload history record. Imported loans and schedules stay (loans lose only the upload link)."""
    rec = db.get(BulkUploadHistory, upload_id)
    if not rec:
        raise NotFound("Upload")
    if rec.status == "PROCESSING":
        raise AppError("Upload is still importing; delete it once the import finishes", "INVALID_STATE", 409)
    db.execute(update(LoanAccount).where(LoanAccount.upload_id == rec.id).values(upload_id=None)
               .execution_options(synchronize_session=False))
    write_audit(db, "BULK_UPLOAD_DELETED", user, "bulk_upload", rec.id,
                old={"file": rec.file_name, "upload_type": rec.upload_type, "status": rec.status}, request=request)
    db.delete(rec)
    db.commit()
    return {"deleted": 1}


@router.get("/uploads/{upload_id}")
def upload_detail(upload_id: int, db: Session = Depends(get_db), _: User = Depends(require_permission("loan:upload"))):
    rec = db.get(BulkUploadHistory, upload_id)
    if not rec:
        raise NotFound("Upload")
    return _upload_out(rec, include_rows=True)


def _upload_out(r: BulkUploadHistory, include_rows: bool = False) -> dict:
    d = {"id": r.id, "upload_type": r.upload_type, "file_name": r.file_name, "status": r.status, "total_rows": r.total_rows,
         "valid_rows": r.valid_rows, "error_rows": r.error_rows, "imported_rows": r.imported_rows,
         "uploaded_by": r.uploader.full_name,
         "created_at": r.created_at.isoformat() if r.created_at else None, "error_message": r.error_message}
    if include_rows:
        d["rows"] = [{k: v for k, v in x.items() if k != "payload"} for x in (r.row_results or [])]
    return d

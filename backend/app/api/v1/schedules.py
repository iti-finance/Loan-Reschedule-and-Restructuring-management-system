"""Repayment schedules page: approved proposals' schedules for one loan, or for an uploaded list of loans."""
from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import branch_scope, csv_list, require_permission
from app.core.database import get_db
from app.models import User
from app.services import schedule_downloads as svc
from app.services.audit import write_audit

router = APIRouter(prefix="/repayment-schedules", tags=["repayment-schedules"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PERM = "simulation:read"


class DownloadIn(BaseModel):
    loan_account_numbers: list[str] = Field(min_length=1, max_length=svc.MAX_LOANS)
    include_existing: bool = False
    format: Literal["xlsx", "zip"] = "xlsx"
    layout: Literal["single", "per_loan"] = "single"


@router.get("/template.xlsx")
def template(_: User = Depends(require_permission(PERM))):
    return Response(svc.template(), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="repayment_schedules_loans.xlsx"'})


@router.get("/loans")
def search(q: str = Query("", max_length=60), db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    """Loans with an approved proposal matching the loan number or borrower name, for the single-loan search."""
    return svc.search_loans(db, q, branch_scope(user))


@router.get("/approved")
def approved(q: str = Query("", max_length=60), scheme_type: Optional[str] = Query(None, max_length=100),
             status: Optional[str] = Query(None, max_length=100), branch_id: Optional[str] = Query(None, max_length=4000),
             date_from: Optional[date] = None, date_to: Optional[date] = None,
             page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), numbers_only: bool = False,
             db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    """Rescheduled / restructured loans (latest approved proposal per loan) to pick from; list filters are
    comma-separated. ``numbers_only`` returns every matching loan number (up to the bulk limit) for "select all"."""
    return svc.approved_loans(db, branch_scope(user), q=q, scheme_type=csv_list(scheme_type, "scheme_type"),
                              status=csv_list(status, "status"), branch_id=csv_list(branch_id, "branch_id", True),
                              date_from=date_from, date_to=date_to, page=page, page_size=page_size,
                              numbers_only=numbers_only)


@router.post("/check")
async def check(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    """Read the uploaded loan list and say, loan by loan, whose schedule can be downloaded."""
    numbers, rows, repeated = svc.read_loan_numbers(file.filename or "", await file.read())
    out = svc.resolve(db, numbers, branch_scope(user))
    return {"rows": rows, "repeated": repeated, "loans": len(numbers), **out,
            "limits": {"loans": svc.MAX_LOANS, "per_loan_sheets": svc.MAX_SHEET_LOANS, "pdfs": svc.MAX_PDF_LOANS}}


class PastedIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)


@router.post("/check-pasted")
def check_pasted(data: PastedIn, db: Session = Depends(get_db), user: User = Depends(require_permission(PERM))):
    """Same as /check, for loan numbers pasted as text instead of a file."""
    numbers, rows, repeated = svc.parse_pasted(data.text)
    out = svc.resolve(db, numbers, branch_scope(user))
    return {"rows": rows, "repeated": repeated, "loans": len(numbers), **out,
            "limits": {"loans": svc.MAX_LOANS, "per_loan_sheets": svc.MAX_SHEET_LOANS, "pdfs": svc.MAX_PDF_LOANS}}


@router.post("/download")
def download(data: DownloadIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission(PERM))):
    numbers = list(dict.fromkeys(n.strip().upper() for n in data.loan_account_numbers if n.strip()))
    resolved = svc.resolve(db, numbers, branch_scope(user))
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    if data.format == "zip":
        content, media, name = svc.build_zip(db, resolved, data.include_existing), "application/zip", \
            f"repayment_schedules_{stamp}.zip"
    else:
        content, media, name = svc.build_xlsx(db, resolved, data.include_existing, data.layout), XLSX, \
            f"repayment_schedules_{stamp}.xlsx"
    write_audit(db, "SCHEDULES_DOWNLOADED", user, "simulation", None, new={
        "format": data.format, "layout": data.layout if data.format == "xlsx" else None,
        "include_existing": data.include_existing, "requested": len(numbers), "included": len(resolved["found"]),
        "proposals": [p["simulation_ref"] for p in resolved["found"]][:200]}, request=request)
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})

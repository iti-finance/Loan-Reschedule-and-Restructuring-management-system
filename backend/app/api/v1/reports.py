from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import branch_scope, csv_list, require_permission
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models import User
from app.services import documents
from app.services.audit import write_audit
from app.services.reports import (REPORT_TITLES, SCHEDULE_REPORTS, ReportFilters, bulk_runs, dashboard, my_work,
                                  run_report)

router = APIRouter(tags=["reports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_LIMIT = 50000
SCHEDULE_EXPORT_LIMIT = 150000   # instalment rows: about 2,500 loans at typical tenures


def Multi():  # a fresh Query per parameter: FastAPI must not share one between parameters
    return Query(None, max_length=4000, description="One value, or several comma-separated")


def filters(date_from: Optional[date] = None, date_to: Optional[date] = None, branch_id: Optional[str] = Multi(),
            state: Optional[str] = Multi(), product_id: Optional[str] = Multi(), scheme_type: Optional[str] = Multi(),
            dpd_bucket: Optional[str] = Multi(), loan_account_number: Optional[str] = None,
            status: Optional[str] = Multi(), maker_id: Optional[str] = Multi(),
            approver_id: Optional[str] = Multi(), batch_id: Optional[str] = Multi(),
            include_existing: Optional[bool] = None) -> ReportFilters:
    """List filters take several values, comma-separated (e.g. branch_id=1,4); a row matching any of them is kept."""
    return ReportFilters(date_from, date_to, csv_list(branch_id, "branch_id", True), csv_list(state, "state"),
                         csv_list(product_id, "product_id", True), csv_list(scheme_type, "scheme_type"),
                         csv_list(dpd_bucket, "dpd_bucket"), loan_account_number, csv_list(status, "status"),
                         csv_list(maker_id, "maker_id", True), csv_list(approver_id, "approver_id", True),
                         csv_list(batch_id, "batch_id", True), include_existing or None)


@router.get("/dashboard")
def get_dashboard(f: ReportFilters = Depends(filters), db: Session = Depends(get_db),
                  user: User = Depends(require_permission("dashboard:view"))):
    out = dashboard(db, f, branch_scope(user))
    out["my_work"] = my_work(db, user, branch_scope(user))
    return out


@router.get("/reports")
def catalogue(_: User = Depends(require_permission("report:view"))):
    return [{"code": k, "title": v} for k, v in REPORT_TITLES.items()]


@router.get("/reports/bulk-runs")
def report_bulk_runs(db: Session = Depends(get_db), user: User = Depends(require_permission("report:view"))):
    """Bulk simulation runs that have saved proposals, for the reports' "Bulk run" filter."""
    return bulk_runs(db, branch_scope(user))


@router.get("/reports/{code}")
def report(code: str, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
           f: ReportFilters = Depends(filters), db: Session = Depends(get_db),
           user: User = Depends(require_permission("report:view"))):
    return run_report(db, code, f, branch_scope(user), page, page_size)


@router.get("/reports/{code}/export")
def export(code: str, request: Request, fmt: str = Query("xlsx", pattern="^(xlsx|pdf)$"),
           f: ReportFilters = Depends(filters), db: Session = Depends(get_db),
           user: User = Depends(require_permission("report:export"))):
    desc = f.describe()
    limit = SCHEDULE_EXPORT_LIMIT if code in SCHEDULE_REPORTS else EXPORT_LIMIT
    if code in SCHEDULE_REPORTS and fmt != "xlsx":
        raise AppError("This report is available in Excel only", "INVALID_FORMAT", 422)
    data = run_report(db, code, f, branch_scope(user), 1, limit, paginate=True)
    if data["total"] > limit:
        raise AppError(f"Export limited to {limit:,} rows ({data['total']:,} match); narrow the filters, e.g. by bulk run "
                       "or branch", "EXPORT_TOO_LARGE", 422)
    headers = [c["label"] for c in data["columns"]]
    keys = [c["key"] for c in data["columns"]]
    money_idx = [i for i, c in enumerate(data["columns"]) if c["money"]]
    rows = [[r.get(k) for k in keys] for r in data["rows"]]
    write_audit(db, "REPORT_EXPORTED", user, "report", code, new={"format": fmt, "filters": desc, "rows": len(rows)},
                request=request)
    if fmt == "xlsx":
        date_idx = [i for i, k in enumerate(keys) if k == "due_date"]   # real Excel dates, so they sort and filter
        for r in rows:
            for i in date_idx:
                r[i] = date.fromisoformat(r[i]) if r[i] else None
        content = documents.table_xlsx(data["title"], headers, rows, money_idx, date_idx)
        return Response(content, media_type=XLSX,
                        headers={"Content-Disposition": f'attachment; filename="{code.lower()}.xlsx"'})
    pdf_rows = [[documents.inr(v) if i in money_idx and v not in (None, "") else v for i, v in enumerate(r)] for r in rows]
    content = documents.table_pdf(data["title"], headers, pdf_rows, desc)
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{code.lower()}.pdf"'})

"""Bulk loan upload: secure parsing, row-wise validation, duplicate detection, import.

The loan template follows the LMS extract layout (Loan_No, Customer_Name, ... Data_As_On_Date).
Fields the engine needs but the extract does not carry are derived here:
  * next / last EMI due date  <- Due_Day (or the day of Emi_Start_Date) and Data_As_On_Date
  * EMIs pending (future)     <- Original_Loan_Tenure - EMIs due till date
  * interest rate type / EMI frequency default to FIXED / MONTHLY
  * customer ID defaults to the loan number when the file has no Customer_Id
Hub_Branch must already exist (Settings > Branches); an unknown Loan_Product is created when the row is imported.
"""
import copy
import csv
import hashlib
import io
import logging
import re
from calendar import monthrange
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Callable, NamedTuple, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exceptions import AppError
from app.models import Branch, BulkUploadHistory, LoanAccount, LoanSchedule, Product, User
from app.schemas import LoanIn, ScheduleIn, ScheduleRowIn, loan_flags
from app.services.audit import write_audit
from app.services.loans import replace_schedule, upsert_loan
from app.services.masters import ensure_state

log = logging.getLogger("lrrms.upload")


class Col(NamedTuple):
    header: str                    # header written in the template (matched case/space-insensitively)
    key: str                       # internal field
    mandatory: bool
    example: Any
    aliases: tuple[str, ...] = ()  # other accepted (normalised) header spellings
    kind: str = "text"             # text | date | money | int | count (EMI count, decimals allowed)


LOAN_COLUMNS: list[Col] = [
    Col("Loan_No", "loan_account_number", True, "VFL2500101", ("loan_account_number", "loan_number", "loan_account_no")),
    Col("Customer_Id", "customer_id", False, "CUST60101", ("customer_code", "customer_no", "cust_id")),
    Col("Spoke_Branch", "spoke_branch", False, "Chakan", ("spoke_location", "spoke")),
    Col("Hub_Branch", "hub_branch", True, "Pune", ("hub", "branch", "branch_code", "branch_name")),
    Col("State", "state", False, "Maharashtra"),
    Col("Vehicle_No", "vehicle_registration_number", False, "MH14GH1101",
        ("vehicle_number", "vehicle_registration_number")),
    Col("Customer_Name", "customer_name", True, "Suresh Gaikwad"),
    Col("Contact_Number", "mobile_number", False, "9822100101", ("contact_no", "mobile_number", "mobile_no")),
    Col("Old_New", "vehicle_condition", False, "NEW", ("old_or_new",)),
    Col("Manufacturer", "manufacturer", False, "Tata Motors", ("manufacturer_name", "make")),
    Col("Loan_Status", "loan_status", False, "ACTIVE"),
    Col("Closure_Date", "closure_date", False, None, kind="date"),
    Col("Original_Loan_Amount", "original_loan_amount", True, 800000,
        ("original_loan_amt", "loan_amount", "sanction_amount"), "money"),
    Col("First_Disbursement_Date", "disbursement_date", True, "15-07-2024",
        ("first_disbursal_date", "first_disb_date", "disbursement_date"), "date"),
    Col("Emi_Start_Date", "first_emi_date", True, "05-08-2024", ("first_emi_date",), "date"),
    Col("Emi_End_Date", "maturity_date", True, "05-07-2028", ("maturity_date",), "date"),
    Col("Due_Day", "due_day", False, 5, kind="int"),
    Col("Emi_Receivable_Due_During_Period_No_Of_Emi", "emis_due", True, 28,
        ("emi_receivable_due_during_the_period_no_of_emi", "emi_receivable", "emi_due_till_date"), "int"),
    Col("Emi_Received_During_The_Period_No_Of_Emi", "emis_paid", True, 26,
        ("emi_received_during_period_no_of_emi", "emi_received", "emis_paid"), "count"),
    Col("Emi_Balance_Outstanding_No_Of_Emi", "emis_balance", False, 22,
        ("emi_balance_no_of_emi", "emi_balance", "emi_balance_count"), "count"),
    Col("Last_Payment_Received_Date", "last_payment_date", False, "05-09-2026",
        ("last_payment_date", "last_paid_date"), "date"),
    Col("Current_Interest_Rate", "interest_rate", True, 15.00,
        ("current_int_rate", "current_interest", "interest_rate", "current_roi"), "money"),
    Col("Original_Loan_Tenure", "original_tenure", True, 48,
        ("original_tenure", "original_loan_tenor", "tenure"), "int"),
    Col("Loan_Product", "loan_product", True, "CV", ("product", "product_code")),
    Col("Npa_Flag", "npa_flag", False, "N"),
    Col("Npa Sub Classification", "npa_sub_class", False, "STANDARD", ("npa_sub_class", "npa_subclass")),
    Col("NACH", "nach_flag", False, "Yes", ("nach_flag", "nach_yn", "nach_status", "ptc", "ptc_flag", "ptc_yn", "ptc_status")),
    Col("NACH end date", "nach_end_date", False, "05-07-2028", ("nach_end_date",), "date"),
    Col("Original_Emi_Amount", "emi_amount", True, 22265,
        ("original_emi", "original_emi_amt", "emi_amount"), "money"),
    Col("Loan_Balance", "principal_outstanding", True, 391828.39,
        ("loan_balance_amount", "future_principal_outstanding"), "money"),
    Col("O_S_Principal", "overdue_principal", True, 34093.71, ("os_principal", "overdue_principal"), "money"),
    Col("O_S_Interest", "overdue_interest", True, 10436.29, ("os_interest", "overdue_interest"), "money"),
    Col("Loan_Dpd", "current_dpd", True, 57, ("dpd", "current_dpd"), "int"),
    Col("Penal_Interest", "penal_interest", False, 1300, kind="money"),
    Col("Bounce_Charges", "bounce_charges", False, 1180, kind="money"),
    Col("Other_Charges", "other_charges", False, 0, kind="money"),
    Col("Data_As_Of_Date", "data_as_of_date", True, "01-12-2026", ("data_as_on_date", "data_as_on"), "date"),
]

OVERDUE_KEYS = ("overdue_principal", "overdue_interest", "penal_interest", "bounce_charges", "other_charges")
LOAN_FIELDS = ("loan_account_number", "customer_name", "spoke_branch", "vehicle_registration_number",
               "vehicle_condition", "manufacturer", "loan_status", "closure_date", "original_loan_amount",
               "disbursement_date", "first_emi_date", "maturity_date", "due_day", "emis_due", "emis_paid",
               "emis_balance", "last_payment_date", "interest_rate", "original_tenure", "npa_flag",
               "npa_sub_class", "nach_flag", "nach_end_date", "emi_amount", "principal_outstanding", "current_dpd", "data_as_of_date")

# LoanIn field -> how it is named to the user in row errors
FIELD_LABEL = {c.key: c.header for c in LOAN_COLUMNS} | {
    "branch_code": "Hub_Branch", "product_code": "Loan_Product",
    "next_due_date": "Next due date (derived from Due_Day)",
    "last_emi_due_date": "Last EMI due date (derived from Due_Day)",
    "emis_pending": "Future EMIs (Original_Loan_Tenure - EMIs due)",
}

SCHEDULE_COLUMNS = ["instalment_no", "due_date", "opening_principal", "emi", "principal_component",
                    "interest_component", "closing_principal", "status"]

ALLOWED_EXT = {".csv", ".xlsx"}

# Upload dates are DD-MM-YYYY. Cells Excel itself stores as dates arrive here as YYYY-MM-DD (see _cell),
# so that form is accepted too; it cannot be confused with DD-MM-YYYY.
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S",
                "%Y-%m-%d", "%Y-%m-%d %H:%M:%S")


def _norm(h: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")


# ------------------------------------------------------------------ value converters

def _text(v: Any) -> str:
    s = str(v).strip()
    return re.sub(r"^(\d+)\.0+$", r"\1", s)  # Excel numbers read as 12345.0


def _date(v: Any) -> date:
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{s}' is not a valid date (use DD-MM-YYYY)")


def _money(v: Any) -> Decimal:
    s = re.sub(r"[,\s₹]", "", str(v))
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{v}' is not a number")
    if not d.is_finite():
        raise ValueError(f"'{v}' is not a number")
    return d


def _int(v: Any) -> int:
    d = _money(v)
    if d != d.to_integral_value():
        raise ValueError(f"'{v}' must be a whole number")
    return int(d)


def _count(v: Any) -> Decimal:
    """Number of EMIs as reported by the LMS: may be partial (e.g. 11.65), kept to 2 decimals."""
    d = _money(v)
    if d < 0:
        raise ValueError(f"'{v}' cannot be negative")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


CONVERT: dict[str, Callable[[Any], Any]] = {"text": _text, "date": _date, "money": _money, "int": _int,
                                            "count": _count}


def _mobile(v: Optional[str]) -> Optional[str]:
    if not v:
        return None
    digits = re.sub(r"\D", "", v)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def _on_day(y: int, m: int, day: int) -> date:
    return date(y, m, min(day, monthrange(y, m)[1]))


def _add_month(d: date, n: int, day: int) -> date:
    k = d.year * 12 + d.month - 1 + n
    return _on_day(k // 12, k % 12 + 1, day)


def derive_due_dates(first_emi: date, as_of: date, due_day: Optional[int]) -> tuple[date, Optional[date]]:
    """Next EMI due date after the as-of date, and the last one that fell due (monthly EMIs)."""
    day = due_day or first_emi.day
    nxt = _on_day(as_of.year, as_of.month, day)
    if nxt <= as_of:
        nxt = _add_month(nxt, 1, day)
    if nxt <= first_emi:
        return first_emi, None
    last = _add_month(nxt, -1, day)
    return nxt, (last if last >= first_emi else None)


# ------------------------------------------------------------------ masters (branches must exist; new products are created)

def _make_code(value: str) -> str:
    code = re.sub(r"[^A-Z0-9]", "", value.upper())[:20]
    return code or "M" + hashlib.sha1(value.encode()).hexdigest()[:8].upper()


class _Masters:
    """Resolves Hub_Branch / Loan_Product values (code or name) to master codes. An unknown branch is an error;
    an unknown product is planned as a new one."""

    def __init__(self, db: Session):
        self.idx: dict[str, dict[str, str]] = {"branch": {}, "product": {}}
        self.in_db: dict[str, set[str]] = {"branch": set(), "product": set()}
        self.inactive_branches = set(db.scalars(select(Branch.code).where(Branch.is_deleted.is_(False),
                                                                          Branch.is_active.is_(False))).all())
        for kind, model in (("branch", Branch), ("product", Product)):
            for m in db.scalars(select(model).where(model.is_deleted.is_(False))).all():
                self.idx[kind][m.code.upper()] = m.code
                self.idx[kind].setdefault(m.name.strip().upper(), m.code)
                self.in_db[kind].add(m.code)

    def resolve(self, kind: str, value: str) -> tuple[str, bool]:
        """Returns (code, needs_creating)."""
        idx = self.idx[kind]
        key = value.strip().upper()
        code = idx.get(key) or idx.get(_make_code(value))
        if code is None:
            code = _make_code(value)
            idx[key] = idx[code] = code
        return code, code not in self.in_db[kind]


def _ensure_master(db: Session, user: User, kind: str, info: dict[str, str]) -> None:
    model = Branch if kind == "branch" else Product
    if db.scalar(select(model).where(model.code == info["code"])):
        return
    if kind == "branch":    # store the State master's spelling, not the file's (e.g. MAHARASHTRA)
        info = {**info, "state": ensure_state(db, user, info["state"], "BULK_UPLOAD")}
    obj = Branch(code=info["code"], name=info["name"], state=info["state"]) if kind == "branch" \
        else Product(code=info["code"], name=info["name"])
    db.add(obj)
    db.flush()
    write_audit(db, f"{kind.upper()}_CREATED", user, kind, obj.id, new={**info, "source": "BULK_UPLOAD"})


def _cell(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return str(Decimal(repr(v)))
    if isinstance(v, str):
        v = v.strip()
        # "\N" is the NULL marker in core-system / MySQL exports, e.g. Closure_Date of a loan that is still
        # active. Treat it as an empty cell: optional columns stay blank, mandatory ones report "required".
        if v.upper() == "\\N":
            return None
        return v or None
    return v


def check_file(filename: str, content: bytes) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXT:
        raise AppError("Only .csv and .xlsx files are accepted", "INVALID_FILE_TYPE", 415)
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(f"File exceeds {settings.MAX_UPLOAD_MB} MB", "FILE_TOO_LARGE", 413)
    if ext == ".xlsx" and not content.startswith(b"PK"):
        raise AppError("File content is not a valid .xlsx workbook", "INVALID_FILE_CONTENT", 415)
    return ext


def read_table(filename: str, content: bytes, max_rows: Optional[int] = None) -> tuple[list[str], list[dict[str, Any]]]:
    max_rows = max_rows or settings.MAX_UPLOAD_ROWS
    ext = check_file(filename, content)
    if ext == ".csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise AppError("CSV must be UTF-8 encoded", "INVALID_ENCODING", 415)
        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
    else:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    if not rows:
        raise AppError("File is empty", "EMPTY_FILE", 422)
    headers = [_norm(h) for h in rows[0]]
    data = []
    for r in rows[1:]:
        if all(c in (None, "") for c in r):
            continue
        data.append({headers[i]: _cell(r[i]) if i < len(r) else None for i in range(len(headers))})
    if len(data) > max_rows:
        raise AppError(f"File has more than {max_rows} rows", "TOO_MANY_ROWS", 422)
    return headers, data


def _column_key_map(headers: list[str], columns: Optional[list[Col]] = None) -> dict[str, str]:
    """Template column key -> the normalised header actually present in the file."""
    present = set(headers)
    out = {}
    for c in columns or LOAN_COLUMNS:
        for name in (_norm(c.header),) + c.aliases:
            if name in present:
                out[c.key] = name
                break
    return out


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    return v


def _map_row(row: dict[str, Any], keys: dict[str, str]) -> tuple[dict[str, Any], list[str], list[str]]:
    """Convert one file row to typed values. Returns (values, errors, notes)."""
    vals: dict[str, Any] = {}
    errors: list[str] = []
    notes: list[str] = []
    for c in LOAN_COLUMNS:
        raw = row.get(keys[c.key]) if c.key in keys else None
        # Core-system exports write 0 in a date column when no date is recorded (e.g. no receipt yet).
        if c.kind == "date" and str(raw).strip() in ("0", "0.0"):
            raw = None
        if raw in (None, ""):
            if c.mandatory:
                errors.append(f"{c.header} is required")
            vals[c.key] = None
            continue
        try:
            vals[c.key] = CONVERT[c.kind](raw)
        except ValueError as exc:
            errors.append(f"{c.header}: {exc}")
            vals[c.key] = None
    if vals["mobile_number"] is not None:
        mobile = _mobile(vals["mobile_number"])
        if mobile is None:
            notes.append(f"Contact_No '{vals['mobile_number']}' ignored: not a valid 10-digit mobile number")
        vals["mobile_number"] = mobile
    if vals["due_day"] is not None and not 1 <= vals["due_day"] <= 31:
        errors.append("Due_Day must be between 1 and 31")
        vals["due_day"] = None
    return vals, errors, notes


def _row_warnings(vals: dict[str, Any]) -> list[str]:
    """Issues that do not block the import but are flagged on the row and on the imported loan."""
    pending = vals["original_tenure"] - vals["emis_due"] \
        if vals["original_tenure"] is not None and vals["emis_due"] is not None else None
    return loan_flags(pending, vals["original_tenure"], vals["emis_due"], vals["principal_outstanding"])


def _build_payload(vals: dict[str, Any], branch_code: str, product_code: str) -> dict[str, Any]:
    nxt, last = derive_due_dates(vals["first_emi_date"], vals["data_as_of_date"], vals["due_day"])
    payload: dict[str, Any] = {k: vals[k] for k in LOAN_FIELDS if vals.get(k) is not None}
    payload.update(
        customer_id=vals["customer_id"] or vals["loan_account_number"],
        mobile_number=vals["mobile_number"],
        branch_code=branch_code, product_code=product_code,
        interest_rate_type="FIXED", emi_frequency="MONTHLY",
        next_due_date=nxt, last_emi_due_date=last,
        emis_pending=max(vals["original_tenure"] - vals["emis_due"], 0),  # 0 = flagged, cannot be rescheduled
        overdue={k: vals[k] for k in OVERDUE_KEYS if vals[k] is not None},
    )
    return {k: ({kk: _jsonable(vv) for kk, vv in v.items()} if isinstance(v, dict) else _jsonable(v))
            for k, v in payload.items()}


def _error_text(e: dict[str, Any]) -> str:
    loc = [str(x) for x in e["loc"] if x != "overdue"]
    msg = e["msg"].removeprefix("Value error, ")
    return f"{FIELD_LABEL.get(loc[-1], loc[-1])}: {msg}" if loc else msg


def validate_loan_rows(db: Session, headers: list[str], rows: list[dict[str, Any]],
                       update_existing: bool) -> list[dict[str, Any]]:
    keys = _column_key_map(headers)
    missing = [c.header for c in LOAN_COLUMNS if c.mandatory and c.key not in keys]
    if missing:
        raise AppError("Missing mandatory columns: " + ", ".join(missing), "MISSING_COLUMNS", 422,
                       {"missing_columns": missing})
    lan_col = keys["loan_account_number"]
    lans = [_text(r[lan_col]) if r.get(lan_col) not in (None, "") else "" for r in rows]
    seen: dict[str, int] = {}
    masters = _Masters(db)
    # A deleted loan's number counts as new; its historical record stays deleted.
    existing = set(db.scalars(select(LoanAccount.loan_account_number)
                              .where(LoanAccount.loan_account_number.in_([x for x in lans if x]),
                                     LoanAccount.is_deleted.is_(False))).all())
    results = []
    for idx, (row, lan) in enumerate(zip(rows, lans), start=2):  # row 1 = header
        vals, errors, notes = _map_row(row, keys)
        if lan:
            if lan in seen:
                errors.append(f"Duplicate Loan_No in file (also on row {seen[lan]})")
            else:
                seen[lan] = idx
            if lan in existing and not update_existing:
                errors.append("Loan account already exists in LRMS (enable 'update existing' to overwrite)")

        new_masters: dict[str, dict[str, str]] = {}
        branch_code = product_code = ""
        if vals["hub_branch"]:
            # Branches are never created by a loan upload: they come from Settings > Branches (added or uploaded there).
            branch_code, unknown = masters.resolve("branch", vals["hub_branch"])
            if unknown:
                errors.append(f"Unknown Hub_Branch '{vals['hub_branch']}': add it in Settings > Branches "
                              "(or upload the branch list there) first, by code or name")
            elif branch_code in masters.inactive_branches and lan not in existing:
                errors.append(f"Hub_Branch {branch_code} is inactive: no new loans can be booked at it "
                              "(reactivate it in Settings > Branches)")
        if vals["loan_product"]:
            product_code, create = masters.resolve("product", vals["loan_product"])
            if create:
                new_masters["product"] = {"code": product_code, "name": vals["loan_product"][:100]}
                notes.append(f"New product {product_code} ({vals['loan_product']}) will be created")

        warnings = _row_warnings(vals)
        payload = None
        if not errors:
            payload = _build_payload(vals, branch_code, product_code)
            try:
                LoanIn(**payload)
            except ValidationError as ve:
                errors.extend(_error_text(e) for e in ve.errors())
            else:
                payload["_new_masters"] = new_masters
        results.append({"row": idx, "loan_account_number": lan or None, "valid": not errors,
                        "action": ("UPDATE" if lan in existing else "CREATE") if not errors else None,
                        "errors": errors, "warnings": warnings, "notes": notes,
                        "payload": payload if not errors else None})
    return results


def create_upload(db: Session, user: User, filename: str, content: bytes, update_existing: bool) -> BulkUploadHistory:
    headers, rows = read_table(filename, content)
    results = validate_loan_rows(db, headers, rows, update_existing)
    valid = sum(1 for r in results if r["valid"])
    rec = BulkUploadHistory(upload_type="LOANS", file_name=filename[:200],
                            file_sha256=hashlib.sha256(content).hexdigest(), status="VALIDATED",
                            total_rows=len(results), valid_rows=valid, error_rows=len(results) - valid,
                            row_results=results, uploaded_by=user.id)
    db.add(rec)
    db.flush()
    write_audit(db, "BULK_UPLOAD_VALIDATED", user, "bulk_upload", rec.id,
                new={"file": filename, "rows": len(results), "valid": valid})
    return rec


def _import_loan(db: Session, user: User, rec: BulkUploadHistory, payload: dict[str, Any]) -> None:
    payload = dict(payload)
    # Files validated before the column rename still carry the previous payload key.
    if "ptc_flag" in payload:
        payload.setdefault("nach_flag", payload.pop("ptc_flag"))
    for kind, info in (payload.pop("_new_masters", None) or {}).items():
        _ensure_master(db, user, kind, info)
    data = LoanIn(**payload)
    existing = db.scalar(select(LoanAccount).where(LoanAccount.loan_account_number == data.loan_account_number,
                                                   LoanAccount.is_deleted.is_(False)))
    action = "LOAN_CREATED" if existing is None else "LOAN_UPDATED"
    loan, old, new = upsert_loan(db, data, user, "UPLOAD", rec.id, existing)
    write_audit(db, action, user, "loan_account", loan.id, old, new)


def _import_schedule(db: Session, user: User, rec: BulkUploadHistory, payload: dict[str, Any]) -> None:
    loan = db.get(LoanAccount, payload["loan_id"])
    if loan is None or loan.is_deleted:
        raise AppError("Loan account no longer exists", "NOT_FOUND", 404)
    data = ScheduleIn(rows=payload["rows"])
    old_rows = len(loan.schedule_rows)
    n = replace_schedule(db, loan, data)
    write_audit(db, "LOAN_SCHEDULE_UPLOADED", user, "loan_account", loan.id, old={"rows": old_rows} if old_rows else None,
                new={"rows": n, "billed": sum(r.status == "BILLED" for r in data.rows),
                     "future": sum(r.status == "FUTURE" for r in data.rows), "upload_id": rec.id})


def process_upload(upload_id: int, user_id: int) -> None:
    """Background task: import valid rows in its own transaction scope (row-level savepoints)."""
    db = SessionLocal()
    try:
        rec = db.get(BulkUploadHistory, upload_id)
        user = db.get(User, user_id)
        if not rec or not user:
            return
        imported = 0
        results = copy.deepcopy(rec.row_results)
        import_one = _import_schedule if rec.upload_type == "SCHEDULE" else _import_loan
        for r in results:
            if not r.get("valid"):
                continue
            try:
                with db.begin_nested():
                    import_one(db, user, rec, r["payload"])
                imported += 1
                r["imported"] = True
            except Exception as exc:  # row-level failure is recorded, never silently dropped
                r["imported"] = False
                r["errors"] = (r.get("errors") or []) + [f"Import failed: {getattr(exc, 'message', str(exc))}"]
        rec.row_results = results
        flag_modified(rec, "row_results")
        rec.imported_rows = imported
        rec.status = "COMPLETED"
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("Bulk upload %s failed", upload_id)
        rec = db.get(BulkUploadHistory, upload_id)
        if rec:
            rec.status, rec.error_message = "FAILED", str(exc)[:500]
            db.commit()
    finally:
        db.close()


# ------------------------------------------------------------------ bulk repayment schedules (LMS extract)

SCHEDULE_UPLOAD_COLUMNS: list[Col] = [
    Col("Loan No", "loan_account_number", True, "VFL2500101", ("loan_no", "loan_account_number", "loan_number")),
    Col("Instl Date", "due_date", True, "21-11-2022",
        ("instl_date", "instalment_date", "installment_date", "emi_date", "due_date"), "date"),
    Col("Instl No", "instalment_no", True, 1, ("instl_no", "instalment_no", "installment_no", "emi_no"), "int"),
    Col("Instl Amount", "emi", True, 8660,
        ("instl_amount", "instalment_amount", "installment_amount", "emi_amount", "emi"), "money"),
    Col("Prin Comp", "principal_component", True, 3723.91, ("prin_comp", "principal_component", "principal"), "money"),
    Col("Int Comp", "interest_component", True, 4936.09, ("int_comp", "interest_component", "interest"), "money"),
    Col("Bill Flag", "bill_flag", True, "Y", ("bill_flag", "billed", "billed_flag")),
]
BILL_STATUS = {"Y": "BILLED", "N": "FUTURE"}   # Y = EMI already generated in the LMS; N = not yet generated
SCHEDULE_TOLERANCE = Decimal("1.00")           # rupee rounding allowed in checks below


def _listed(items: list[str], limit: int = 5) -> str:
    return ", ".join(items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _schedule_rows_with_balances(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Opening/closing principal are not in the LMS extract: derive them backwards from the end of the
    schedule (closing after the last instalment = 0), so each row's opening = its principal + closing."""
    closing = Decimal("0")
    for r in reversed(rows):
        r["closing_principal"] = closing
        r["opening_principal"] = closing + r["principal_component"]
        closing = r["opening_principal"]
    return rows


def validate_schedule_rows(db: Session, headers: list[str], rows: list[dict[str, Any]],
                           branch_id: Optional[list[int]]) -> list[dict[str, Any]]:
    """Group the file by Loan No and check each loan's schedule. One result per loan."""
    keys = _column_key_map(headers, SCHEDULE_UPLOAD_COLUMNS)
    missing = [c.header for c in SCHEDULE_UPLOAD_COLUMNS if c.key not in keys]
    if missing:
        raise AppError("Missing mandatory columns: " + ", ".join(missing), "MISSING_COLUMNS", 422,
                       {"missing_columns": missing})
    results: list[dict[str, Any]] = []
    groups: dict[str, list[tuple[int, dict[str, Any], list[str]]]] = {}
    for idx, row in enumerate(rows, start=2):  # row 1 = header
        vals: dict[str, Any] = {}
        errors: list[str] = []
        for c in SCHEDULE_UPLOAD_COLUMNS:
            raw = row.get(keys[c.key])
            if raw in (None, ""):
                errors.append(f"{c.header} is required")
                vals[c.key] = None
                continue
            try:
                vals[c.key] = CONVERT[c.kind](raw)
            except ValueError as exc:
                errors.append(f"{c.header}: {exc}")
                vals[c.key] = None
        if vals["bill_flag"] is not None:
            flag = vals["bill_flag"].strip().upper()
            if flag not in BILL_STATUS:
                errors.append(f"Bill Flag: '{vals['bill_flag']}' must be Y or N")
            vals["bill_flag"] = flag
        if vals["instalment_no"] is not None and vals["instalment_no"] <= 0:
            errors.append("Instl No must be 1 or more")
        if vals["interest_component"] is not None and vals["interest_component"] < 0:
            errors.append("Int Comp cannot be negative")
        if vals["emi"] is not None and vals["emi"] < 0:
            errors.append("Instl Amount cannot be negative")
        lan = vals["loan_account_number"]
        if not lan:
            results.append({"row": idx, "row_range": str(idx), "loan_account_number": None, "valid": False,
                            "action": None, "errors": errors, "warnings": [], "notes": [], "payload": None})
            continue
        groups.setdefault(lan, []).append((idx, vals, errors))

    lans = list(groups)
    q = select(LoanAccount).where(LoanAccount.loan_account_number.in_(lans), LoanAccount.is_deleted.is_(False))
    if branch_id is not None:
        q = q.where(LoanAccount.branch_id.in_(branch_id))
    loans = {x.loan_account_number: x for x in db.scalars(q).unique().all()} if lans else {}
    existing_rows = dict(db.execute(
        select(LoanSchedule.loan_account_id, func.count(LoanSchedule.id))
        .where(LoanSchedule.loan_account_id.in_([x.id for x in loans.values()]))
        .group_by(LoanSchedule.loan_account_id)).all()) if loans else {}

    for lan, items in groups.items():
        first, last = items[0][0], items[-1][0]
        rows_label = str(first) if first == last else f"{first}–{last}"
        errors = [f"Row {i}: {e}" for i, _, errs in items for e in errs]
        warnings: list[str] = []
        notes: list[str] = []
        loan = loans.get(lan)
        if loan is None:
            errors.insert(0, "Loan account not found in LRMS (upload the loan first)")
        seen: dict[int, list[int]] = {}
        for i, v, _ in items:
            if v["instalment_no"] is not None:
                seen.setdefault(v["instalment_no"], []).append(i)
        dups = [f"{no} (rows {', '.join(map(str, rs))})" for no, rs in seen.items() if len(rs) > 1]
        if dups:
            errors.append("Duplicate Instl No: " + _listed(dups))
        if len(items) > 600:
            errors.append(f"{len(items)} instalments; at most 600 are allowed per loan")

        payload = None
        action = None
        if not errors:
            sched = sorted(({k: v[k] for k in ("instalment_no", "due_date", "emi", "principal_component",
                                                "interest_component")} | {"status": BILL_STATUS[v["bill_flag"]]}
                            for _, v, _ in items), key=lambda r: r["instalment_no"])
            # data checks: flagged, never block the import
            nos = [r["instalment_no"] for r in sched]
            gaps = sorted(set(range(nos[0], nos[-1] + 1)) - set(nos))
            if nos[0] != 1 or gaps:
                missing_nos = [str(n) for n in range(1, nos[0])] + [str(n) for n in gaps]
                warnings.append("Instl No not continuous; missing " + _listed(missing_nos))
            bad_dates = [str(b["instalment_no"]) for a, b in zip(sched, sched[1:]) if b["due_date"] <= a["due_date"]]
            if bad_dates:
                warnings.append("Instl Date is not after the previous instalment's for Instl No " + _listed(bad_dates))
            mismatch = [str(r["instalment_no"]) for r in sched
                        if abs(r["principal_component"] + r["interest_component"] - r["emi"]) > SCHEDULE_TOLERANCE]
            if mismatch:
                warnings.append("Prin Comp + Int Comp differs from Instl Amount for Instl No " + _listed(mismatch))
            billed_after = [str(b["instalment_no"]) for a, b in zip(sched, sched[1:])
                            if a["status"] == "FUTURE" and b["status"] == "BILLED"]
            if billed_after:
                warnings.append("Bill Flag Y after an N instalment at Instl No " + _listed(billed_after))
            future = [r for r in sched if r["status"] == "FUTURE"]
            billed = len(sched) - len(future)
            if not future:
                warnings.append("No future instalments (Bill Flag N); simulations will use the projected schedule")
            else:
                fut_principal = sum((r["principal_component"] for r in future), Decimal("0"))
                if abs(fut_principal - loan.principal_outstanding) > SCHEDULE_TOLERANCE:
                    warnings.append(f"Future principal (Prin Comp where Bill Flag N) {fut_principal:,.2f} "
                                    f"differs from the loan's Loan_Balance {loan.principal_outstanding:,.2f}")
                if len(future) != loan.emis_pending:
                    warnings.append(f"{len(future)} future instalments (Bill Flag N) but the loan has "
                                    f"{loan.emis_pending} future EMIs")
                if future[0]["due_date"] != loan.next_due_date:
                    warnings.append(f"First future Instl Date {future[0]['due_date']:%d-%m-%Y} differs from the loan's "
                                    f"next due date {loan.next_due_date:%d-%m-%Y}")
            notes.append(f"{len(sched)} instalments: {billed} billed (Y), {len(future)} future (N)")
            old = existing_rows.get(loan.id, 0)
            if old:
                notes.append(f"Existing schedule of {old} instalments will be replaced")
            action = "REPLACE" if old else "CREATE"
            sched = _schedule_rows_with_balances(sched)
            try:
                ScheduleIn(rows=sched)
            except ValidationError as ve:
                errors.extend(_error_text(e) for e in ve.errors())
            else:
                payload = {"loan_id": loan.id,
                           "rows": [{k: _jsonable(v) for k, v in r.items()} for r in sched]}
        results.append({"row": first, "row_range": rows_label, "loan_account_number": lan, "valid": not errors,
                        "action": action if not errors else None, "errors": errors, "warnings": warnings,
                        "notes": notes, "payload": payload if not errors else None})
    results.sort(key=lambda r: r["row"])
    return results


def create_schedule_upload(db: Session, user: User, filename: str, content: bytes,
                           branch_id: Optional[list[int]]) -> BulkUploadHistory:
    headers, rows = read_table(filename, content, settings.MAX_SCHEDULE_UPLOAD_ROWS)
    results = validate_schedule_rows(db, headers, rows, branch_id)
    valid = sum(1 for r in results if r["valid"])
    rec = BulkUploadHistory(upload_type="SCHEDULE", file_name=filename[:200],
                            file_sha256=hashlib.sha256(content).hexdigest(), status="VALIDATED",
                            total_rows=len(results), valid_rows=valid, error_rows=len(results) - valid,
                            row_results=results, uploaded_by=user.id)
    db.add(rec)
    db.flush()
    write_audit(db, "BULK_UPLOAD_VALIDATED", user, "bulk_upload", rec.id,
                new={"file": filename, "type": "SCHEDULE", "file_rows": len(rows), "loans": len(results),
                     "valid": valid})
    return rec


def schedules_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "repayment_schedule"
    ws.append([c.header for c in SCHEDULE_UPLOAD_COLUMNS])
    for row in (["VFL2500101", "21-11-2022", 1, 8660, 3723.91, 4936.09, "Y"],
                ["VFL2500101", "21-12-2022", 2, 8660, 3794.60, 4865.40, "N"]):
        ws.append(row)
    for i, c in enumerate(SCHEDULE_UPLOAD_COLUMNS, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79")
        ws.column_dimensions[cell.column_letter].width = max(14, len(c.header) + 4)
        if c.kind == "date":
            for r in (2, 3):
                ws.cell(row=r, column=i).number_format = "@"
    ws.column_dimensions["A"].width = 24
    ws.freeze_panes = "A2"
    notes = wb.create_sheet("instructions")
    for line in [
        ["One row per instalment; all instalments of a loan (billed and future) in the same file."],
        ["Loan No must already exist in LRMS. A loan's existing schedule is replaced by the uploaded one."],
        ["Instl Date: DD-MM-YYYY or DD/MM/YYYY (Excel date cells are also accepted)."],
        ["Instl Amount = EMI; Prin Comp / Int Comp = principal / interest due in the instalment. "
         "A moratorium row may have Instl Amount 0 and a negative Prin Comp (interest added to principal)."],
        ["Bill Flag: Y = EMI already generated in the LMS; N = not yet generated (future). "
         "Only N instalments are used as the existing schedule in simulations."],
        ["Opening / closing principal are derived from the end of the schedule (closing after the last EMI = 0)."],
    ]:
        notes.append(line)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_loan_schedule(db: Session, loan: LoanAccount, filename: str,
                        content: bytes) -> tuple[list[ScheduleRowIn], list[str], list[str]]:
    """Actual schedule for ONE loan, uploaded from its loan page. Accepts the LMS extract layout
    (Loan No, Instl Date, Instl No, Instl Amount, Prin Comp, Int Comp, Bill Flag; Loan No may be left out)
    with the same checks as the bulk upload, or the older internal layout (instalment_no, due_date, ...).
    Returns (rows, warnings, notes)."""
    headers, rows = read_table(filename, content, settings.MAX_SCHEDULE_UPLOAD_ROWS)
    keys = _column_key_map(headers, SCHEDULE_UPLOAD_COLUMNS)
    legacy = {"instalment_no", "due_date", "emi", "principal_component", "interest_component"}
    if legacy <= set(headers) and "bill_flag" not in keys:
        return parse_schedule(filename, content), [], []  # older internal layout (status column, no Bill Flag)

    if "loan_account_number" not in keys:  # single-loan file without a Loan No column
        headers = headers + ["loan_no"]
        for r in rows:
            r["loan_no"] = loan.loan_account_number
    else:
        col = keys["loan_account_number"]
        others = sorted({_text(r[col]) for r in rows if r.get(col) not in (None, "")} - {loan.loan_account_number})
        if others:
            raise AppError(f"The file has instalments of other loans ({_listed(others)}). Upload a file for "
                           f"{loan.loan_account_number} only, or use Bulk Upload > Repayment schedules.",
                           "OTHER_LOANS_IN_FILE", 422)
        for r in rows:  # rows with a blank Loan No belong to this loan
            if r.get(col) in (None, ""):
                r[col] = loan.loan_account_number
    if not rows:
        raise AppError("The file has no instalment rows", "EMPTY_FILE", 422)

    results = validate_schedule_rows(db, headers, rows, [loan.branch_id])
    res = next(r for r in results if r["loan_account_number"] == loan.loan_account_number)
    if not res["valid"]:
        errs = [e.removeprefix("Loan account not found in LRMS (upload the loan first)") for e in res["errors"]]
        errs = [e for e in errs if e]
        raise AppError("Schedule file has errors: " + "; ".join(errs[:10]) +
                       (f"; and {len(errs) - 10} more" if len(errs) > 10 else ""), "INVALID_ROWS", 422,
                       {"errors": errs})
    return [ScheduleRowIn(**r) for r in res["payload"]["rows"]], res["warnings"], res["notes"]


def parse_schedule(filename: str, content: bytes) -> list[ScheduleRowIn]:
    headers, rows = read_table(filename, content)
    missing = [c for c in ("instalment_no", "due_date", "emi", "principal_component", "interest_component")
               if c not in headers]
    if missing:
        raise AppError("Missing schedule columns: " + ", ".join(missing), "MISSING_COLUMNS", 422)
    out, errors = [], []
    for i, r in enumerate(rows, start=2):
        try:
            out.append(ScheduleRowIn(**{k: v for k, v in r.items() if k in SCHEDULE_COLUMNS and v is not None}))
        except ValidationError as ve:
            errors.append({"row": i, "errors": [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in ve.errors()]})
    if errors:
        raise AppError("Schedule file has invalid rows", "INVALID_ROWS", 422, errors)
    return out


def loan_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "loans"
    ws.append([c.header for c in LOAN_COLUMNS])
    ws.append([c.example for c in LOAN_COLUMNS])
    for i, c in enumerate(LOAN_COLUMNS, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79" if c.mandatory else "7F7F7F")
        ws.column_dimensions[cell.column_letter].width = min(max(14, len(c.header) + 2), 45)
        if c.kind == "date":
            ws.cell(row=2, column=i).number_format = "@"  # keep DD-MM-YYYY as typed
    ws.freeze_panes = "B2"
    notes = wb.create_sheet("instructions")
    for line in [
        ["Dark blue headers are mandatory; grey are optional. Header names are matched ignoring case and spaces."],
        ["Dates: DD-MM-YYYY (e.g. 05-08-2024); Excel date cells are also accepted. "
         "Amounts: plain numbers, commas allowed."],
        ["Hub_Branch: an existing branch code or name from Settings > Branches (a loan whose branch is not listed "
         "there is rejected). Loan_Product: an existing code or name; a new value is created as a product on import."],
        ["Loan_Balance = future principal outstanding. O_S_Principal / O_S_Interest = overdue principal / interest."],
        ["Emi_Receivable_Due_During_Period_No_Of_Emi = EMIs due till date; "
         "Emi_Received_During_The_Period_No_Of_Emi = EMIs paid till date."],
        ["Emi_Balance_Outstanding_No_Of_Emi is stored for reference; future EMIs are computed as "
         "Original_Loan_Tenure - EMIs due. Next due date is derived from Due_Day "
         "(or the day of Emi_Start_Date) after Data_As_Of_Date."],
        ["Customer_Id is optional; when blank the Loan_No is used as the customer ID."],
        ["Enter Yes or No in the optional NACH column (Y / N are also accepted). "
         "NACH end date is optional; enter DD-MM-YYYY or leave it blank."],
        ["EMIs are treated as MONTHLY at a FIXED rate; change these on the loan screen if needed."],
    ]:
        notes.append(line)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def schedule_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "schedule"
    ws.append(SCHEDULE_COLUMNS)
    ws.append([1, "2026-12-05", 210000, 13800, 11262.5, 2537.5, 198737.5, "FUTURE"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def as_decimal(v: Any) -> Optional[Decimal]:
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except InvalidOperation:
        return None

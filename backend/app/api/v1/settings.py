"""Settings: Branches, Products and States masters (list with usage, add, edit, delete; branches also from Excel)."""
import io
from typing import Any

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError, Conflict, NotFound
from app.models import Branch, LoanAccount, Product, SchemeMaster, SchemeVersion, State, User
from app.models.auth import user_branches
from app.schemas import BranchIn, BranchUpdate, ProductIn, ProductOut, ProductUpdate, StateIn, StateOut
from app.services import documents
from app.services.audit import write_audit
from app.services.masters import ensure_state
from app.services.uploads import read_table

router = APIRouter(prefix="/settings", tags=["settings"])
PERM = "user:manage"


def _schemes_using(db: Session, key: str, value: str) -> list[str]:
    """Draft/active scheme versions whose eligibility list (eligible_products / eligible_states) holds value."""
    rows = db.execute(select(SchemeMaster.name, SchemeVersion.version_no, SchemeVersion.config)
                      .join(SchemeMaster, SchemeMaster.id == SchemeVersion.scheme_id)
                      .where(SchemeVersion.status.in_(("DRAFT", "ACTIVE")))).all()
    v = value.lower()
    return [f"{n} v{no}" for n, no, cfg in rows
            if any(str(x).lower() == v for x in (cfg or {}).get(key) or [])]


def _in_use_error(what: str, schemes: list[str]) -> AppError:
    return Conflict(f"{what} is used by scheme version(s): {', '.join(schemes)}. "
                    "Create a new version without it (and retire drafts) first.")


# ---------------------------------------------------------------- branches

def _branch_usage(db: Session, b: Branch) -> tuple[int, int]:
    """Active loans booked at the branch, and users who have it as home or additional branch."""
    loans = db.scalar(select(func.count()).select_from(LoanAccount)
                      .where(LoanAccount.branch_id == b.id, LoanAccount.is_deleted.is_(False))) or 0
    extra = select(user_branches.c.user_id).where(user_branches.c.branch_id == b.id)
    users = db.scalar(select(func.count()).select_from(User).where(
        User.is_deleted.is_(False), or_(User.branch_id == b.id, User.id.in_(extra)))) or 0
    return loans, users


def _branch_out(db: Session, b: Branch) -> dict:
    loans, users = _branch_usage(db, b)
    return {"id": b.id, "code": b.code, "name": b.name, "state": b.state, "region": b.region, "is_active": b.is_active,
            "loan_count": loans, "user_count": users}


def _get_branch(db: Session, bid: int) -> Branch:
    b = db.get(Branch, bid)
    if not b or b.is_deleted:
        raise NotFound("Branch")
    return b


def _name_taken(db: Session, name: str, exclude: int | None = None) -> bool:
    q = select(Branch.id).where(func.lower(Branch.name) == name.lower(), Branch.is_deleted.is_(False))
    if exclude:
        q = q.where(Branch.id != exclude)
    return db.scalar(q) is not None


def _save_branch(db: Session, user: User, request: Request, code: str, name: str, state: str,
                 region: str | None, source: str, is_active: bool | None = None) -> tuple[Branch, str]:
    """Create the branch, restore a deleted one with the same code, or update an existing one.
    is_active None = unchanged (new and restored branches are active). Returns the branch and what happened:
    created | updated | unchanged."""
    b = db.scalar(select(Branch).where(func.upper(Branch.code) == code))
    if _name_taken(db, name, exclude=b.id if b else None):
        raise Conflict(f"Another branch is already named '{name}'")
    state = ensure_state(db, user, state, "BRANCH", request)
    if b and not b.is_deleted:
        old = {"name": b.name, "state": b.state, "region": b.region, "is_active": b.is_active}
        new = {"name": name, "state": state, "region": region, "is_active": b.is_active if is_active is None else is_active}
        if old == new:
            return b, "unchanged"
        b.name, b.state, b.region, b.is_active = name, state, region, new["is_active"]
        db.flush()
        write_audit(db, "BRANCH_UPDATED", user, "branch", b.id, old, {**new, "source": source}, request)
        return b, "updated"
    active = True if is_active is None else is_active
    if b:   # restore a deleted branch with the same code
        b.is_deleted, b.name, b.state, b.region, b.is_active = False, name, state, region, active
    else:
        b = Branch(code=code, name=name, state=state, region=region, is_active=active)
        db.add(b)
    db.flush()
    write_audit(db, "BRANCH_CREATED", user, "branch", b.id,
                new={"code": code, "name": name, "state": state, "region": region, "source": source}, request=request)
    return b, "created"


@router.get("/branches")
def list_branches(db: Session = Depends(get_db), _: User = Depends(require_permission(PERM))):
    return [_branch_out(db, b) for b in
            db.scalars(select(Branch).where(Branch.is_deleted.is_(False)).order_by(Branch.name)).all()]


@router.post("/branches", status_code=201)
def create_branch(data: BranchIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(PERM))):
    b = db.scalar(select(Branch).where(func.upper(Branch.code) == data.code, Branch.is_deleted.is_(False)))
    if b:
        raise Conflict(f"Branch code {data.code} already exists")
    b, _ = _save_branch(db, user, request, data.code, data.name, data.state, data.region, "MANUAL", data.is_active)
    return _branch_out(db, b)


@router.patch("/branches/{bid}")
def update_branch(bid: int, data: BranchUpdate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(PERM))):
    """Name, state, region and status can change; the code is what loans and uploads refer to (Hub_Branch)."""
    b = _get_branch(db, bid)
    b, _ = _save_branch(db, user, request, b.code.upper(), data.name, data.state, data.region, "MANUAL", data.is_active)
    return _branch_out(db, b)


@router.delete("/branches/{bid}", status_code=204)
def delete_branch(bid: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_permission(PERM))):
    b = _get_branch(db, bid)
    loans, users = _branch_usage(db, b)
    if loans or users:
        what = " and ".join(x for x in (f"{loans} loan account(s)" if loans else "",
                                         f"{users} user(s)" if users else "") if x)
        raise Conflict(f"Branch is used by {what} and cannot be deleted")
    b.is_deleted = True
    write_audit(db, "BRANCH_DELETED", user, "branch", b.id, {"code": b.code, "name": b.name}, None, request)


class BranchBulkDelete(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


@router.post("/branches/bulk-delete")
def bulk_delete_branches(data: BranchBulkDelete, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(require_permission(PERM))):
    """Delete several branches ("Delete all"). Each is checked on its own: branches still used by loans or users
    are kept and listed with the reason, the rest are deleted."""
    deleted, skipped = [], []
    for bid in dict.fromkeys(data.ids):
        b = db.get(Branch, bid)
        if not b or b.is_deleted:
            skipped.append({"id": bid, "branch": str(bid), "reason": "Not found"})
            continue
        loans, users = _branch_usage(db, b)
        if loans or users:
            what = " and ".join(x for x in (f"{loans} loan account(s)" if loans else "",
                                             f"{users} user(s)" if users else "") if x)
            skipped.append({"id": b.id, "branch": f"{b.name} ({b.code})", "reason": f"Used by {what}"})
            continue
        b.is_deleted = True
        write_audit(db, "BRANCH_DELETED", user, "branch", b.id, {"code": b.code, "name": b.name, "bulk": True}, None, request)
        deleted.append(b.code)
    write_audit(db, "BRANCHES_BULK_DELETED", user, "branch", None, request=request,
                new={"deleted": len(deleted), "skipped": len(skipped)})
    return {"deleted": deleted, "skipped": skipped}


BRANCH_HEADERS = ["Branch_Code", "Branch_Name", "State", "Region", "Status"]
BRANCH_UPLOAD_LIMIT = 2000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/branches/template.xlsx")
def branch_template(db: Session = Depends(get_db), _: User = Depends(require_permission(PERM))):
    """Branches sheet to fill in (pre-filled with the current branches, so it can also be used to edit them),
    how to fill each column, and the known states."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Branches"
    rows = [[b.code, b.name, b.state, b.region, "Active" if b.is_active else "Inactive"] for b in
            db.scalars(select(Branch).where(Branch.is_deleted.is_(False)).order_by(Branch.code)).all()]
    documents.xl_sheet(ws, BRANCH_HEADERS, rows)
    for col, width in zip("ABCDE", (18, 30, 24, 20, 12)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    documents.xl_sheet(wb.create_sheet("How to fill"), ["Column", "Needed", "What to enter"], [
        ["Branch_Code", "Required", "Letters, digits, _ or - (max 20), e.g. PUN01. The same code as Hub_Branch in loan uploads. "
                                    "An existing code updates that branch; a new code adds a branch"],
        ["Branch_Name", "Required", "e.g. Pune Main"],
        ["State", "Required", "As on the States sheet; a new state is added to Settings > States"],
        ["Region", "Optional", "e.g. West"],
        ["Status", "Optional", "Active or Inactive. Inactive branches keep their loans and users but get no new ones. "
                               "Blank: unchanged (new branches are Active)"],
    ])
    states = db.scalars(select(State.name).where(State.is_deleted.is_(False)).order_by(State.name)).all()
    documents.xl_sheet(wb.create_sheet("States"), ["State"], [[s] for s in states])
    for name in ("How to fill", "States"):
        for col, width in zip("ABC", (18, 14, 90)):
            wb[name].column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="branches_upload_template.xlsx"'})


def _text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():   # Excel turns 101 into 101.0
        v = int(v)
    return " ".join(str(v).split()) if v is not None else ""


@router.post("/branches/upload")
async def upload_branches(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                          user: User = Depends(require_permission(PERM))):
    """Add and update branches from the filled-in template. Each row is handled on its own: a new code adds a
    branch, an existing code updates its name, state and region; invalid rows are skipped with the reason."""
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(f"File exceeds {settings.MAX_UPLOAD_MB} MB", "FILE_TOO_LARGE", 413)
    headers, rows = read_table(file.filename or "", content, max_rows=BRANCH_UPLOAD_LIMIT)
    alias = {"branch_code": "code", "code": "code", "hub_branch": "code", "branch_name": "name", "name": "name",
             "state": "state", "region": "region", "status": "status", "active": "status"}
    cols = {alias[h]: h for h in headers if h in alias}
    if not {"code", "name", "state"} <= set(cols):
        raise AppError("The file needs the columns Branch_Code, Branch_Name and State (download the template)",
                       "MISSING_COLUMNS", 422)
    if not rows:
        raise AppError("The file has no branches", "EMPTY_FILE", 422)
    out: dict[str, list] = {"created": [], "updated": [], "unchanged": [], "skipped": []}
    seen: set[str] = set()
    for i, raw in enumerate(rows, start=2):   # row 1 is the header
        r = {k: _text(raw.get(h)) for k, h in cols.items()}
        label = r.get("code") or r.get("name") or f"row {i}"
        try:
            status = (r.get("status") or "").lower()
            if status not in ("", "active", "inactive", "y", "n", "yes", "no"):
                out["skipped"].append({"row": i, "branch": label, "reason": "Status must be Active or Inactive"})
                continue
            active = None if not status else status in ("active", "y", "yes")
            data = BranchIn(code=r["code"], name=r["name"], state=r["state"], region=r.get("region") or None, is_active=active)
        except ValidationError as e:
            err = e.errors()[0]
            field = {"code": "Branch_Code", "name": "Branch_Name"}.get(str(err["loc"][0]), str(err["loc"][0]).title())
            key = str(err["loc"][0])
            msg = ("is required" if not r.get(key)
                   else "may contain only letters, digits, _ or - (max 20)" if key == "code"
                   else err["msg"].removeprefix("Value error, "))
            out["skipped"].append({"row": i, "branch": label, "reason": f"{field} {msg}"})
            continue
        if data.code in seen:
            out["skipped"].append({"row": i, "branch": label, "reason": "This code appears more than once in the file"})
            continue
        seen.add(data.code)
        try:
            with db.begin_nested():
                b, what = _save_branch(db, user, request, data.code, data.name, data.state, data.region, "UPLOAD",
                                       data.is_active)
        except AppError as e:
            out["skipped"].append({"row": i, "branch": label, "reason": e.message})
            continue
        out[what].append({"row": i, "code": b.code, "name": b.name, "state": b.state})
    write_audit(db, "BRANCHES_UPLOADED", user, "branch", None, request=request,
                new={"file": file.filename, **{k: len(v) for k, v in out.items()}})
    return out


# ---------------------------------------------------------------- products

def _product_out(db: Session, p: Product) -> dict:
    n = db.scalar(select(func.count()).select_from(LoanAccount)
                  .where(LoanAccount.product_id == p.id, LoanAccount.is_deleted.is_(False)))
    return {**ProductOut.model_validate(p).model_dump(), "loan_count": n or 0}


@router.get("/products")
def list_products(db: Session = Depends(get_db), _: User = Depends(require_permission(PERM))):
    return [_product_out(db, p) for p in
            db.scalars(select(Product).where(Product.is_deleted.is_(False)).order_by(Product.name)).all()]


@router.post("/products", status_code=201)
def create_product(data: ProductIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission(PERM))):
    code, name = data.code.strip().upper(), data.name.strip()
    p = db.scalar(select(Product).where(Product.code == code))
    if p and not p.is_deleted:
        raise Conflict(f"Product code {code} already exists")
    if db.scalar(select(Product).where(func.lower(Product.name) == name.lower(), Product.is_deleted.is_(False))):
        raise Conflict(f"A product named '{name}' already exists")
    if p:                       # restore a deleted product with the same code
        p.is_deleted, p.name = False, name
    else:
        p = Product(code=code, name=name)
        db.add(p)
    db.flush()
    write_audit(db, "PRODUCT_CREATED", user, "product", p.id, new={"code": code, "name": name}, request=request)
    return _product_out(db, p)


def _get_product(db: Session, pid: int) -> Product:
    p = db.get(Product, pid)
    if not p or p.is_deleted:
        raise NotFound("Product")
    return p


@router.patch("/products/{pid}")
def update_product(pid: int, data: ProductUpdate, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission(PERM))):
    """Only the name can change: the code is what loans, uploads and schemes refer to."""
    p = _get_product(db, pid)
    name = data.name.strip()
    if db.scalar(select(Product).where(func.lower(Product.name) == name.lower(), Product.id != p.id,
                                       Product.is_deleted.is_(False))):
        raise Conflict(f"A product named '{name}' already exists")
    old = p.name
    p.name = name
    db.flush()
    write_audit(db, "PRODUCT_UPDATED", user, "product", p.id, {"name": old}, {"name": name}, request)
    return _product_out(db, p)


@router.delete("/products/{pid}", status_code=204)
def delete_product(pid: int, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission(PERM))):
    p = _get_product(db, pid)
    loans = _product_out(db, p)["loan_count"]
    if loans:
        raise Conflict(f"Product is used by {loans} loan account(s) and cannot be deleted")
    schemes = _schemes_using(db, "eligible_products", p.code)
    if schemes:
        raise _in_use_error("Product", schemes)
    p.is_deleted = True
    write_audit(db, "PRODUCT_DELETED", user, "product", p.id, {"code": p.code, "name": p.name}, None, request)


# ---------------------------------------------------------------- states

def _branches_in(db: Session, name: str):
    return select(Branch).where(func.lower(func.trim(Branch.state)) == name.strip().lower(),
                                Branch.is_deleted.is_(False))


def _state_out(db: Session, s: State) -> dict:
    n = db.scalar(select(func.count()).select_from(_branches_in(db, s.name).subquery()))
    return {**StateOut.model_validate(s).model_dump(), "branch_count": n or 0}


def _check_unique_state(db: Session, name: str, code: str | None, exclude: int | None = None) -> None:
    q = select(State).where(State.is_deleted.is_(False))
    if exclude:
        q = q.where(State.id != exclude)
    if db.scalar(q.where(func.lower(State.name) == name.lower())):
        raise Conflict(f"State '{name}' already exists")
    if code and db.scalar(q.where(State.code == code)):
        raise Conflict(f"State code {code} already exists")


@router.get("/states")
def list_states(db: Session = Depends(get_db), _: User = Depends(require_permission(PERM))):
    return [_state_out(db, s) for s in
            db.scalars(select(State).where(State.is_deleted.is_(False)).order_by(State.name)).all()]


@router.post("/states", status_code=201)
def create_state(data: StateIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission(PERM))):
    name, code = data.name.strip(), (data.code or "").strip().upper() or None
    _check_unique_state(db, name, code)
    s = db.scalar(select(State).where(func.lower(State.name) == name.lower()))
    # a deleted row still holds its unique code: free it before reuse
    stale = db.scalar(select(State).where(State.code == code, State.is_deleted.is_(True))) if code else None
    if stale and stale is not s:
        stale.code = None
    if s:                       # restore a deleted state with the same name
        s.is_deleted, s.name, s.code = False, name, code
    else:
        s = State(name=name, code=code)
        db.add(s)
    db.flush()
    write_audit(db, "STATE_CREATED", user, "state", s.id, new={"name": name, "code": code}, request=request)
    return _state_out(db, s)


def _get_state(db: Session, sid: int) -> State:
    s = db.get(State, sid)
    if not s or s.is_deleted:
        raise NotFound("State")
    return s


@router.patch("/states/{sid}")
def update_state(sid: int, data: StateIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission(PERM))):
    """Renaming a state also renames it on its branches (and so on their loans)."""
    s = _get_state(db, sid)
    name, code = data.name.strip(), (data.code or "").strip().upper() or None
    _check_unique_state(db, name, code, exclude=s.id)
    old = {"name": s.name, "code": s.code}
    if name != s.name:
        schemes = _schemes_using(db, "eligible_states", s.name)
        if schemes and name.lower() != s.name.lower():
            raise _in_use_error(f"State '{s.name}'", schemes)
        for b in db.scalars(_branches_in(db, s.name)).all():
            b.state = name
    stale = db.scalar(select(State).where(State.code == code, State.is_deleted.is_(True))) if code else None
    if stale:
        stale.code = None
    s.name, s.code = name, code
    db.flush()
    write_audit(db, "STATE_UPDATED", user, "state", s.id, old, {"name": name, "code": code}, request)
    return _state_out(db, s)


@router.delete("/states/{sid}", status_code=204)
def delete_state(sid: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission(PERM))):
    s = _get_state(db, sid)
    branches = _state_out(db, s)["branch_count"]
    if branches:
        raise Conflict(f"State is used by {branches} branch(es) and cannot be deleted")
    schemes = _schemes_using(db, "eligible_states", s.name)
    if schemes:
        raise _in_use_error(f"State '{s.name}'", schemes)
    s.is_deleted = True
    write_audit(db, "STATE_DELETED", user, "state", s.id, {"name": s.name, "code": s.code}, None, request)

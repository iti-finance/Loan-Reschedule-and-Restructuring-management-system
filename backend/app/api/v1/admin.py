"""Users, masters (branches/products/roles), system configuration and audit log."""
import csv
import io
import json
import re
import secrets
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError, Conflict, NotFound
from app.core.security import hash_password, password_policy_errors
from app.models import (
    AccessRequest, AuditLog, Branch, LoanAccount, Permission, Product, Role, Simulation, State, SystemConfiguration, User,
)
from app.schemas import (
    AccessApproveIn, AccessRejectIn, AccessRequestOut, BranchOut, Page, PermissionOut, ProductOut, RoleCreate,
    RoleDetailOut, RoleOut, RoleUpdate, StateOut, UserCreate, UserOut, UserUpdate,
)
from app.services import account_links as links
from app.services import documents
from app.services.audit import write_audit
from app.services.masters import ensure_state
from app.services.uploads import read_table

router = APIRouter(tags=["admin"])


# ---------------------------------------------------------------- masters (read for all users)

@router.get("/masters/branches", response_model=list[BranchOut])
def branches(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(Branch).where(Branch.is_deleted.is_(False)).order_by(Branch.name)).all()


@router.get("/masters/products", response_model=list[ProductOut])
def products(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(Product).where(Product.is_deleted.is_(False)).order_by(Product.name)).all()


@router.get("/masters/states", response_model=list[StateOut])
def states(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(State).where(State.is_deleted.is_(False)).order_by(State.name)).all()


@router.get("/masters/roles", response_model=list[RoleOut])
def roles(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(Role).order_by(Role.id)).all()


@router.get("/masters/users", response_model=list[dict])
def user_lookup(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Lightweight list for report filters (maker / approver)."""
    return [{"id": u.id, "full_name": u.full_name, "role": u.role.code}
            for u in db.scalars(select(User).where(User.is_deleted.is_(False)).order_by(User.full_name)).all()]


@router.post("/masters/branches", response_model=BranchOut, status_code=201)
def create_branch(request: Request, code: str = Body(...), name: str = Body(...), state: str = Body(...),
                  db: Session = Depends(get_db), user: User = Depends(require_permission("user:manage"))):
    if db.scalar(select(Branch).where(Branch.code == code)):
        raise Conflict("Branch code already exists")
    b = Branch(code=code.upper(), name=name, state=ensure_state(db, user, state, "BRANCH", request))
    db.add(b)
    db.flush()
    write_audit(db, "BRANCH_CREATED", user, "branch", b.id, new={"code": b.code, "name": name, "state": state}, request=request)
    return b


@router.post("/masters/products", response_model=ProductOut, status_code=201)
def create_product(request: Request, code: str = Body(...), name: str = Body(...),
                   db: Session = Depends(get_db), user: User = Depends(require_permission("user:manage"))):
    if db.scalar(select(Product).where(Product.code == code)):
        raise Conflict("Product code already exists")
    p = Product(code=code.upper(), name=name)
    db.add(p)
    db.flush()
    write_audit(db, "PRODUCT_CREATED", user, "product", p.id, new={"code": p.code, "name": name}, request=request)
    return p


# ---------------------------------------------------------------- users

@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    return [UserOut.model_validate(u) for u in
            db.scalars(select(User).where(User.is_deleted.is_(False)).order_by(User.username)).all()]


def _role(db: Session, code: str) -> Role:
    r = db.scalar(select(Role).where(Role.code == code))
    if not r:
        raise AppError("Unknown role", "INVALID_ROLE", 422)
    return r


def _check_email_free(db: Session, email: str, exclude_id: int | None = None) -> None:
    """Email is the login ID, so no two users (deleted ones included) may share it."""
    q = select(User.id).where(func.lower(User.email) == email)
    if exclude_id is not None:
        q = q.where(User.id != exclude_id)
    if db.scalar(q):
        raise Conflict("Email is already used by another user")


def _send_invite(db: Session, u: User, admin: User, request: Request, background: BackgroundTasks) -> None:
    token = links.issue(db, u, links.INVITE, request.client.host if request.client else None)
    subject, text = links.invite_email(u, links.link("activate", token), admin.full_name)
    background.add_task(links.send_quietly, u.email, subject, text)
    write_audit(db, "USER_INVITED", admin, "user", u.id, new={"email": u.email}, request=request)


def _inactive(b: Branch) -> AppError:
    return AppError(f"Branch {b.name} ({b.code}) is inactive: it cannot be given to users", "BRANCH_INACTIVE", 422)


def _check_location(db: Session, role, branch_id: Optional[int], current: Optional[int] = None) -> None:
    """A user works at head office (no branch) or at a home branch. A branch-restricted role needs its branch:
    without one, the user would not be limited to any branch. An inactive branch cannot be newly assigned
    (a user already there keeps it)."""
    if branch_id is not None:
        b = db.get(Branch, branch_id)
        if not b or b.is_deleted:
            raise NotFound("Branch")
        if not b.is_active and branch_id != current:
            raise _inactive(b)
    if branch_id is None and role.branch_restricted:
        raise AppError(f"The {role.name} role works within branches: choose the user's branch", "BRANCH_REQUIRED", 422)


def _extra_branches(db: Session, branch_id: Optional[int], ids: list[int], current: set[int] = frozenset()) -> list[Branch]:
    """Branches a branch user covers besides the home branch. Head office users already see every branch.
    Inactive branches cannot be added (ones the user already has are kept)."""
    ids = [i for i in dict.fromkeys(ids) if i != branch_id]
    if ids and branch_id is None:
        raise AppError("Additional branches are for branch users: choose a home branch first, "
                       "or leave them empty (head office users see every branch)", "HOME_BRANCH_REQUIRED", 422)
    out = []
    for i in ids:
        b = db.get(Branch, i)
        if not b or b.is_deleted:
            raise NotFound("Branch")
        if not b.is_active and i not in current:
            raise _inactive(b)
        out.append(b)
    return out


def _new_user(db: Session, data: UserCreate, admin: User, request: Request, background: BackgroundTasks,
              source: dict[str, Any] | None = None) -> User:
    """Create an account: with an emailed invitation (first password set by the user) or a temporary password
    (changed at first sign-in)."""
    if not data.username:
        data.username = _unique_username(db, data.email)
    elif db.scalar(select(User).where(User.username == data.username)):
        raise Conflict("Username already exists")
    _check_email_free(db, data.email)
    if data.send_invite:
        if not settings.password_reset_enabled:
            raise AppError("Email is not set up, so invitations can't be sent. Set a temporary password instead.",
                           "INVITES_DISABLED", 422)
        # Nobody knows this password; the user replaces it from the invitation link.
        password_hash, must_change = hash_password(secrets.token_urlsafe(32)), False
    else:
        errs = password_policy_errors(data.password or "")
        if errs:
            raise AppError("Password must contain " + ", ".join(errs), "WEAK_PASSWORD", 422)
        password_hash, must_change = hash_password(data.password), True
    role = _role(db, data.role_code)
    _check_location(db, role, data.branch_id)
    extras = _extra_branches(db, data.branch_id, data.additional_branch_ids)
    u = User(username=data.username, full_name=data.full_name, email=data.email, employee_code=data.employee_code,
             designation=data.designation, role_id=role.id, branch_id=data.branch_id,
             password_hash=password_hash, must_change_password=must_change, activation_pending=data.send_invite)
    u.additional_branches = extras
    db.add(u)
    db.flush()
    db.refresh(u)
    write_audit(db, "USER_CREATED", admin, "user", u.id,
                new={"username": u.username, "role": data.role_code, "branch_id": data.branch_id,
                     "additional_branch_ids": [b.id for b in extras],
                     "invited": data.send_invite, **(source or {})}, request=request)
    if data.send_invite:
        _send_invite(db, u, admin, request, background)
    return u


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(data: UserCreate, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("user:manage"))):
    return UserOut.model_validate(_new_user(db, data, admin, request, background))


# ---------------------------------------------------------------- bulk user creation from Excel / CSV

BULK_USER_HEADERS = ["Full_Name", "Email", "Username", "Employee_Code", "Designation", "Role", "Location", "Branch",
                     "Additional_Branches"]
BULK_USER_LIMIT = 500


@router.get("/users/bulk-template.xlsx")
def bulk_user_template(db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    """Blank Users sheet to fill in, with the roles and branches it accepts and how to fill each column."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    documents.xl_sheet(ws, BULK_USER_HEADERS, [])
    for col, width in zip("ABCDEFGHI", (26, 32, 18, 16, 22, 18, 14, 24, 30)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    help_rows = [
        ["Full_Name", "Required", "e.g. Dhara Joshi"],
        ["Email", "Required", "Sign-in ID; must not be used by another user"],
        ["Username", "Optional", "Letters, digits, . _ - ; left blank: taken from the email (part before @)"],
        ["Employee_Code", "Optional", ""],
        ["Designation", "Optional", ""],
        ["Role", "Required", "Role name or code, as on the Roles sheet"],
        ["Location", "Optional", "Head office or Branch; left blank: Branch when a branch is given, else Head office"],
        ["Branch", "For Branch users", "Home branch: name or code, as on the Branches sheet. Required for roles limited to branches"],
        ["Additional_Branches", "Optional", "Other branches the user covers, separated by commas, e.g. PUN02, NSK01. "
                                            "Branch users only"],
    ]
    documents.xl_sheet(wb.create_sheet("How to fill"), ["Column", "Needed", "What to enter"], help_rows)
    roles_ = db.scalars(select(Role).order_by(Role.id)).all()
    documents.xl_sheet(wb.create_sheet("Roles"), ["Role", "Code", "Location"],
                       [[r.name, r.code, "Branch only" if r.branch_restricted else "Head office or Branch"] for r in roles_])
    brs = db.scalars(select(Branch).where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
                     .order_by(Branch.name)).all()
    documents.xl_sheet(wb.create_sheet("Branches"), ["Branch", "Code", "State"],
                       [[b.name, b.code, b.state] for b in brs])
    for name in ("How to fill", "Roles", "Branches"):
        for col, width in zip("ABC", (22, 22, 70)):
            wb[name].column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="users_upload_template.xlsx"'})


def _temp_password() -> str:
    """A one-off temporary password that meets the password policy (changed at first sign-in)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(max(settings.PASSWORD_MIN_LENGTH, 10)))
    return f"{body[:4]}-{body[4:]}A{secrets.choice('23456789')}a"


def _bulk_text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():   # Excel turns 1234 into 1234.0
        v = int(v)
    return "" if v is None else str(v).strip()


@router.post("/users/bulk-upload")
async def bulk_upload_users(request: Request, background: BackgroundTasks, file: UploadFile = File(...),
                            delivery: str = Form("invite", pattern="^(invite|password)$"),
                            db: Session = Depends(get_db), admin: User = Depends(require_permission("user:manage"))):
    """Create several users from the filled-in template: each valid row becomes an account (invitation email,
    or a temporary password returned once in this response); the other rows are skipped with the reason."""
    if delivery == "invite" and not settings.password_reset_enabled:
        raise AppError("Email is not set up, so invitations can't be sent. Choose temporary passwords instead.",
                       "INVITES_DISABLED", 422)
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise AppError(f"File exceeds {settings.MAX_UPLOAD_MB} MB", "FILE_TOO_LARGE", 413)
    headers, rows = read_table(file.filename or "", content, max_rows=BULK_USER_LIMIT)
    if not {"full_name", "email", "role"} <= set(headers):
        raise AppError("The file needs at least the columns Full_Name, Email and Role (download the template)",
                       "MISSING_COLUMNS", 422)
    if not rows:
        raise AppError("The file has no users", "EMPTY_FILE", 422)

    roles_ = db.scalars(select(Role)).all()
    role_by = {k.lower(): r for r in roles_ for k in (r.code, r.name)}
    brs = db.scalars(select(Branch).where(Branch.is_deleted.is_(False))).all()
    branch_by = {k.lower(): b for b in brs for k in (b.code, b.name)}
    created, skipped, seen_email, seen_user = [], [], set(), set()
    for i, raw in enumerate(rows, start=2):   # row 1 is the header
        r = {k: _bulk_text(raw.get(k)) for k in ("full_name", "email", "username", "employee_code", "designation",
                                                  "role", "location", "branch", "additional_branches")}
        label = r["email"] or r["full_name"] or f"row {i}"

        def skip(reason: str) -> None:
            skipped.append({"row": i, "user": label, "reason": reason})

        role = role_by.get(r["role"].lower())
        if not r["role"]:
            skip("Role is missing"); continue
        if not role:
            skip(f"Unknown role '{r['role']}'"); continue
        loc = r["location"].lower().replace(" ", "")
        if loc in ("", "branch"):
            loc = "branch" if (r["branch"] or loc == "branch") else "ho"
        elif loc in ("headoffice", "ho"):
            loc = "ho"
        else:
            skip("Location must be Head office or Branch"); continue
        branch = None
        if loc == "branch":
            if not r["branch"]:
                skip("Branch is missing"); continue
            branch = branch_by.get(r["branch"].lower())
            if not branch:
                skip(f"Unknown branch '{r['branch']}'"); continue
        extra_names = [p.strip() for p in re.split(r"[,;|\n]", r["additional_branches"]) if p.strip()]
        if extra_names and not branch:
            skip("Additional branches are for Branch users (head office users see every branch)"); continue
        unknown = [n for n in extra_names if n.lower() not in branch_by]
        if unknown:
            skip(f"Unknown additional branch '{unknown[0]}'"); continue
        extras = list(dict.fromkeys(branch_by[n.lower()] for n in extra_names))
        username = r["username"] or links_safe_username(r["email"])
        password = _temp_password() if delivery == "password" else None
        try:
            data = UserCreate(username=username, full_name=r["full_name"], email=r["email"],
                              employee_code=r["employee_code"] or None, designation=r["designation"] or None,
                              role_code=role.code, branch_id=branch.id if branch else None,
                              additional_branch_ids=[b.id for b in extras],
                              send_invite=delivery == "invite", password=password)
        except ValidationError as e:
            err = e.errors()[0]
            field = str(err["loc"][0]).replace("_", " ") if err.get("loc") else "value"
            skip(f"{field.capitalize()}: {err['msg'].removeprefix('Value error, ')}"); continue
        if data.email in seen_email:
            skip("This email appears more than once in the file"); continue
        if data.username in seen_user:
            skip("This username appears more than once in the file"); continue
        seen_email.add(data.email)
        seen_user.add(data.username)
        try:
            with db.begin_nested():
                u = _new_user(db, data, admin, request, background, source={"bulk_upload": file.filename or "file"})
        except AppError as e:
            skip(e.message); continue
        created.append({"row": i, "username": u.username, "full_name": u.full_name, "email": u.email,
                        "role": role.name, "branch": branch.name if branch else "Head office",
                        "additional_branches": [b.name for b in extras if b.id != branch.id] if branch else [],
                        **({"temporary_password": password} if password else {})})
    write_audit(db, "USERS_BULK_UPLOADED", admin, "user", None,
                new={"file": file.filename, "created": len(created), "skipped": len(skipped), "delivery": delivery},
                request=request)
    return {"created": created, "skipped": skipped, "delivery": delivery}


def links_safe_username(email: str) -> str:
    """Username suggested from an email: the part before @, limited to the allowed characters."""
    return re.sub(r"[^a-z0-9_.-]", "", email.split("@")[0].lower())[:60]


def _unique_username(db: Session, email: str) -> str:
    """A free username made from the email: "jagan.r", else "jagan.r2", "jagan.r3", … (at least 3 characters).
    Deleted accounts keep their usernames, so they are skipped too."""
    base = links_safe_username(email) or "user"
    taken = set(db.scalars(select(User.username).where(User.username.like(f"{base[:56]}%"))).all())
    candidate = base if len(base) >= 3 else None
    n = 2
    while candidate is None or candidate in taken:
        candidate = f"{base[:56]}{n}"
        n += 1
    return candidate


@router.post("/users/{user_id}/invite", response_model=UserOut)
def resend_invite(user_id: int, request: Request, background: BackgroundTasks, db: Session = Depends(get_db),
                  admin: User = Depends(require_permission("user:manage"))):
    """(Re)send the set-your-password invitation to a user who has not signed in yet; earlier links stop working."""
    u = db.get(User, user_id)
    if not u or u.is_deleted:
        raise NotFound("User")
    if u.last_login_at is not None and not u.activation_pending:
        raise AppError("This user has already signed in. Use password reset instead.", "ALREADY_ACTIVE", 422)
    if not settings.password_reset_enabled:
        raise AppError("Email is not set up, so invitations can't be sent.", "INVITES_DISABLED", 422)
    u.activation_pending = True
    _send_invite(db, u, admin, request, background)
    return UserOut.model_validate(u)


# ---------------------------------------------------------------- access requests (from the sign-in page)

@router.get("/access-requests", response_model=list[AccessRequestOut])
def list_access_requests(status: Optional[str] = Query(None, pattern="^(PENDING|APPROVED|REJECTED)$"),
                         db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    q = select(AccessRequest).order_by(AccessRequest.created_at.desc(), AccessRequest.id.desc()).limit(500)
    if status:
        q = q.where(AccessRequest.status == status)
    return [AccessRequestOut.model_validate(r) for r in db.scalars(q).all()]


@router.get("/access-requests/count")
def count_access_requests(db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    """Pending requests, for the sidebar badge."""
    return {"pending": db.scalar(select(func.count()).select_from(AccessRequest).where(AccessRequest.status == "PENDING")) or 0}


def _pending_request(db: Session, request_id: int) -> AccessRequest:
    r = db.get(AccessRequest, request_id)
    if not r:
        raise NotFound("Access request")
    if r.status != "PENDING":
        raise AppError(f"This request was already {r.status.lower()}", "ALREADY_DECIDED", 409)
    return r


@router.post("/access-requests/{request_id}/approve", response_model=UserOut, status_code=201)
def approve_access_request(request_id: int, data: AccessApproveIn, request: Request, background: BackgroundTasks,
                           db: Session = Depends(get_db), admin: User = Depends(require_permission("user:manage"))):
    r = _pending_request(db, request_id)
    u = _new_user(db, data, admin, request, background, source={"access_request_id": r.id})
    r.status, r.decided_by_id, r.decided_at, r.user_id = "APPROVED", admin.id, datetime.now(timezone.utc), u.id
    write_audit(db, "ACCESS_APPROVED", admin, "access_request", r.id,
                new={"user_id": u.id, "role": data.role_code, "invited": data.send_invite}, request=request)
    return UserOut.model_validate(u)


@router.post("/access-requests/{request_id}/reject", response_model=AccessRequestOut)
def reject_access_request(request_id: int, data: AccessRejectIn, request: Request, background: BackgroundTasks,
                          db: Session = Depends(get_db), admin: User = Depends(require_permission("user:manage"))):
    r = _pending_request(db, request_id)
    reason = (data.reason or "").strip() or None
    r.status, r.decided_by_id, r.decided_at, r.decision_reason = "REJECTED", admin.id, datetime.now(timezone.utc), reason
    write_audit(db, "ACCESS_REJECTED", admin, "access_request", r.id, new={"reason": reason}, request=request)
    if settings.password_reset_enabled:   # tell the requester, when email is set up
        background.add_task(links.send_quietly, r.email, f"{settings.APP_NAME}: access request not approved",
                            f"Hello {r.full_name},\n\nYour request for {settings.APP_NAME} access was not approved."
                            + (f"\n\nReason: {reason}" if reason else "")
                            + f"\n\nFor questions, contact your administrator.\n\n{settings.COMPANY_NAME}")
    db.flush()
    db.refresh(r)
    return AccessRequestOut.model_validate(r)


def _user_audit_fields(u: User) -> dict[str, Any]:
    """Everything an edit can change, so the audit trail shows which field a save actually touched."""
    return {"full_name": u.full_name, "email": u.email, "designation": u.designation, "role": u.role.code,
            "branch_id": u.branch_id, "is_active": u.is_active,
            "additional_branch_ids": sorted(b.id for b in u.additional_branches)}


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserUpdate, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("user:manage"))):
    u = db.get(User, user_id)
    if not u or u.is_deleted:
        raise NotFound("User")
    old = _user_audit_fields(u)
    if data.role_code and u.id == admin.id and data.role_code != "ADMIN":
        raise AppError("You cannot remove your own administrator role", "SELF_DEMOTION", 422)
    if data.is_active is False and u.id == admin.id:
        raise AppError("You cannot deactivate your own account", "SELF_DEACTIVATION", 422)
    if data.email is not None:
        _check_email_free(db, data.email, exclude_id=u.id)
    for f in ("full_name", "email", "designation", "is_active"):
        v = getattr(data, f)
        if v is not None:
            setattr(u, f, v)
    # branch_id: left out = unchanged; null = head office
    branch_id = data.branch_id if "branch_id" in data.model_fields_set else u.branch_id
    role = _role(db, data.role_code) if data.role_code else u.role
    if branch_id != u.branch_id or role.id != u.role_id:
        _check_location(db, role, branch_id, current=u.branch_id)
    # additional_branch_ids: left out = unchanged (kept, minus the new home branch); a move to head office clears them
    if data.additional_branch_ids is not None:
        extras = _extra_branches(db, branch_id, data.additional_branch_ids,
                                 current={b.id for b in u.additional_branches} | ({u.branch_id} if u.branch_id else set()))
    else:
        extras = [b for b in u.additional_branches if b.id != branch_id] if branch_id is not None else []
    u.branch_id, u.role_id = branch_id, role.id
    u.additional_branches = extras
    if data.reset_password:
        errs = password_policy_errors(data.reset_password)
        if errs:
            raise AppError("Password must contain " + ", ".join(errs), "WEAK_PASSWORD", 422)
        u.password_hash = hash_password(data.reset_password)
        u.must_change_password, u.failed_login_attempts, u.locked_until = True, 0, None
    db.flush()
    db.refresh(u)
    new = _user_audit_fields(u)
    if data.reset_password:
        new["password_reset"] = True
    write_audit(db, "USER_UPDATED", admin, "user", u.id, old, new, request)
    return UserOut.model_validate(u)


# ---------------------------------------------------------------- roles and permissions

SYSTEM_ROLE = "ADMIN"   # always holds every permission; cannot be edited or deleted (prevents lock-out)
# The maker-checker-approver workflow's own roles: their permissions can be changed, but they cannot be deleted.
BUILT_IN_ROLES = {"MAKER", "CHECKER", "APPROVER"}
# Permissions that work for head office users only (users with a home branch are refused), so a role limited
# to branches cannot hold them.
HEAD_OFFICE_ONLY = {"proposal:generate"}


def _check_head_office_only(restricted: bool, codes: list[str]) -> None:
    blocked = sorted(HEAD_OFFICE_ONLY & set(codes)) if restricted else []
    if blocked:
        raise AppError(f"{', '.join(blocked)} is for head office users only, so a role limited to branches cannot "
                       "have it", "HEAD_OFFICE_PERMISSION", 422)


def _role_out(db: Session, r: Role) -> RoleDetailOut:
    users = db.scalar(select(func.count()).select_from(User).where(User.role_id == r.id, User.is_deleted.is_(False)))
    return RoleDetailOut(id=r.id, code=r.code, name=r.name, description=r.description or "",
                         branch_restricted=r.branch_restricted, permissions=sorted(p.code for p in r.permissions),
                         user_count=users or 0, is_system=r.code == SYSTEM_ROLE,
                         built_in=r.code == SYSTEM_ROLE or r.code in BUILT_IN_ROLES)


def _permissions(db: Session, codes: list[str]) -> list[Permission]:
    found = db.scalars(select(Permission).where(Permission.code.in_(set(codes)))).all()
    unknown = set(codes) - {p.code for p in found}
    if unknown:
        raise AppError(f"Unknown permission(s): {', '.join(sorted(unknown))}", "INVALID_PERMISSION", 422)
    return list(found)


def _get_role(db: Session, role_id: int) -> Role:
    r = db.get(Role, role_id)
    if not r:
        raise NotFound("Role")
    return r


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    return [PermissionOut(code=p.code, description=p.description, head_office_only=p.code in HEAD_OFFICE_ONLY)
            for p in db.scalars(select(Permission).order_by(Permission.code)).all()]


@router.get("/roles", response_model=list[RoleDetailOut])
def list_roles(db: Session = Depends(get_db), _: User = Depends(require_permission("user:manage"))):
    return [_role_out(db, r) for r in db.scalars(select(Role).order_by(Role.id)).all()]


@router.post("/roles", response_model=RoleDetailOut, status_code=201)
def create_role(data: RoleCreate, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("user:manage"))):
    code = data.code.upper()
    if db.scalar(select(Role).where(Role.code == code)):
        raise Conflict("Role code already exists")
    _check_head_office_only(data.branch_restricted, data.permissions)
    r = Role(code=code, name=data.name.strip(), description=data.description.strip(),
             branch_restricted=data.branch_restricted, permissions=_permissions(db, data.permissions))
    db.add(r)
    db.flush()
    write_audit(db, "ROLE_CREATED", admin, "role", r.id,
                new={"code": code, "name": r.name, "branch_restricted": r.branch_restricted,
                     "permissions": sorted(data.permissions)}, request=request)
    return _role_out(db, r)


@router.patch("/roles/{role_id}", response_model=RoleDetailOut)
def update_role(role_id: int, data: RoleUpdate, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("user:manage"))):
    r = _get_role(db, role_id)
    if r.code == SYSTEM_ROLE and (data.permissions is not None or data.branch_restricted):
        raise AppError("The Admin role always has every permission and cannot be changed",
                       "SYSTEM_ROLE", 422)
    if data.permissions is not None and r.id == admin.role_id and "user:manage" not in data.permissions:
        raise AppError("You cannot remove 'user:manage' from your own role", "SELF_LOCKOUT", 422)
    if data.permissions is not None or data.branch_restricted is not None:
        _check_head_office_only(r.branch_restricted if data.branch_restricted is None else data.branch_restricted,
                                [p.code for p in r.permissions] if data.permissions is None else data.permissions)
    old = {"name": r.name, "description": r.description, "branch_restricted": r.branch_restricted,
           "permissions": sorted(p.code for p in r.permissions)}
    if data.name is not None:
        r.name = data.name.strip()
    if data.description is not None:
        r.description = data.description.strip()
    if data.branch_restricted is not None:
        r.branch_restricted = data.branch_restricted
    if data.permissions is not None:
        r.permissions = _permissions(db, data.permissions)
    db.flush()
    write_audit(db, "ROLE_UPDATED", admin, "role", r.id, old,
                {"name": r.name, "description": r.description, "branch_restricted": r.branch_restricted,
                 "permissions": sorted(p.code for p in r.permissions)}, request)
    return _role_out(db, r)


@router.delete("/roles/{role_id}", status_code=204)
def delete_role(role_id: int, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_permission("user:manage"))):
    r = _get_role(db, role_id)
    if r.code == SYSTEM_ROLE:
        raise AppError("The Admin role cannot be deleted", "SYSTEM_ROLE", 422)
    if r.code in BUILT_IN_ROLES:
        raise AppError(f"{r.name} is a built-in workflow role and cannot be deleted; leave it unassigned instead",
                       "BUILT_IN_ROLE", 422)
    active = db.scalar(select(func.count()).select_from(User).where(User.role_id == r.id, User.is_deleted.is_(False)))
    if active:
        raise Conflict(f"Role is assigned to {active} user(s); move them to another role first")
    removed = db.scalar(select(func.count()).select_from(User).where(User.role_id == r.id))
    if removed:
        raise Conflict(f"Role is still referenced by {removed} deleted user(s) kept for the audit trail; "
                       "it cannot be deleted, but you can leave it unassigned")
    write_audit(db, "ROLE_DELETED", admin, "role", r.id,
                {"code": r.code, "name": r.name, "permissions": sorted(p.code for p in r.permissions)}, None, request)
    db.delete(r)
    db.flush()


# ---------------------------------------------------------------- system configuration

@router.get("/system-config")
def get_config(db: Session = Depends(get_db), _: User = Depends(require_permission("scheme:manage"))):
    return [{"key": c.key, "value": c.value, "description": c.description}
            for c in db.scalars(select(SystemConfiguration).order_by(SystemConfiguration.key)).all()]


@router.put("/system-config/{key}")
def set_config(key: str, request: Request, value: Any = Body(..., embed=True), db: Session = Depends(get_db),
               user: User = Depends(require_permission("scheme:manage"))):
    c = db.scalar(select(SystemConfiguration).where(SystemConfiguration.key == key))
    if not c:
        raise NotFound("Configuration key")
    old = c.value
    c.value, c.updated_by = value, user.id
    write_audit(db, "CONFIG_UPDATED", user, "system_configuration", key, {"value": old}, {"value": value}, request)
    return {"key": key, "value": value}


# ---------------------------------------------------------------- audit log

@dataclass
class AuditFilters:
    """Filters shared by the audit list and its CSV export. Lists are comma-separated; times are ISO 8601 with
    an offset (the browser sends the user's local midnight), so a day means the user's day, not UTC's."""
    action: Optional[str] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    user: Optional[str] = None
    since: Optional[datetime] = None
    until: Optional[datetime] = None

    def apply(self, q):
        csv = lambda v: [x.strip() for x in v.split(",") if x.strip()]
        if self.action:
            q = q.where(AuditLog.action.in_(csv(self.action)))
        if self.entity_type:
            q = q.where(AuditLog.entity_type.in_(csv(self.entity_type)))
        if self.entity_id:
            q = q.where(AuditLog.entity_id == self.entity_id.strip().lstrip("#"))
        if self.user:
            q = q.where(AuditLog.username.in_(csv(self.user)))
        if self.since:
            q = q.where(AuditLog.created_at >= self.since)
        if self.until:
            q = q.where(AuditLog.created_at < self.until)
        return q


def audit_filters(action: Optional[str] = None, entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                  user: Optional[str] = None, since: Optional[datetime] = None, until: Optional[datetime] = None) -> AuditFilters:
    return AuditFilters(action, entity_type, entity_id, user, since, until)


# entity_type -> (model, the column shown as its name): lets the list say "Dhara Joshi" instead of "user #8"
_ENTITY_LABELS: dict[str, tuple[Any, Any]] = {
    "user": (User, User.full_name), "role": (Role, Role.name), "branch": (Branch, Branch.name),
    "product": (Product, Product.name), "state": (State, State.name), "simulation": (Simulation, Simulation.simulation_ref),
    "loan_account": (LoanAccount, LoanAccount.loan_account_number), "access_request": (AccessRequest, AccessRequest.full_name),
}


def _entity_labels(db: Session, rows: list[AuditLog]) -> dict[tuple[str, str], str]:
    """Names for the entities of one page of audit rows: one query per entity type present."""
    wanted: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        if r.entity_type in _ENTITY_LABELS and r.entity_id and str(r.entity_id).isdigit():
            wanted[r.entity_type].add(int(r.entity_id))
    out: dict[tuple[str, str], str] = {}
    for etype, ids in wanted.items():
        model, col = _ENTITY_LABELS[etype]
        for i, label in db.execute(select(model.id, col).where(model.id.in_(ids))).all():
            out[(etype, str(i))] = label
    return out


def _audit_item(r: AuditLog, labels: dict[tuple[str, str], str]) -> dict[str, Any]:
    return {"id": r.id, "at": r.created_at.isoformat() if r.created_at else None, "user": r.username, "action": r.action,
            "entity_type": r.entity_type, "entity_id": r.entity_id,
            "entity_label": labels.get((r.entity_type or "", str(r.entity_id or ""))),
            "old": r.old_values, "new": r.new_values, "ip": r.ip_address}


@router.get("/audit-logs")
def audit_logs(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), f: AuditFilters = Depends(audit_filters),
               db: Session = Depends(get_db), _: User = Depends(require_permission("audit:view"))):
    q = f.apply(select(AuditLog))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(AuditLog.id.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    labels = _entity_labels(db, rows)
    return {"total": total, "page": page, "page_size": page_size, "items": [_audit_item(r, labels) for r in rows]}


@router.get("/audit-logs/facets")
def audit_facets(db: Session = Depends(get_db), _: User = Depends(require_permission("audit:view"))):
    """The values the audit filters offer: actions and entity types that occur, and the users' usernames."""
    actions = db.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action)).all()
    types = db.scalars(select(AuditLog.entity_type).where(AuditLog.entity_type.is_not(None)).distinct()
                       .order_by(AuditLog.entity_type)).all()
    users = db.execute(select(User.username, User.full_name).order_by(User.full_name)).all()
    return {"actions": actions, "entity_types": types, "users": [{"username": u, "full_name": n} for u, n in users]}


AUDIT_EXPORT_LIMIT = 100_000


def _changes_text(old: Any, new: Any) -> str:
    """The changed fields of an audit row in one line, e.g. "is_active: true → false; branch_id: null → 6"."""
    js = lambda v: json.dumps(v, ensure_ascii=False, default=str)
    if isinstance(old, dict) and isinstance(new, dict):
        parts = [f"{k}: {js(old.get(k))} → {js(new.get(k))}" for k in dict.fromkeys([*old, *new])
                 if old.get(k) != new.get(k)]
        return "; ".join(parts) or "no field changes"
    data = new if isinstance(new, dict) else old if isinstance(old, dict) else None
    return "; ".join(f"{k}: {js(v)}" for k, v in data.items()) if data else ""


@router.get("/audit-logs/export.csv")
def export_audit_logs(request: Request, f: AuditFilters = Depends(audit_filters), db: Session = Depends(get_db),
                      user: User = Depends(require_permission("audit:view"))):
    """The filtered audit trail as CSV (newest first, at most AUDIT_EXPORT_LIMIT rows), headed by who exported it,
    when, and with which filters. The export itself is recorded in the audit trail."""
    q = f.apply(select(AuditLog))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(AuditLog.id.desc()).limit(AUDIT_EXPORT_LIMIT)).all()
    labels = _entity_labels(db, rows)
    applied = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in vars(f).items() if v}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"# {settings.APP_NAME} audit trail exported by {user.full_name} ({user.username}) at "
                f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}; filters: {json.dumps(applied) if applied else 'none'}; "
                f"rows: {len(rows)} of {total}"])
    w.writerow(["When (UTC)", "User", "Action", "Entity type", "Entity ID", "Entity", "Changes", "Old values", "New values", "IP"])
    for r in rows:
        w.writerow([r.created_at.isoformat() if r.created_at else "", r.username or "", r.action, r.entity_type or "",
                    r.entity_id or "", labels.get((r.entity_type or "", str(r.entity_id or ""))) or "",
                    _changes_text(r.old_values, r.new_values),
                    json.dumps(r.old_values, default=str) if r.old_values is not None else "",
                    json.dumps(r.new_values, default=str) if r.new_values is not None else "", r.ip_address or ""])
    write_audit(db, "AUDIT_EXPORTED", user, "audit_log", None, new={"rows": len(rows), "filters": applied}, request=request)
    name = f"audit_trail_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    # UTF-8 with BOM so Excel shows ₹ and names correctly
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})

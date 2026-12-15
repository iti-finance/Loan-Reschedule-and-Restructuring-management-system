from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.exceptions import AppError
from app.core.security import create_access_token, hash_password, password_policy_errors, verify_password
from app.models import AccessRequest, AuditLog, PasswordResetToken, User
from app.schemas import (
    AccessRequestIn, ChangePasswordIn, ForgotPasswordIn, ResetPasswordIn, ResetTokenIn, TokenResponse, UserOut,
)
from app.services import account_links as links
from app.services.audit import write_audit

router = APIRouter(prefix="/auth", tags=["auth"])


def _aware(dt: datetime | None) -> datetime | None:
    """Some drivers (e.g. SQLite in tests) return naive datetimes; treat them as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def _log_failed(request_db: Session, username: str, request: Request, reason: str) -> None:
    """Failed logins are audited in a separate transaction so they persist even though the request fails.
    The request's own session has written nothing yet; ending its transaction first releases any read lock
    (SQLite, used by the tests, otherwise blocks the second session's write)."""
    request_db.rollback()
    db = SessionLocal()
    try:
        write_audit(db, "LOGIN_FAILED", None, "user", None, new={"reason": reason}, request=request, username=username)
        db.commit()
    finally:
        db.close()


def _address_blocked(db: Session, ip: str | None, now: datetime) -> bool:
    """Has this network address made LOGIN_FAILURES_PER_ADDRESS failed sign-ins (any accounts, known or not) in
    the last LOGIN_ADDRESS_WINDOW_MINUTES? Counted from the audit trail, which records every failure with its
    address, so the limit holds across server processes and restarts."""
    limit = settings.LOGIN_FAILURES_PER_ADDRESS
    if not limit or not ip:
        return False
    since = now - timedelta(minutes=settings.LOGIN_ADDRESS_WINDOW_MINUTES)
    failures = db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "LOGIN_FAILED", AuditLog.ip_address == ip, AuditLog.created_at > since)) or 0
    return failures >= limit


@router.post("/login", response_model=TokenResponse)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db),
          replace_session: str | None = Form(default=None, max_length=32)):
    # OAuth2 requires the form field to be called "username"; it carries the user's email.
    email = form.username.strip().lower()
    now = datetime.now(timezone.utc)
    if _address_blocked(db, _ip(request), now):
        # checked before the password, so a blocked address learns nothing; the attempt itself counts too,
        # so the block lasts until the address has been quiet for the whole window
        _log_failed(db, form.username, request, "too many from address")
        raise AppError(f"Too many failed sign-ins from this network. Try again in "
                       f"{settings.LOGIN_ADDRESS_WINDOW_MINUTES} minutes.", "TOO_MANY_ATTEMPTS", 429)
    user = db.scalar(select(User).where(func.lower(User.email) == email, User.is_deleted.is_(False))
                     .with_for_update(of=User))
    generic = AppError("Invalid email or password", "INVALID_CREDENTIALS", 401)
    if not user:
        _log_failed(db, form.username, request, "unknown user")
        raise generic
    if not user.is_active:
        _log_failed(db, form.username, request, "inactive")
        raise AppError("Account is disabled", "ACCOUNT_DISABLED", 403)
    if user.locked_until and _aware(user.locked_until) > now:
        _log_failed(db, form.username, request, "locked")
        raise AppError("Account is temporarily locked due to failed logins", "ACCOUNT_LOCKED", 423)
    if not verify_password(form.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=settings.LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
        write_audit(db, "LOGIN_FAILED", user, "user", user.id, new={"reason": "bad password"}, request=request)
        db.commit()
        raise generic
    now = datetime.now(timezone.utc)
    if user.active_session_id and user.session_expires_at and _aware(user.session_expires_at) > now:
        if replace_session != user.active_session_id:
            raise AppError("Your account is already signed in elsewhere.", "ACTIVE_SESSION", 409,
                           {"session_id": user.active_session_id})
        write_audit(db, "SESSION_REPLACED", user, "user", user.id, request=request)
    user.failed_login_attempts, user.locked_until, user.last_login_at = 0, None, now
    expired = bool(user.password_changed_at and
                   _aware(user.password_changed_at) + timedelta(days=settings.PASSWORD_EXPIRY_DAYS) < now)
    user.active_session_id = uuid4().hex
    token, exp = create_access_token(user.username, user.role.code, user.active_session_id, now)
    user.session_expires_at = now.replace(microsecond=0) + timedelta(seconds=exp)
    write_audit(db, "LOGIN_SUCCESS", user, "user", user.id, request=request)
    return TokenResponse(access_token=token, expires_in=exp, must_change_password=user.must_change_password or expired,
                         user=UserOut.model_validate(user))


@router.post("/refresh")
def refresh(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Sliding session: exchange a still-valid token for a fresh one. The frontend calls this
    only while the user is active, so an idle session still expires after ACCESS_TOKEN_EXPIRE_MINUTES."""
    now = datetime.now(timezone.utc)
    token, exp = create_access_token(user.username, user.role.code, user.active_session_id, now)
    result = db.execute(update(User).where(User.id == user.id, User.active_session_id == user.active_session_id)
                        .values(session_expires_at=now.replace(microsecond=0) + timedelta(seconds=exp)))
    if not result.rowcount:
        raise AppError("This session has ended. Sign in again.", "SESSION_ENDED", 401)
    return {"access_token": token, "token_type": "bearer", "expires_in": exp}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.post("/change-password")
def change_password(data: ChangePasswordIn, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise AppError("Current password is incorrect", "INVALID_PASSWORD", 422)
    errs = password_policy_errors(data.new_password)
    if errs:
        raise AppError("Password must contain " + ", ".join(errs), "WEAK_PASSWORD", 422)
    if verify_password(data.new_password, user.password_hash):
        raise AppError("New password must differ from the current password", "PASSWORD_REUSE", 422)
    user.password_hash = hash_password(data.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    user.must_change_password = False
    write_audit(db, "PASSWORD_CHANGED", user, "user", user.id, request=request)
    return {"message": "Password changed"}


# ---- Self-service password reset, access requests and invitations -----------------------------------------
# Public steps answer the same way whether or not an email belongs to an account, and send email after the
# response, so neither the message nor the timing reveals which addresses exist.

RESET_SENT = ("If an active account uses that email, a reset link is on its way. "
              "It works once and expires in {m} minutes.")
RESET_INVALID = AppError("This reset link is invalid, already used or expired. Request a new one.", "RESET_LINK_INVALID", 400)
INVITE_INVALID = AppError("This invitation link is invalid, already used or expired. Ask your administrator to resend it.",
                          "INVITE_LINK_INVALID", 400)
REQUEST_SENT = "Thanks. If the details are valid, an administrator will review your request and you'll get an email to set up your account."


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _reset_email(user: User, url: str) -> str:
    return (f"Hello {user.full_name},\n\n"
            f"We received a request to reset your {settings.APP_NAME} password. Open this link to choose a new one:\n\n"
            f"{url}\n\n"
            f"The link works once and expires in {settings.PASSWORD_RESET_MINUTES} minutes.\n"
            "If you did not ask for this, ignore this email: your password stays the same.\n\n"
            f"{settings.COMPANY_NAME}")


def _set_password(db: Session, user: User, password: str, request: Request, action: str) -> None:
    """Shared by reset and activation: policy, then a fresh password that ends every other session."""
    errs = password_policy_errors(password)
    if errs:
        raise AppError("Password must contain " + ", ".join(errs), "WEAK_PASSWORD", 422)
    if action == "PASSWORD_RESET" and verify_password(password, user.password_hash):
        raise AppError("New password must differ from the current password", "PASSWORD_REUSE", 422)
    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(password)
    user.password_changed_at = now
    user.must_change_password = False
    user.activation_pending = False
    user.failed_login_attempts, user.locked_until = 0, None   # also lifts a lockout
    user.tokens_valid_after = now                              # signs out every existing session
    user.active_session_id = user.session_expires_at = None
    links.close_all(db, user, now)
    write_audit(db, action, user, "user", user.id, request=request)


@router.get("/password-reset/options")
def reset_options():
    """What the sign-in page offers: "Forgot password?" needs email delivery; "Request access" is always on."""
    return {"enabled": settings.password_reset_enabled, "minutes": settings.PASSWORD_RESET_MINUTES,
            "invites": settings.password_reset_enabled, "request_access": True}


@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    if not settings.password_reset_enabled:
        raise AppError("Password reset by email is not set up. Ask your administrator to reset your password.",
                       "RESET_DISABLED", 503)
    email = data.email.strip().lower()
    now = datetime.now(timezone.utc)
    answer = {"message": RESET_SENT.format(m=settings.PASSWORD_RESET_MINUTES)}
    user = db.scalar(select(User).where(func.lower(User.email) == email, User.is_deleted.is_(False)))
    if not user or not user.is_active:
        write_audit(db, "PASSWORD_RESET_REQUESTED", None, "user", None,
                    new={"sent": False, "reason": "unknown or inactive"}, request=request, username=email)
        return answer
    recent = db.scalar(select(func.count()).select_from(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.purpose == links.RESET,
        PasswordResetToken.created_at > now - timedelta(hours=1))) or 0
    if recent >= settings.PASSWORD_RESET_MAX_PER_HOUR:
        write_audit(db, "PASSWORD_RESET_REQUESTED", user, "user", user.id,
                    new={"sent": False, "reason": "hourly limit"}, request=request)
        return answer
    token = links.issue(db, user, links.RESET, _ip(request))
    write_audit(db, "PASSWORD_RESET_REQUESTED", user, "user", user.id, new={"sent": True}, request=request)
    background.add_task(links.send_quietly, user.email, f"{settings.APP_NAME}: reset your password",
                        _reset_email(user, links.link("reset-password", token)))
    return answer


@router.post("/reset-password/check")
def check_reset_link(data: ResetTokenIn, db: Session = Depends(get_db)):
    """Lets the reset page say up front that a link is no longer valid. POST keeps the token out of access logs."""
    row, user = links.valid(db, data.token, links.RESET, RESET_INVALID)
    return {"valid": True, "email": user.email, "expires_at": row.expires_at}


@router.post("/reset-password")
def reset_password(data: ResetPasswordIn, request: Request, db: Session = Depends(get_db)):
    _, user = links.valid(db, data.token, links.RESET, RESET_INVALID)
    _set_password(db, user, data.new_password, request, "PASSWORD_RESET")
    return {"message": "Password reset. Sign in with your new password."}


@router.post("/request-access")
def request_access(data: AccessRequestIn, request: Request, db: Session = Depends(get_db)):
    """A new joiner asks for a login. Nothing is created for an email that already has an account or an open
    request, or past the per-address hourly limit, but the answer is always the same."""
    now = datetime.now(timezone.utc)
    ip = _ip(request)
    answer = {"message": REQUEST_SENT}
    skip = None
    if db.scalar(select(User.id).where(func.lower(User.email) == data.email)):
        skip = "email already has an account"
    elif db.scalar(select(AccessRequest.id).where(AccessRequest.email == data.email, AccessRequest.status == "PENDING")):
        skip = "request already pending"
    elif ip and (db.scalar(select(func.count()).select_from(AccessRequest).where(
            AccessRequest.requested_ip == ip, AccessRequest.created_at > now - timedelta(hours=1))) or 0) >= settings.ACCESS_REQUESTS_PER_HOUR:
        skip = "hourly limit"
    if skip:
        write_audit(db, "ACCESS_REQUESTED", None, "access_request", None, new={"created": False, "reason": skip},
                    request=request, username=data.email)
        return answer
    r = AccessRequest(full_name=data.full_name, email=data.email, employee_code=data.employee_code,
                      designation=data.designation, branch_text=data.branch, note=data.note, requested_ip=ip, created_at=now)
    db.add(r)
    db.flush()
    write_audit(db, "ACCESS_REQUESTED", None, "access_request", r.id, new={"created": True, "email": data.email},
                request=request, username=data.email)
    return answer


@router.post("/activate/check")
def check_invite(data: ResetTokenIn, db: Session = Depends(get_db)):
    _, user = links.valid(db, data.token, links.INVITE, INVITE_INVALID)
    return {"valid": True, "email": user.email, "full_name": user.full_name}


@router.post("/activate")
def activate(data: ResetPasswordIn, request: Request, db: Session = Depends(get_db)):
    """First password, set from the invitation link."""
    _, user = links.valid(db, data.token, links.INVITE, INVITE_INVALID)
    _set_password(db, user, data.new_password, request, "ACCOUNT_ACTIVATED")
    return {"message": "Account ready. Sign in with your email and new password."}



@router.post("/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(update(User).where(User.id == user.id, User.active_session_id == user.active_session_id)
               .values(active_session_id=None, session_expires_at=None))
    write_audit(db, "LOGOUT", user, "user", user.id, request=request)
    return {"message": "Logged out"}

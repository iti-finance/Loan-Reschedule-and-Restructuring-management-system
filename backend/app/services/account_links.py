"""Emailed one-time links: password RESET and first-password INVITE. Only the SHA-256 of a link's secret is stored;
a new link replaces any open link of the same purpose; a link works once and until it expires."""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.models import PasswordResetToken, User
from app.services.mailer import send_email

RESET, INVITE = "RESET", "INVITE"
log = logging.getLogger("lrrms.auth")


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def lifetime(purpose: str) -> timedelta:
    return timedelta(hours=settings.INVITE_LINK_HOURS) if purpose == INVITE else timedelta(minutes=settings.PASSWORD_RESET_MINUTES)


def issue(db: Session, user: User, purpose: str, ip: str | None = None) -> str:
    """A new link for ``user``; earlier open links of the same purpose stop working. Returns the secret."""
    now = datetime.now(timezone.utc)
    for old in db.scalars(select(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.purpose == purpose, PasswordResetToken.used_at.is_(None))):
        old.used_at = now
    token = secrets.token_urlsafe(32)
    db.add(PasswordResetToken(user_id=user.id, purpose=purpose, token_hash=token_hash(token), created_at=now,
                              expires_at=now + lifetime(purpose), requested_ip=ip))
    return token


def valid(db: Session, token: str, purpose: str, error: AppError) -> tuple[PasswordResetToken, User]:
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(token),
                                                     PasswordResetToken.purpose == purpose))
    if not row or row.used_at or _aware(row.expires_at) <= datetime.now(timezone.utc):
        raise error
    user = db.get(User, row.user_id)
    if not user or user.is_deleted or not user.is_active:
        raise error
    return row, user


def close_all(db: Session, user: User, when: datetime) -> None:
    """Every open link of the user (any purpose) stops working, e.g. once a password is set."""
    for t in db.scalars(select(PasswordResetToken).where(PasswordResetToken.user_id == user.id,
                                                         PasswordResetToken.used_at.is_(None))):
        t.used_at = when


def link(path: str, token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/{path}?token={token}"


def send_quietly(to: str, subject: str, text: str) -> None:
    """For BackgroundTasks: after the response, so a failure is logged (the sender can retry), not raised."""
    try:
        send_email(to, subject, text)
    except Exception:  # noqa: BLE001
        log.exception("Email to %s failed (%s)", to, subject)


def invite_email(user: User, url: str, inviter: str) -> tuple[str, str]:
    hours = settings.INVITE_LINK_HOURS
    return (f"{settings.APP_NAME}: set up your account",
            f"Hello {user.full_name},\n\n"
            f"{inviter} has created your {settings.APP_NAME} account. Sign-in email: {user.email}\n\n"
            f"Open this link to choose your password:\n\n{url}\n\n"
            f"The link works once and expires in {hours} hours. If it has expired, ask your administrator to resend it.\n\n"
            f"{settings.COMPANY_NAME}")

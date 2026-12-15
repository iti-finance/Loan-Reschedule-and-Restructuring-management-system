"""Authentication and RBAC dependencies."""
from datetime import datetime, timedelta, timezone
from typing import Callable

import jwt
from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AppError, Forbidden
from app.core.security import decode_token
from app.models import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_PREFIX}/auth/login")


def get_current_user(request: Request, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise AppError("Session expired, please log in again", "TOKEN_EXPIRED", 401)
    except jwt.PyJWTError:
        raise AppError("Invalid authentication token", "INVALID_TOKEN", 401)
    user = db.scalar(select(User).where(User.username == payload.get("sub"), User.is_deleted.is_(False)))
    if not user or not user.is_active:
        raise AppError("User is inactive or not found", "INVALID_USER", 401)
    if not payload.get("sid") or payload["sid"] != user.active_session_id:
        raise AppError("This session has ended. Sign in again.", "SESSION_ENDED", 401)
    # A password reset ends every session signed in before it (millisecond precision; older tokens carry only "iat").
    cutoff = user.tokens_valid_after
    if cutoff is not None:
        cutoff = cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=timezone.utc)
        issued_ms = int(payload.get("iat_ms") or int(payload.get("iat", 0)) * 1000)
        if issued_ms < int(cutoff.timestamp() * 1000):
            raise AppError("Session expired, please log in again", "TOKEN_EXPIRED", 401)
    now = datetime.now(timezone.utc)
    expired = bool(user.password_changed_at and
                   (user.password_changed_at if user.password_changed_at.tzinfo else
                    user.password_changed_at.replace(tzinfo=timezone.utc)) +
                   timedelta(days=settings.PASSWORD_EXPIRY_DAYS) < now)
    password_routes = {
        f"{settings.API_V1_PREFIX}/auth/me",
        f"{settings.API_V1_PREFIX}/auth/refresh",
        f"{settings.API_V1_PREFIX}/auth/change-password",
        f"{settings.API_V1_PREFIX}/auth/logout",
    }
    if (user.must_change_password or expired) and request.url.path not in password_routes:
        raise AppError("Change your password before using the application", "PASSWORD_CHANGE_REQUIRED", 403)
    return user


def require_permission(*codes: str) -> Callable[..., User]:
    """Dependency factory: user must hold ALL listed permissions."""
    def checker(user: User = Depends(get_current_user)) -> User:
        missing = set(codes) - user.permission_codes
        if missing:
            raise Forbidden(f"Missing permission: {', '.join(sorted(missing))}")
        return user
    return checker


def branch_scope(user: User) -> list[int] | None:
    """Users of a branch-restricted role (e.g. Maker) see only the data of their branches: the home branch plus
    any additional branches assigned to them. None = no restriction. An empty list (no branch) sees nothing."""
    return user.branch_ids if user.role.branch_restricted else None


def csv_list(value: str | None, name: str, as_int: bool = False) -> list | None:
    """Parse a multi-value query parameter sent as ``a,b,c`` (a single value still works). Empty -> None."""
    parts = [p.strip() for p in (value or "").split(",") if p.strip()]
    if not parts:
        return None
    if as_int:
        if not all(p.isdigit() for p in parts):
            raise AppError(f"{name} must be comma-separated numbers", "INVALID_FILTER", 422)
        return sorted({int(p) for p in parts})
    return list(dict.fromkeys(parts))

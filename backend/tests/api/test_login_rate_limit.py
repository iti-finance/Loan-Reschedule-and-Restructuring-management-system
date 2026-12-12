"""Per-address sign-in limit: too many failed sign-ins from one network address, across any accounts, blocks
that address for a while, even with the right password; the per-account lockout is a separate rule."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AuditLog
from scripts.seed import demo_email

from tests.api.conftest import PASSWORD

API = "/api/v1"
ADDRESS = "testclient"  # the address Starlette's TestClient reports


def _failures() -> int:
    """Failed sign-ins already recorded for the test address in the window (other tests add some)."""
    since = datetime.now(timezone.utc) - timedelta(minutes=settings.LOGIN_ADDRESS_WINDOW_MINUTES)
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "LOGIN_FAILED", AuditLog.ip_address == ADDRESS, AuditLog.created_at > since)) or 0


def _login(client, email, password):
    return client.post(f"{API}/auth/login", data={"username": email, "password": password})


def test_address_blocked_after_too_many_failures(client, monkeypatch):
    # three more failures reach the limit, spread over unknown emails so no single account locks
    monkeypatch.setattr(settings, "LOGIN_FAILURES_PER_ADDRESS", _failures() + 3)
    for i in range(3):
        assert _login(client, f"nobody{i}@example.com", "Wrong@Pass1").status_code == 401

    # now blocked: even a real user with the right password is turned away, before the password is checked
    r = _login(client, demo_email("maker2"), PASSWORD)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "TOO_MANY_ATTEMPTS"

    # the block is per address and can be switched off (0); the account itself was never locked
    monkeypatch.setattr(settings, "LOGIN_FAILURES_PER_ADDRESS", 0)
    assert _login(client, demo_email("maker2"), PASSWORD).status_code == 200


def test_successful_sign_ins_do_not_count(client, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_FAILURES_PER_ADDRESS", _failures() + 1)
    for _ in range(3):
        assert _login(client, demo_email("checker1"), PASSWORD).status_code == 200

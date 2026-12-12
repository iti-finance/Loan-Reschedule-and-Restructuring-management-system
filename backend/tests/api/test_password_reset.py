"""Self-service password reset: emailed one-time link, generic answers, hourly limit, sessions ended."""
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.services import account_links as auth_api
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import PasswordResetToken, Role, User

API = "/api/v1"
OLD, NEW = "Reset@Old2026", "Reset@New2026"


@pytest.fixture
def outbox(monkeypatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(auth_api, "send_email", lambda to, subject, text: sent.append((to, subject, text)))
    return sent


def _user(email: str) -> None:
    with SessionLocal() as db:
        role = db.scalar(select(Role).where(Role.code == "MAKER"))
        db.add(User(username=email.split("@")[0], full_name="Reset Tester", email=email, password_hash=hash_password(OLD),
                    role_id=role.id, must_change_password=False))
        db.commit()


def _login(client, email, password):
    return client.post(f"{API}/auth/login", data={"username": email, "password": password})


def _token_from(mail: str) -> str:
    link = next(w for w in mail.split() if "/reset-password?token=" in w)
    return parse_qs(urlparse(link).query)["token"][0]


def test_full_reset_flow(client, outbox):
    email = "reset.flow@example.com"
    _user(email)
    old_session = {"Authorization": f"Bearer {_login(client, email, OLD).json()['access_token']}"}

    r = client.post(f"{API}/auth/forgot-password", json={"email": email.upper()})
    assert r.status_code == 200 and "reset link" in r.json()["message"]
    assert len(outbox) == 1 and outbox[0][0] == email
    token = _token_from(outbox[0][2])

    with SessionLocal() as db:  # only the hash is stored
        assert not db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token))

    assert client.post(f"{API}/auth/reset-password/check", json={"token": token}).json()["email"] == email
    r = client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": NEW})
    assert r.status_code == 200, r.text

    assert client.get(f"{API}/auth/me", headers=old_session).status_code == 401   # old session ended
    assert _login(client, email, OLD).status_code == 401
    assert _login(client, email, NEW).status_code == 200
    # the link works once
    assert client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "Other@Pass2026"}).status_code == 400


def test_unknown_email_gets_the_same_answer_and_no_mail(client, outbox):
    _user("reset.known@example.com")
    known = client.post(f"{API}/auth/forgot-password", json={"email": "reset.known@example.com"})
    unknown = client.post(f"{API}/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert [m[0] for m in outbox] == ["reset.known@example.com"]


def test_new_link_replaces_old_and_hourly_limit(client, outbox):
    email = "reset.limit@example.com"
    _user(email)
    for _ in range(settings.PASSWORD_RESET_MAX_PER_HOUR + 1):
        assert client.post(f"{API}/auth/forgot-password", json={"email": email}).status_code == 200
    assert len(outbox) == settings.PASSWORD_RESET_MAX_PER_HOUR
    first, last = _token_from(outbox[0][2]), _token_from(outbox[-1][2])
    assert client.post(f"{API}/auth/reset-password/check", json={"token": first}).status_code == 400
    assert client.post(f"{API}/auth/reset-password/check", json={"token": last}).status_code == 200


def test_weak_password_keeps_the_link_usable(client, outbox):
    email = "reset.weak@example.com"
    _user(email)
    client.post(f"{API}/auth/forgot-password", json={"email": email})
    token = _token_from(outbox[0][2])
    r = client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "short"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "WEAK_PASSWORD"
    assert client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": NEW}).status_code == 200


def test_disabled_without_email_outside_development(client, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "uat")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    assert client.get(f"{API}/auth/password-reset/options").json()["enabled"] is False
    r = client.post(f"{API}/auth/forgot-password", json={"email": "anyone@example.com"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "RESET_DISABLED"

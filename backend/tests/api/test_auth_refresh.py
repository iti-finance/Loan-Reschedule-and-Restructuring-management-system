"""Sliding session: /auth/refresh issues a new token for a valid one and rejects bad tokens."""
from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import settings

API = "/api/v1"


def test_refresh_returns_new_working_token(client, maker):
    r = client.post(f"{API}/auth/refresh", headers=maker)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["username"] == "maker1"


def test_refresh_rejects_expired_token(client):
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    expired = jwt.encode({"sub": "maker1", "role": "MAKER", "iat": past - timedelta(minutes=30), "exp": past,
                          "type": "access"}, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    r = client.post(f"{API}/auth/refresh", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_refresh_requires_token(client):
    assert client.post(f"{API}/auth/refresh").status_code == 401


def test_confirm_replacement_and_reject_stale_sessions(client):
    from tests.api.test_password_reset import _user, OLD
    email = "session.transfer@example.com"
    _user(email)
    credentials = {"username": email, "password": OLD}

    def headers(response):
        assert response.status_code == 200, response.text
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    first = headers(client.post(f"{API}/auth/login", data=credentials))
    assert client.post(f"{API}/auth/login", data={**credentials, "password": "incorrect"}).status_code == 401
    conflict = client.post(f"{API}/auth/login", data=credentials)
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "ACTIVE_SESSION"
    confirmed = {**credentials, "replace_session": conflict.json()["error"]["details"]["session_id"]}
    refreshed = headers(client.post(f"{API}/auth/refresh", headers=first))
    second = headers(client.post(f"{API}/auth/login", data=confirmed))
    assert client.post(f"{API}/auth/login", data=confirmed).status_code == 409
    assert client.get(f"{API}/auth/me", headers=first).status_code == 401
    assert client.post(f"{API}/auth/refresh", headers=refreshed).status_code == 401
    assert client.post(f"{API}/auth/logout", headers=first).status_code == 401
    assert client.get(f"{API}/auth/me", headers=second).status_code == 200
    assert client.post(f"{API}/auth/logout", headers=second).status_code == 200
    assert client.get(f"{API}/auth/me", headers=second).status_code == 401
    assert client.post(f"{API}/auth/login", data=credentials).status_code == 200


def test_expired_session_does_not_prompt_for_takeover(client):
    from sqlalchemy import update
    from app.core.database import SessionLocal
    from app.models import User
    from tests.api.test_password_reset import _user, OLD

    email = "session.expired@example.com"
    _user(email)
    credentials = {"username": email, "password": OLD}
    first = client.post(f"{API}/auth/login", data=credentials)
    assert first.status_code == 200
    with SessionLocal.begin() as db:
        db.execute(update(User).where(User.email == email)
                   .values(session_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert client.post(f"{API}/auth/login", data=credentials).status_code == 200

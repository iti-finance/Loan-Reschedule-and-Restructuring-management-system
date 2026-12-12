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

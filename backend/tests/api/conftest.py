"""API test fixtures: isolated SQLite database seeded with sample data."""
import os
import tempfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["OUTPUT_DIR"] = f"{_tmp}/out"
os.environ["UPLOAD_DIR"] = f"{_tmp}/up"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-pytest-only-0123456789"
os.environ["SEED_DEFAULT_PASSWORD"] = "Lrrms@Demo2026"
# every test request comes from one address ("testclient"): keep the per-address sign-in limit out of the way of
# tests that enter wrong passwords on purpose; test_login_rate_limit sets its own limit
os.environ["LOGIN_FAILURES_PER_ADDRESS"] = "100000"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, User  # noqa: E402
from scripts.seed import demo_email  # noqa: E402
from scripts.seed import main as seed  # noqa: E402

PASSWORD = "Lrrms@Demo2026"


@pytest.fixture(scope="session", autouse=True)
def database():
    Base.metadata.create_all(engine)
    seed(demo_sims=False)
    # Demo users require a password change in the app; API tests need to exercise their permissions directly.
    with SessionLocal.begin() as db:
        for user in db.query(User).all():
            user.must_change_password = False
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def _token(client, username):
    """Sign in as a seeded demo user; login is by email (the OAuth2 form field is still named "username")."""
    r = client.post("/api/v1/auth/login", data={"username": demo_email(username), "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


_loan_seq = iter(range(1, 10_000))


@pytest.fixture(scope="session")
def new_loan(client):
    """Factory: a fresh loan of its own (relief is allowed only once per loan, so tests that implement a
    proposal must not share the seeded loans)."""
    def make(headers, **overrides) -> int:
        n = next(_loan_seq)
        body = {
            "customer_id": f"CUSTNEW{n}", "customer_name": "Test Borrower", "mobile_number": "9876500022",
            "loan_account_number": f"NEWLAN{n:05d}", "branch_code": "PUN01", "product_code": "CV",
            "disbursement_date": "2025-01-10", "original_loan_amount": "300000", "original_tenure": 36,
            "interest_rate": "14", "emi_amount": "10254", "first_emi_date": "2025-02-05", "next_due_date": "2027-01-05",
            "maturity_date": "2028-01-05", "principal_outstanding": "130000", "current_dpd": 0, "emis_paid": 23,
            "emis_pending": 13, "data_as_of_date": "2026-12-01",
            "overdue": {"overdue_principal": "0", "overdue_interest": "0", "penal_interest": "0",
                        "bounce_charges": "0", "other_charges": "0"}, **overrides}
        r = client.post("/api/v1/loans", headers=headers, json=body)
        assert r.status_code == 201, r.text
        return r.json()["id"]
    return make


@pytest.fixture(scope="session")
def maker(client):
    return _token(client, "maker1")


@pytest.fixture(scope="session")
def maker2(client):
    return _token(client, "maker2")


@pytest.fixture(scope="session")
def checker(client):
    return _token(client, "checker1")


@pytest.fixture(scope="session")
def approver(client):
    return _token(client, "approver1")


@pytest.fixture(scope="session")
def admin(client):
    return _token(client, "admin")

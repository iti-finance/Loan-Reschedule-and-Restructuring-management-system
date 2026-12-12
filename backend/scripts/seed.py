"""Seed reference data, demo users, SAMPLE schemes and internally consistent sample loans.

Usage:  python -m scripts.seed            (idempotent: skips existing records)
        python -m scripts.seed --demo-simulations   (also creates a few simulations for the dashboard)

IMPORTANT: The scheme configurations created here are SAMPLES for testing only.
They are not NBFC policy or regulatory guidance. Administrators must configure
real schemes as approved by the company's credit/compliance functions.
"""
import argparse
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import SessionLocal  # noqa: E402
from app.core.india_states import INDIA_STATES  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.engine.core import add_months, calculate_emi, generate_schedule  # noqa: E402
from app.models import (  # noqa: E402
    Branch, LoanSchedule, Permission, Product, Role, SchemeMaster, SchemeVersion, State, SystemConfiguration, User,
)
from app.schemas import LoanIn, OverdueIn, ProposalParams, SimulationCreate  # noqa: E402
from app.services.loans import upsert_loan  # noqa: E402

PERMISSIONS = {
    "loan:read": "View loans", "loan:write": "Create/edit loans", "loan:delete": "Delete loans",
    "loan:upload": "Bulk upload loans and schedules",
    "simulation:create": "Run and save simulations", "simulation:read": "View simulations",
    "simulation:bulk": "Run bulk (multi-loan) simulations and save their results as proposals",
    "workflow:submit": "Submit / communicate proposals", "workflow:check": "Review proposals (checker)",
    "workflow:approve": "Approve or reject proposals", "workflow:implement": "Record LMS implementation",
    "workflow:override_segregation": "Act as maker, checker and approver on the same proposal",
    "proposal:generate": "Download borrower proposal PDF (head office users only)", "report:view": "View reports",
    "report:export": "Export reports", "dashboard:view": "View dashboard", "scheme:manage": "Manage schemes and configuration",
    "user:manage": "Manage users and masters", "audit:view": "View audit logs",
}
ROLES = {
    "MAKER": ("Maker", ["loan:read", "loan:write", "loan:upload", "simulation:create", "simulation:bulk", "simulation:read",
                        "workflow:submit", "report:view", "dashboard:view"]),   # no proposal PDF: head office only
    "CHECKER": ("Checker", ["loan:read", "simulation:read", "workflow:check", "proposal:generate", "report:view",
                            "report:export", "dashboard:view"]),
    "APPROVER": ("Approver", ["loan:read", "simulation:read", "workflow:approve", "workflow:implement",
                              "proposal:generate", "report:view", "report:export", "dashboard:view"]),
    # Administrator holds every permission. Self-approval is still blocked by the
    # workflow rules (the maker of a proposal cannot check or approve it).
    "ADMIN": ("Admin", list(PERMISSIONS)),
}
# kept in step with alembic 0021_role_descriptions (which fills them in on existing databases)
ROLE_DESCRIPTIONS = {
    "MAKER": "Creates loan simulations and relief proposals for their branches, and submits them for checking.",
    "CHECKER": "Verifies submitted proposals before they go for approval.",
    "APPROVER": "Approves or rejects checked proposals, and records their implementation in the LMS.",
    "ADMIN": "Full access: manages users, roles, schemes and settings.",
}
BRANCHES = [("PUN01", "Pune Main", "Maharashtra"), ("NSK01", "Nashik", "Maharashtra"),
            ("IND01", "Indore", "Madhya Pradesh"), ("JAI01", "Jaipur", "Rajasthan"), ("LKO01", "Lucknow", "Uttar Pradesh")]
PRODUCTS = [("CV", "Commercial Vehicle"), ("PV", "Passenger Car"), ("TW", "Two Wheeler"), ("TR", "Tractor"),
            ("UCV", "Used Commercial Vehicle")]
DEFAULT_PASSWORD = os.environ.get("SEED_DEFAULT_PASSWORD", "Lrrms@Demo2026")
USERS = [("admin", "System Administrator", "ADMIN", None, "IT Admin", "E0001"),
         ("maker1", "Priya Sharma", "MAKER", "PUN01", "Collections Officer", "E1001"),
         ("maker2", "Anil Verma", "MAKER", "IND01", "Collections Officer", "E1002"),
         ("checker1", "Rahul Deshpande", "CHECKER", None, "Credit Analyst", "E2001"),
         ("approver1", "Sunita Iyer", "APPROVER", None, "Regional Credit Manager", "E3001")]


def demo_email(username: str) -> str:
    """Login email of a demo user (example.com is reserved, so it never reaches a real mailbox)."""
    return f"{username}@example.com"

SAMPLE_RESCHEDULING = {
    "max_additional_tenure": 24, "interest_rate_mode": "EXISTING", "eligible_components": [],
    "day_count": "PERIODIC_30_360", "rounding": {"emi_unit": "1", "emi_mode": "HALF_UP", "component_unit": "0.01"},
}
SAMPLE_RESTRUCTURING = {
    "max_additional_tenure": 36, "interest_rate_mode": "EXISTING",
    "eligible_components": ["OVERDUE_PRINCIPAL", "OVERDUE_INTEREST"],
    "processing_fee_pct": "0", "day_count": "PERIODIC_30_360",
    "rounding": {"emi_unit": "1", "emi_mode": "HALF_UP", "component_unit": "0.01"},
}

AS_OF = date(2026, 12, 1)
# (lan, cust id, name, mobile, branch, product, reg no, dealer, amount, rate, tenure, disb, due-day, missed EMIs, penal, bounce)
LOANS = [
    ("VFL2400001", "CUST50001", "Ramesh Patil", "9822000001", "PUN01", "CV", "MH12QW4521", "Sai Motors", 900000, "14.50", 48, date(2024, 3, 10), 5, 2, "1450", "1180"),
    ("VFL2400002", "CUST50002", "Sanjay Kulkarni", "9822000002", "PUN01", "PV", "MH12RT8890", "Shree Cars", 650000, "11.75", 60, date(2024, 6, 18), 5, 0, "0", "0"),
    ("VFL2400003", "CUST50003", "Meena Joshi", "9822000003", "NSK01", "TW", "MH15AB7711", "Riddhi Auto", 95000, "18.00", 24, date(2025, 8, 2), 10, 1, "250", "590"),
    ("VFL2400004", "CUST50004", "Imran Shaikh", "9822000004", "IND01", "UCV", "MP09GH3342", "Malwa Trucks", 1200000, "16.00", 48, date(2024, 1, 20), 10, 3, "3200", "1770"),
    ("VFL2400005", "CUST50005", "Harpal Singh", "9822000005", "JAI01", "TR", "RJ14TR0098", "Kisan Tractors", 700000, "13.25", 60, date(2023, 11, 5), 15, 4, "2900", "2360"),
    ("VFL2400006", "CUST50006", "Kavita Yadav", "9822000006", "LKO01", "PV", "UP32KL5520", "Awadh Motors", 550000, "12.50", 48, date(2025, 2, 12), 15, 1, "400", "590"),
    ("VFL2400007", "CUST50007", "Deepak Chauhan", "9822000007", "IND01", "CV", "MP09ZX1209", "Malwa Trucks", 1500000, "15.25", 54, date(2024, 9, 28), 5, 2, "2100", "1180"),
    ("VFL2400008", "CUST50008", "Lakshmi Nair", "9822000008", "JAI01", "TW", "RJ14CD4433", "Pink City Auto", 120000, "19.50", 36, date(2025, 5, 7), 10, 0, "0", "0"),
]


def get_or_create(db, model, where: dict, **create):
    obj = db.scalar(select(model).filter_by(**where))
    if obj:
        return obj, False
    obj = model(**where, **create)
    db.add(obj)
    db.flush()
    return obj, True


def build_loan(row) -> tuple[LoanIn, list[dict]]:
    (lan, cid, name, mob, br, prod, reg, dealer, amt, rate, ten, disb, day, missed, penal, bounce) = row
    amount, rate_d = Decimal(amt), Decimal(rate)
    first_due = add_months(date(disb.year, disb.month, day), 1)
    emi = calculate_emi(amount, rate_d, ten)
    full = generate_schedule(amount, rate_d, ten, first_due, emi=emi)
    fallen_due = [r for r in full.rows if r.due_date <= AS_OF]
    k = len(fallen_due)
    missed_rows = fallen_due[k - missed:] if missed else []
    pos = fallen_due[-1].closing_principal if fallen_due else amount
    future = full.rows[k:]
    od = OverdueIn(overdue_principal=sum((r.principal_component for r in missed_rows), Decimal(0)),
                   overdue_interest=sum((r.interest_component for r in missed_rows), Decimal(0)),
                   penal_interest=Decimal(penal), bounce_charges=Decimal(bounce), other_charges=Decimal(0))
    dpd = (AS_OF - missed_rows[0].due_date).days if missed_rows else 0
    paid = fallen_due[:k - missed] if missed else fallen_due
    loan = LoanIn(
        customer_id=cid, customer_name=name, mobile_number=mob, loan_account_number=lan, branch_code=br,
        product_code=prod, vehicle_registration_number=reg, dealer_name=dealer, disbursement_date=disb,
        original_loan_amount=amount, original_tenure=ten, interest_rate=rate_d, interest_rate_type="FIXED",
        emi_amount=emi, emi_frequency="MONTHLY", first_emi_date=first_due,
        last_emi_due_date=fallen_due[-1].due_date if fallen_due else None,
        next_due_date=future[0].due_date, maturity_date=full.rows[-1].due_date, principal_outstanding=pos,
        current_dpd=dpd, emis_paid=k - missed, emis_pending=len(future),
        last_payment_date=paid[-1].due_date if paid else None, data_as_of_date=AS_OF, overdue=od,
    )
    sched = [{"instalment_no": r.instalment_no, "due_date": r.due_date, "opening_principal": r.opening_principal,
              "emi": r.emi, "principal_component": r.principal_component, "interest_component": r.interest_component,
              "closing_principal": r.closing_principal,
              "status": "PAID" if r in paid else ("DUE" if r in missed_rows else "FUTURE")} for r in full.rows]
    return loan, sched


def main(demo_sims: bool, production: bool = False) -> None:
    db = SessionLocal()
    try:
        perms = {code: get_or_create(db, Permission, {"code": code}, description=desc)[0]
                 for code, desc in PERMISSIONS.items()}
        roles = {}
        for code, (name, plist) in ROLES.items():
            role, created = get_or_create(db, Role, {"code": code}, name=name, branch_restricted=code == "MAKER",
                                          description=ROLE_DESCRIPTIONS.get(code))
            # Permissions are set only when the role is first created, so a re-run never
            # overwrites changes made in Users > Roles. ADMIN always keeps every permission.
            if created or code == "ADMIN":
                role.permissions = [perms[p] for p in plist]
            roles[code] = role
        seed_branches = [] if production else BRANCHES
        branches = {c: get_or_create(db, Branch, {"code": c}, name=n, state=s)[0] for c, n, s in seed_branches}
        for st in sorted({s for _, _, s in seed_branches}):
            get_or_create(db, State, {"name": st})
        # every Indian state / UT, matched ignoring case so a branch's spelling is not duplicated
        db.flush()
        states = db.query(State).all()
        have = {s.name.casefold(): s for s in states}
        codes = {s.code for s in states if s.code}
        for name, code in INDIA_STATES:
            s = have.get(name.casefold())
            if s is None:
                db.add(State(name=name, code=None if code in codes else code))
            elif not s.code and code not in codes:
                s.code = code
            codes.add(code)
        for c, n in PRODUCTS:
            get_or_create(db, Product, {"code": c}, name=n)
        users = {}
        seed_users = USERS[:1] if production else USERS
        for un, fn, rc, bc, desig, emp in seed_users:
            u, created = get_or_create(db, User, {"username": un}, full_name=fn, role_id=roles[rc].id,
                                       branch_id=branches[bc].id if bc and bc in branches else None, designation=desig,
                                       employee_code=emp, password_hash=hash_password(DEFAULT_PASSWORD),
                                       must_change_password=True)
            if not u.email:   # demo users sign in with <username>@example.com
                u.email = demo_email(un)
            users[un] = u
        db.flush()

        seed_schemes = () if production else (
            ("RESCH_SAMPLE", "Sample EMI Rescheduling Scheme", "RESCHEDULING", SAMPLE_RESCHEDULING,
             "SAMPLE configuration for testing - replace with approved policy."),
            ("RESTR_SAMPLE", "Sample Overdue Restructuring Scheme", "RESTRUCTURING", SAMPLE_RESTRUCTURING,
             "SAMPLE configuration for testing - replace with approved policy."),
        )
        for code, name, typ, cfg, desc in seed_schemes:
            s, created = get_or_create(db, SchemeMaster, {"code": code}, name=name, scheme_type=typ, description=desc)
            if created:
                db.add(SchemeVersion(scheme_id=s.id, version_no=1, status="ACTIVE", config=cfg,
                                     change_note="Seeded sample", created_by=users["admin"].id,
                                     activated_by=users["admin"].id, activated_at=datetime.now(timezone.utc)))
        for key, val, desc in (("proposal_footer_note", "Subject to internal approval.", "Footer on borrower proposals"),
                               ("bulk_upload_max_rows", 20000, "Maximum rows per upload file")):
            get_or_create(db, SystemConfiguration, {"key": key}, value=val, description=desc)
        db.flush()

        from app.models import LoanAccount
        for row in (() if production else LOANS):
            if db.scalar(select(LoanAccount).where(LoanAccount.loan_account_number == row[0])):
                continue
            data, sched = build_loan(row)
            loan, _, _ = upsert_loan(db, data, users["admin"], "MANUAL")
            if row[0] in ("VFL2400001", "VFL2400004"):   # two loans carry the actual LMS schedule
                for r in sched:
                    loan.schedule_rows.append(LoanSchedule(**r))
        db.commit()

        if demo_sims:
            from app.models import Simulation
            from app.services.simulations import create_simulation
            if not db.scalar(select(Simulation).limit(1)):
                versions = {v.scheme.scheme_type: v for v in db.scalars(select(SchemeVersion)).all()}
                loans = db.scalars(select(LoanAccount)).all()
                for i, loan in enumerate(loans[:6]):
                    typ = "RESTRUCTURING" if loan.current_dpd > 0 and i % 2 == 0 else "RESCHEDULING"
                    maker = users["maker1"] if loan.branch.code == "PUN01" else users["maker2"]
                    create_simulation(db, SimulationCreate(
                        loan_account_id=loan.id, scheme_version_id=versions[typ].id,
                        params=ProposalParams(tenure_mode="ADDITIONAL_TENURE", additional_tenure=12)),
                        maker, None)
                db.commit()
        print(("Production seed complete. Admin login: admin@example.com" if production else
               "Seed complete. Demo users: " + ", ".join(u[0] for u in USERS)) +
              " | password from SEED_DEFAULT_PASSWORD (must be changed at first login)")
    finally:
        db.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-simulations", action="store_true")
    ap.add_argument("--production", action="store_true",
                    help="Seed roles and one admin without sample branches, schemes, or loans")
    args = ap.parse_args()
    if args.production and args.demo_simulations:
        ap.error("--production cannot be combined with --demo-simulations")
    main(args.demo_simulations, args.production)

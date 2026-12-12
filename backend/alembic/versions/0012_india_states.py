"""Fill the state master with every Indian state and union territory.

Names are in capitals, as the LMS extract spells them; codes are the vehicle registration codes.
A state already present under any spelling (MAHARASHTRA = Maharashtra) is kept as it is and only gets
the code if it has none; a deleted one is restored. Nothing else is changed, so this is safe to re-run.

Revision ID: 0012_india_states
Revises: 0011_admin_role_name
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0012_india_states"
down_revision = "0011_admin_role_name"
branch_labels = None
depends_on = None

INDIA_STATES = [
    # 28 states
    ("ANDHRA PRADESH", "AP"), ("ARUNACHAL PRADESH", "AR"), ("ASSAM", "AS"), ("BIHAR", "BR"),
    ("CHHATTISGARH", "CG"), ("GOA", "GA"), ("GUJARAT", "GJ"), ("HARYANA", "HR"), ("HIMACHAL PRADESH", "HP"),
    ("JHARKHAND", "JH"), ("KARNATAKA", "KA"), ("KERALA", "KL"), ("MADHYA PRADESH", "MP"), ("MAHARASHTRA", "MH"),
    ("MANIPUR", "MN"), ("MEGHALAYA", "ML"), ("MIZORAM", "MZ"), ("NAGALAND", "NL"), ("ODISHA", "OD"),
    ("PUNJAB", "PB"), ("RAJASTHAN", "RJ"), ("SIKKIM", "SK"), ("TAMIL NADU", "TN"), ("TELANGANA", "TS"),
    ("TRIPURA", "TR"), ("UTTAR PRADESH", "UP"), ("UTTARAKHAND", "UK"), ("WEST BENGAL", "WB"),
    # 8 union territories
    ("ANDAMAN AND NICOBAR ISLANDS", "AN"), ("CHANDIGARH", "CH"),
    ("DADRA AND NAGAR HAVELI AND DAMAN AND DIU", "DD"), ("DELHI", "DL"), ("JAMMU AND KASHMIR", "JK"),
    ("LADAKH", "LA"), ("LAKSHADWEEP", "LD"), ("PUDUCHERRY", "PY"),
]


def upgrade() -> None:
    conn = op.get_bind()
    states = sa.table("states", sa.column("id", sa.Integer), sa.column("name", sa.String),
                      sa.column("code", sa.String), sa.column("is_deleted", sa.Boolean))
    rows = conn.execute(sa.select(states.c.id, states.c.name, states.c.code, states.c.is_deleted)).all()
    by_name = {r.name.strip().casefold(): r for r in rows}
    used_codes = {r.code for r in rows if r.code}
    for name, code in INDIA_STATES:
        row = by_name.get(name.casefold())
        if row is None:
            conn.execute(states.insert().values(name=name, code=None if code in used_codes else code, is_deleted=False))
        else:
            values = {}
            if row.is_deleted:
                values["is_deleted"] = False
            if not row.code and code not in used_codes:
                values["code"] = code
            if values:
                conn.execute(states.update().where(states.c.id == row.id).values(**values))
        used_codes.add(code)


def downgrade() -> None:
    pass  # states may be in use by branches and scheme eligibility by now: leave them

"""Merge states that differ only in case or spacing (e.g. 'MAHARASHTRA' and 'Maharashtra').

For each group one spelling is kept: the one already in mixed case if there is one (as typed by
an administrator), otherwise the most used. The other State rows are deleted and every branch
is set to the kept spelling, so all its loans match the same state. Scheme versions are not
changed: eligibility now compares states ignoring case, so their saved lists still match.

Revision ID: 0009_state_dedupe
Revises: 0008_state_master
Create Date: 2026-12-04
"""
from collections import defaultdict

import sqlalchemy as sa
from alembic import op

revision = "0009_state_dedupe"
down_revision = "0008_state_master"
branch_labels = None
depends_on = None


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def upgrade() -> None:
    conn = op.get_bind()
    branch_states = [r[0] for r in conn.execute(sa.text("SELECT state FROM branches WHERE state IS NOT NULL"))]
    usage: dict[str, int] = defaultdict(int)
    for s in branch_states:
        usage[s] += 1

    states = conn.execute(sa.text("SELECT id, name, is_deleted FROM states ORDER BY id")).all()
    groups: dict[str, list] = defaultdict(list)
    for row in states:
        groups[_key(row.name)].append(row)

    canonical: dict[str, str] = {}
    for key, rows in groups.items():
        live = [r for r in rows if not r.is_deleted] or rows
        best = max(live, key=lambda r: (r.name != r.name.upper() and r.name != r.name.lower(),
                                        usage.get(r.name, 0), -r.id))
        name = " ".join(best.name.split())
        canonical[key] = name
        for r in rows:
            if r.id != best.id:
                conn.execute(sa.text("DELETE FROM states WHERE id = :id"), {"id": r.id})
        conn.execute(sa.text("UPDATE states SET name = :n, is_deleted = :d WHERE id = :id"),
                     {"n": name, "d": all(r.is_deleted for r in rows), "id": best.id})

    # States on branches that are not in the master yet are added, then branches use the kept spelling.
    for s in set(branch_states):
        key = _key(s)
        if not key:
            continue
        if key not in canonical:
            canonical[key] = " ".join(s.split())
            conn.execute(sa.text("INSERT INTO states (name) VALUES (:n)"), {"n": canonical[key]})
        if s != canonical[key]:
            conn.execute(sa.text("UPDATE branches SET state = :n WHERE state = :old"),
                         {"n": canonical[key], "old": s})


def downgrade() -> None:
    pass    # merged spellings cannot be restored

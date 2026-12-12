"""Regenerate docs/DATABASE_REFERENCE.md (ER diagrams + per-table reference) from a migrated database.

Read-only: it inspects the schema of DATABASE_URL and writes nothing to the database.

Usage (from backend/, after `alembic upgrade head`):
    python -m scripts.db_reference                 # writes ../docs/DATABASE_REFERENCE.md
    python -m scripts.db_reference --out FILE.md
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from app.core.config import settings  # noqa: E402

DESC = {
    "roles": "Roles (MAKER, CHECKER, APPROVER, ADMIN plus admin-defined roles). `branch_restricted` limits users to their branches.",
    "permissions": "Permission codes (e.g. `loan:read`, `workflow:approve`). Seeded; not created from the UI.",
    "role_permissions": "Many-to-many: which permissions each role holds.",
    "users": "Application users. Sign-in is by `email` (case-insensitive). `branch_id` NULL = head office.",
    "user_branches": "Additional branches a branch-restricted user covers (besides the home `users.branch_id`).",
    "password_reset_tokens": "One-time links for password reset (`purpose`=RESET) and account invitation (`purpose`=INVITE). Only the SHA-256 of the token is stored.",
    "access_requests": "Self-service \"Request access\" submissions awaiting an administrator. `status`: PENDING | APPROVED | REJECTED.",
    "audit_logs": "Append-only audit trail. The trigger `trg_audit_logs_immutable` blocks UPDATE and DELETE.",
    "system_configurations": "Key/value (JSONB) settings editable by administrators.",
    "branches": "Branch master. `is_active`=false keeps history but blocks new loans and users.",
    "states": "State / UT master (all Indian states and UTs are seeded). `branches.state` holds the state name as text, not a foreign key.",
    "products": "Product master (CV, PV, TW, TR, UCV seeded).",
    "borrowers": "Borrower (customer) master, unique by `customer_id`.",
    "loan_accounts": "Loan snapshot as extracted from the LMS (or entered manually). `source`: MANUAL | UPLOAD | LMS. Never written back to the LMS.",
    "loan_overdue_components": "Overdue amount per component (e.g. OVERDUE_PRINCIPAL, OVERDUE_INTEREST, PENAL_INTEREST, BOUNCE_CHARGES, OTHER_CHARGES); one row per loan and component.",
    "loan_schedules": "The actual LMS repayment schedule of a loan. `status`: PAID | DUE | BILLED | FUTURE.",
    "bulk_upload_history": "Each bulk loan / schedule upload: file hash, row counts, per-row validation results. `status`: VALIDATED | PROCESSING | COMPLETED | FAILED.",
    "scheme_master": "Relief schemes. `scheme_type`: RESCHEDULING | RESTRUCTURING.",
    "scheme_versions": "Versioned scheme configuration (JSONB `config`). `status`: DRAFT | ACTIVE | RETIRED; ACTIVE and RETIRED versions are immutable.",
    "scheme_eligibility_rules": "Normalised copy of a version's eligibility rules, for reporting. `rule_type`: PRODUCT | STATE | DPD_MIN | DPD_MAX | COMPONENT.",
    "simulations": "A saved proposal (one loan, one scheme version). Stores `input_snapshot` and `engine_version` so it can be reproduced; revisions link through `parent_simulation_id`.",
    "simulation_parameters": "Key/value parameters a proposal was calculated with (tenure mode, additional months and so on).",
    "simulation_results": "Headline metrics per scenario (`scenario`: EXISTING | PROPOSED), denormalised for MIS; full result in `result_json`.",
    "proposed_repayment_schedules": "Instalment rows of each scenario's schedule.",
    "approval_workflows": "Workflow state of a proposal (1:1 with `simulations`): maker, checker, approver, LMS implementation reference.",
    "approval_history": "Every workflow action (SUBMIT, VERIFY, APPROVE, ...) with its remarks.",
    "borrower_proposals": "Every borrower proposal PDF generated, with its SHA-256. Final (approved) PDFs are also written to `OUTPUT_DIR`.",
    "signed_acceptances": "Borrower-signed proposal scans (PDF/JPG/PNG), stored as files under `UPLOAD_DIR/signed`.",
    "simulation_batches": "A bulk (multi-loan) simulation run. `status`: QUEUED | RUNNING | COMPLETED | FAILED; `scheme_mode`: SINGLE | COMPARE | AUTO.",
    "simulation_batch_items": "One row per loan (and scheme) of a batch. `outcome`: ELIGIBLE | INELIGIBLE | ERROR. `simulation_id` is set once the item is saved as a proposal.",
    "simulation_criteria_presets": "Saved loan-selection criteria for bulk simulation, shared across the organisation.",
}

DOMAINS = [
    ("Users, access and administration",
     ["roles", "permissions", "role_permissions", "users", "user_branches", "branches", "password_reset_tokens",
      "access_requests", "audit_logs", "system_configurations"]),
    ("Loans and masters",
     ["branches", "states", "products", "borrowers", "loan_accounts", "loan_overdue_components", "loan_schedules",
      "bulk_upload_history"]),
    ("Schemes, proposals and workflow",
     ["scheme_master", "scheme_versions", "scheme_eligibility_rules", "loan_accounts", "simulations",
      "simulation_parameters", "simulation_results", "proposed_repayment_schedules", "approval_workflows",
      "approval_history", "borrower_proposals", "signed_acceptances"]),
    ("Bulk simulation",
     ["simulation_batches", "simulation_batch_items", "simulation_criteria_presets", "loan_accounts",
      "scheme_versions", "simulations"]),
]


def read_schema(url: str) -> dict:
    engine = create_engine(url)
    insp = inspect(engine)
    out = {}
    for t in sorted(insp.get_table_names()):
        if t == "alembic_version":
            continue
        out[t] = {
            # compile with the dialect so e.g. TIMESTAMP WITH TIME ZONE is not shown as plain TIMESTAMP
            "columns": [{"name": c["name"], "type": c["type"].compile(dialect=engine.dialect), "nullable": c["nullable"],
                         "default": c.get("default")} for c in insp.get_columns(t)],
            "pk": insp.get_pk_constraint(t)["constrained_columns"],
            "fks": [{"cols": f["constrained_columns"], "ref": f["referred_table"], "refcols": f["referred_columns"],
                     "ondelete": f.get("options", {}).get("ondelete")} for f in insp.get_foreign_keys(t)],
            "indexes": [{"name": i["name"], "cols": i["column_names"], "unique": i["unique"]}
                        for i in insp.get_indexes(t)],
            "uniques": [{"name": u["name"], "cols": u["column_names"]} for u in insp.get_unique_constraints(t)],
            "checks": [{"name": k["name"], "sql": k["sqltext"]} for k in insp.get_check_constraints(t)],
        }
    return out


def short_type(t: str) -> str:
    t = t.upper()
    for k, v in (("NUMERIC", "numeric"), ("VARCHAR", "varchar"), ("BIGINT", "bigint"), ("INTEGER", "int"),
                 ("BOOLEAN", "bool"), ("TIMESTAMP WITH TIME ZONE", "timestamptz"), ("TIMESTAMP", "timestamp"), ("DATE", "date"), ("JSONB", "jsonb"),
                 ("TEXT", "text")):
        if t.startswith(k):
            return v
    return t.lower().split("(")[0]


def er(tables: dict, domain: list[str]) -> str:
    lines, seen = ["```mermaid", "erDiagram"], set()
    for t in domain:
        v = tables.get(t)
        if not v:
            continue
        for f in v["fks"]:
            col = f["cols"][0]
            if f["ref"] not in domain or (f["ref"], t, col) in seen:
                continue
            seen.add((f["ref"], t, col))
            meta = next(c for c in v["columns"] if c["name"] == col)
            unique = any(i["unique"] and i["cols"] == [col] for i in v["indexes"])
            lines.append(f'    {f["ref"]} {"|o" if meta["nullable"] else "||"}--{"o|" if unique else "o{"} {t} : "{col}"')
    for t in domain:
        v = tables.get(t)
        if not v:
            continue
        fkcols = {f["cols"][0] for f in v["fks"]}
        lines.append(f"    {t} {{")
        for c in v["columns"]:
            tags = [x for x, on in (("PK", c["name"] in v["pk"]), ("FK", c["name"] in fkcols),
                                    ("UK", any(i["unique"] and i["cols"] == [c["name"]] for i in v["indexes"])))
                    if on]
            if tags:
                lines.append(f'        {short_type(c["type"])} {c["name"]} {", ".join(tags)}')
        lines.append("    }")
    lines.append("```")
    return "\n".join(lines)


def clean_default(dflt) -> str:
    if not dflt:
        return ""
    if dflt.startswith("nextval("):
        return "auto (sequence)"
    return f"`{re.sub(r'::[a-z ]+$', '', dflt)}`"


def table_md(t: str, v: dict) -> str:
    fkmap = {f["cols"][0]: f for f in v["fks"]}
    uniq = {i["cols"][0] for i in v["indexes"] if i["unique"] and len(i["cols"]) == 1}
    out = [f"### `{t}`", "", DESC.get(t, "_No description yet: add one to DESC in backend/scripts/db_reference.py._"),
           "", "| Column | Type | Null | DB default | Keys |", "|---|---|---|---|---|"]
    for c in v["columns"]:
        keys = []
        if c["name"] in v["pk"]:
            keys.append("PK")
        if c["name"] in fkmap:
            f = fkmap[c["name"]]
            keys.append(f"FK → `{f['ref']}.{f['refcols'][0]}`" + (f" ON DELETE {f['ondelete']}" if f["ondelete"] else ""))
        if c["name"] in uniq:
            keys.append("UNIQUE")
        out.append(f"| `{c['name']}` | {c['type'].lower()} | {'yes' if c['nullable'] else 'no'} | "
                   f"{clean_default(c['default'])} | {'; '.join(keys)} |")
    if v["indexes"]:
        out += ["", "Indexes: " + "; ".join(f"`{i['name']}` ({', '.join(i['cols'])}){' unique' if i['unique'] else ''}"
                                          for i in v["indexes"]) + "."]
    if v["checks"]:
        out += ["", "Checks: " + "; ".join(f"`{k['name']}`: `{k['sql']}`" for k in v["checks"]) + "."]
    multi = [u for u in v["uniques"] if len(u["cols"]) > 1]
    if multi:
        out += ["", "Unique constraints: " + "; ".join(f"`{u['name']}` ({', '.join(u['cols'])})" for u in multi) + "."]
    return "\n".join(out) + "\n"


def main(out_path: str) -> None:
    tables = read_schema(settings.DATABASE_URL)
    with create_engine(settings.DATABASE_URL).connect() as c:
        head = c.execute(text("select version_num from alembic_version")).scalar()
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script_head = ScriptDirectory.from_config(Config(os.path.join(backend_dir, "alembic.ini"))).get_current_head()
    behind = "" if head == script_head else (
        f" The migrations' head is `{script_head}`: if the newer revisions change the schema, upgrade the database "
        "and regenerate.")
    parts = [
        "# Database reference (generated)",
        "",
        f"Generated by `backend/scripts/db_reference.py` from a database at Alembic revision **`{head}`**.{behind} "
        "Do not edit by hand: change the models and migrations, then regenerate. "
        "The narrative (relationships, migrations, seed data) is in [DATABASE.md](DATABASE.md).",
        "",
        "\"DB default\" is the server-side default only. Many NOT NULL columns get their value from the "
        "application (SQLAlchemy model defaults) instead, so an empty default does not mean the column may be omitted "
        "by the app.",
        "",
        "## ER diagrams",
        "",
        "Split by domain for readability. Most tables also have `created_by` / `updated_by` style foreign keys to "
        "`users`; those are drawn only in the first diagram and listed in the table reference below.",
        "",
    ]
    for name, domain in DOMAINS:
        parts += [f"### {name}", "", er(tables, domain), ""]
    missing = sorted(set(tables) - {t for _, d in DOMAINS for t in d})
    if missing:
        parts += [f"Tables not in any diagram yet: {', '.join(missing)}.", ""]
    parts += ["## Tables", "", f"{len(tables)} tables (excluding `alembic_version`).", ""]
    parts += [table_md(t, v) for t, v in tables.items()]
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(parts))
    print(f"Wrote {out_path} ({len(tables)} tables, revision {head})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    default = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           "docs", "DATABASE_REFERENCE.md")
    ap.add_argument("--out", default=default)
    main(ap.parse_args().out)

# Database

PostgreSQL 16, one database (default name `lrrms`), schema `public`, 31 application tables plus
`alembic_version`.

- **ER diagrams and the full per-table reference** (every column, type, nullability, default, PK/FK, index,
  check) are generated from the live schema: [DATABASE_REFERENCE.md](DATABASE_REFERENCE.md).
- This page explains relationships, constraints, migrations and seed data.

## 1. Overview ER diagram

Main entities only. The per-domain diagrams with keys are in [DATABASE_REFERENCE.md](DATABASE_REFERENCE.md#er-diagrams).

```mermaid
erDiagram
    roles ||--o{ users : "has"
    roles }o--o{ permissions : "role_permissions"
    branches |o--o{ users : "home branch"
    users }o--o{ branches : "user_branches"
    branches ||--o{ loan_accounts : ""
    products ||--o{ loan_accounts : ""
    borrowers ||--o{ loan_accounts : ""
    bulk_upload_history |o--o{ loan_accounts : "imported by"
    loan_accounts ||--o{ loan_overdue_components : ""
    loan_accounts ||--o{ loan_schedules : "actual LMS schedule"
    scheme_master ||--o{ scheme_versions : ""
    scheme_versions ||--o{ scheme_eligibility_rules : ""
    loan_accounts ||--o{ simulations : ""
    scheme_versions ||--o{ simulations : ""
    simulations |o--o{ simulations : "revision of"
    simulations ||--o{ simulation_parameters : ""
    simulations ||--o{ simulation_results : "EXISTING / PROPOSED"
    simulations ||--o{ proposed_repayment_schedules : ""
    simulations ||--|| approval_workflows : ""
    approval_workflows ||--o{ approval_history : ""
    simulations ||--o{ borrower_proposals : "PDFs"
    simulations ||--o{ signed_acceptances : "signed scans"
    simulation_batches ||--o{ simulation_batch_items : ""
    simulation_batches |o--o{ simulations : "promoted from"
    simulation_batch_items }o--|| loan_accounts : ""
    users ||--o{ audit_logs : "actor"
    users ||--o{ password_reset_tokens : ""
    users |o--o{ access_requests : "decided by"
```

## 2. Tables by domain

| Domain | Tables |
|---|---|
| Access & administration | `users`, `roles`, `permissions`, `role_permissions`, `user_branches`, `password_reset_tokens`, `access_requests`, `audit_logs`, `system_configurations` |
| Masters | `branches`, `states`, `products`, `borrowers` |
| Loans | `loan_accounts`, `loan_overdue_components`, `loan_schedules`, `bulk_upload_history` |
| Schemes | `scheme_master`, `scheme_versions`, `scheme_eligibility_rules` |
| Proposals & workflow | `simulations`, `simulation_parameters`, `simulation_results`, `proposed_repayment_schedules`, `approval_workflows`, `approval_history`, `borrower_proposals`, `signed_acceptances` |
| Bulk simulation | `simulation_batches`, `simulation_batch_items`, `simulation_criteria_presets` |

## 3. Relationships and constraints

**Keys.** Every table has a surrogate `id` (INTEGER for masters and users, BIGINT for high-volume tables)
except the two join tables, `role_permissions` and `user_branches`, which use composite primary keys.

**Natural unique keys.**

| Table | Unique on |
|---|---|
| `users` | `username`, `email` (stored lower-case; sign-in is by email), `employee_code` |
| `roles`, `permissions`, `branches`, `products`, `scheme_master` | `code` |
| `states` | `name`, `code` |
| `borrowers` | `customer_id` |
| `loan_accounts` | `loan_account_number` among active (`is_deleted = false`) loans |
| `loan_overdue_components` | (`loan_account_id`, `component_code`) |
| `loan_schedules` | (`loan_account_id`, `instalment_no`) |
| `scheme_versions` | (`scheme_id`, `version_no`) |
| `simulations` | `simulation_ref` (e.g. `SIM-20261211-00001`) |
| `simulation_parameters` | (`simulation_id`, `param_key`) |
| `simulation_results` | (`simulation_id`, `scenario`) |
| `proposed_repayment_schedules` | (`simulation_id`, `scenario`, `instalment_no`) |
| `approval_workflows` | `simulation_id` (1:1 with simulations) |
| `simulation_batches` | `batch_ref` |
| `password_reset_tokens` | `token_hash` |
| `system_configurations` | `key` |

**Check constraints** on `loan_accounts`: `emi_amount > 0`, `principal_outstanding >= 0`, `interest_rate >= 0`,
`current_dpd >= 0`; on `loan_overdue_components`: `amount >= 0`.

**Cascading deletes** (`ON DELETE CASCADE`) only where the child is meaningless without the parent:
loan → overdue components and schedules; simulation → parameters, results, proposed schedules, workflow;
workflow → history; batch → items; scheme version → eligibility rules; user → reset tokens and branch links;
role/permission → role_permissions. Everything else is `NO ACTION`, so deleting a referenced row fails.

**Soft delete.** Business records are not physically deleted: `is_deleted` on `users`, `branches`, `states`,
`products`, `borrowers`, `loan_accounts`, `scheme_master`, `simulations`, `simulation_criteria_presets`.
Branches also have `is_active` (inactive = keeps history, no new loans or users).

**Append-only audit.** The PostgreSQL function `lrrms_audit_immutable()` and trigger
`trg_audit_logs_immutable` (BEFORE UPDATE OR DELETE on `audit_logs`) raise an error on any change, so even a
DBA statement fails. To archive old audit rows you must drop the trigger deliberately, which is itself a
reviewable change.

**Data types.** Money `NUMERIC(18,2)`, rates `NUMERIC(9,4)`, EMI counts `NUMERIC(10,2)`. All timestamps are
`TIMESTAMP WITH TIME ZONE` (the application writes UTC; `psql` displays them in the session time zone). Flexible structures are `JSONB`: `scheme_versions.config`,
`simulations.input_snapshot`, `simulation_results.result_json`, `audit_logs.old_values/new_values`,
`bulk_upload_history.row_results`, batch `criteria/params/loan_ids`.

**Status values** are plain `VARCHAR` (no DB enum); the allowed values are enforced in the application and
listed per table in [DATABASE_REFERENCE.md](DATABASE_REFERENCE.md#tables).

**Files referenced from the DB.** `borrower_proposals.file_path` and `signed_acceptances.file_path` point to
files on the `storage` volume. A DB backup without that volume is incomplete (see [RUNBOOK.md](RUNBOOK.md#4-backup-and-restore)).

## 4. Migrations

Alembic, in `backend/alembic/versions/`. The URL comes from `DATABASE_URL` (via `app.core.config`), not from
`alembic.ini`.

| Revision | Change |
|---|---|
| 0001_initial | Baseline. Runs `Base.metadata.create_all()` from the **current** models, plus the audit trigger |
| 0002_role_management | `roles.description`, `roles.branch_restricted` |
| 0003_segregation_override | Permission `workflow:override_segregation` |
| 0004_loan_lms_fields | Extra LMS fields on `loan_accounts` (spoke branch, manufacturer, NPA, ...) |
| 0005_emi_counts_decimal | `emis_paid`, `emis_balance` to NUMERIC(10,2) |
| 0006_loan_ptc_flag | `loan_accounts.ptc_flag` |
| 0007_loan_delete_permission | Permission `loan:delete` |
| 0008_state_master | `states` table |
| 0009_state_dedupe | Merges duplicate state spellings (data; no downgrade) |
| 0010_signed_acceptance | `signed_acceptances` table |
| 0011_admin_role_name | Renames the ADMIN role to "Admin" (data) |
| 0012_india_states | Seeds all Indian states / UTs (data; no downgrade) |
| 0013_dashboard_indexes | Index `ix_sim_created_at` |
| 0014_user_email_login | Lower-cases emails, unique index `ix_users_email` (fails if two users share an email) |
| 0015_simulation_batches | Bulk simulation tables, `simulations.batch_id`, permission `simulation:bulk` |
| 0016_password_reset | `password_reset_tokens`, `users.tokens_valid_after` |
| 0017_access_requests | `access_requests`, `users.activation_pending`, `password_reset_tokens.purpose` |
| 0018_user_branches | `user_branches` |
| 0019_proposal_pdf_head_office | Permission description change (data) |
| 0020_branch_active | `branches.is_active` |
| 0021_role_descriptions | Fills empty role descriptions (data) |
| 0022_security_query_indexes | Indexes for authentication and audit lookups |
| 0023_loan_nach_flag | Renames `loan_accounts.ptc_flag` to `nach_flag` and carries saved bulk selection criteria forward |
| 0027_nach_end_date | Adds optional `loan_accounts.nach_end_date` for the NACH mandate end date |
| 0024_active_login_session | Adds the active session ID and expiry to `users` |
| 0025_fresh_loan_after_delete | Restricts loan number uniqueness to active loans so a deleted number can start a fresh record |

**How migrations run.**

- **Docker:** automatically. `backend/entrypoint.sh` runs `alembic upgrade head` on every backend container
  start, before Gunicorn. If a migration fails, the container exits and Docker restarts it (loop); check
  `docker compose logs backend`.
- **Manually:** `docker compose exec backend alembic upgrade head` (or `alembic current`, `alembic history`).
- **Locally:** `cd backend && alembic upgrade head` with `DATABASE_URL` in `backend/.env`.
- **New migration:** change the model, then `alembic revision --autogenerate -m "describe change"`, review the
  generated file, and make it idempotent (check before adding a column, table or index; see below).
- **Downgrade:** `alembic downgrade <revision>`. Prefer restoring a backup; several data migrations cannot be
  undone (0009, 0012) and the downgrade of 0021 fails (see [KNOWN_ISSUES.md](KNOWN_ISSUES.md)).

> **Important: fresh databases.** Because 0001 builds the baseline from the *current* models, a brand-new
> database already has every column, table and index when 0002–0021 run. Every later migration must
> therefore check before creating anything (or use `if_not_exists=True`). 0013 and 0014 did not, which broke
> fresh installs until 2026-12-11 ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #1). Keep to this rule in new migrations.

## 5. Seed data (required on first deploy)

`backend/scripts/seed.py` is **idempotent** (it only inserts what is missing and never overwrites
permissions an admin changed). Run it once on a new database. Without it there are no roles, permissions or
users, and nobody can sign in.

Docker: set `SEED_ON_START=true` (and `SEED_ARGS=` empty in production) for the first start, then set it
back to `false`. Manually: `docker compose exec backend python -m scripts.seed`.

| Data | Rows | Needed in production? |
|---|---|---|
| Permissions | 19 codes (`loan:read` … `audit:view`) | **Yes** |
| Roles with permissions | MAKER (branch-restricted), CHECKER, APPROVER, ADMIN (all permissions) | **Yes** |
| States | All Indian states and UTs | **Yes** |
| System configuration | `proposal_footer_note`, `bulk_upload_max_rows` | **Yes** (edit values) |
| Admin user | `admin@example.com`, password `SEED_DEFAULT_PASSWORD`, must change at first login | **Yes**, then change its email to a real mailbox |
| Branches | 5 sample branches (PUN01, NSK01, IND01, JAI01, LKO01) | No: replace with real branches (**Settings → Branches**, bulk upload available) |
| Products | CV, PV, TW, TR, UCV | Review: keep or edit to match the LMS product codes |
| Demo users | maker1, maker2, checker1, approver1 (`@example.com`) | **No**: deactivate or delete after first start |
| SAMPLE schemes | `RESCH_SAMPLE`, `RESTR_SAMPLE` (placeholder values, not policy) | **No**: disable; create approved schemes |
| Sample loans | 8 loans `VFL2400001`–`VFL2400008` with overdues; 2 with actual schedules | **No**: delete (soft delete) |
| Demo simulations | 6 proposals (only with `--demo-simulations`) | **No**: do not pass this flag in production |

The seed has no "production only" mode yet, so the cleanup above is manual (tracked in
[KNOWN_ISSUES.md](KNOWN_ISSUES.md)).

## 6. Regenerating the reference

After any migration, on a database at `head`:

```bash
cd backend
python -m scripts.db_reference        # rewrites docs/DATABASE_REFERENCE.md (read-only on the DB)
```

Commit the regenerated file with the migration.

## 7. Size observed

The development database (713 loans, ~32,500 schedule rows, 153 proposals, ~6,800 audit rows) is **31 MB**;
a compressed `pg_dump` of a similar dataset is about 2 MB. Sizing guidance: [INFRASTRUCTURE.md](INFRASTRUCTURE.md).

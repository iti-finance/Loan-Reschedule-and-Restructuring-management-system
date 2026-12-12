# Known issues and technical debt

Status as of 2026-12-11. Severity: **Blocker** = stops or breaks a production deployment;
**High** = wrong behaviour or data-loss risk in production; **Medium** = operational risk or friction;
**Low** = cosmetic or future.

| # | Issue | Severity | Workaround | Planned fix |
|---|---|---|---|---|
| 1 | ~~Migrations fail on an **empty** database~~ | **Fixed 2026-12-11** | – | 0013 and 0014 now use `if_not_exists` |
| 2 | ~~Backend sees every user as Nginx's IP~~ | **Fixed 2026-12-11** | – | Compose trusts the proxy; Nginx overwrites `X-Forwarded-For`. Extra step if a load balancer is in front (see details) |
| 3 | ~~Non-JSON `CORS_ORIGINS` crashes the backend~~ | **Fixed 2026-12-11** | – | JSON array, single URL or comma-separated list all accepted |
| 4 | In-process jobs cannot resume after a restart | Medium | Re-run the failed job | Startup marks abandoned jobs failed; durable queue remains a future improvement |
| 5 | Backups remain on the same host until copied out | High | Copy both database and storage archives off-server | Configure an encrypted off-site backup target |
| 6 | Backup hour and server dates are in UTC | Medium | Set `BACKUP_HOUR` in UTC | Set `TZ` in compose |
| 7 | Production seed mode | Fixed | Use `SEED_ARGS=--production` | Creates one admin without demo loans or schemes |
| 8 | Migrations run on every container start | Medium | Run a single backend replica | Separate migration job |
| 9 | Core auth and DB pool settings passed through Compose | Fixed | Configure the variables in `.env` | Explicit Compose environment mapping |
| 10 | Docker log growth | Fixed | Docker rotates JSON logs | 20 MB per file, 5 files per service |
| 11 | No CI/CD, no version control in the handed-over copy | Medium | Manual build and deploy | Git + pipeline |
| 12 | Downgrade of 0021 fails; 0009/0012 irreversible | Low | Roll back by restoring a backup | Fix 0021 downgrade |
| 13 | API tests run on SQLite only | Low | Manual migration test | PostgreSQL job in CI |
| 14 | `frontend/.env.example` proxy port is wrong | Low | Use 8070 | Fix the example |
| 15 | Large single JS bundle (~1.5 MB) | Low | gzip is on | Route-level code splitting |
| 16 | Business rules still to confirm | n/a | SAMPLE schemes for testing only | See ASSUMPTIONS.md |
| 17 | `ruff check .` reports 49 style findings in older code | Low | Lint only changed files in CI | Clean up, then lint everything |

## Details

### 1. Migrations fail on an empty database (fixed 2026-12-11)
**Fixed:** both `op.create_index` calls now pass `if_not_exists=True` (rendered SQL checked:
`CREATE INDEX IF NOT EXISTS …`). Still worth confirming once with `alembic upgrade head` on an empty PostgreSQL 16
database, which could not be run in the development environment. Original analysis:

`0001_initial` builds the schema with `Base.metadata.create_all()` from the **current** models, which already
declare the indexes `ix_sim_created_at` and `ix_users_email`. Later migrations check before creating
anything, except `0013_dashboard_indexes` and `0014_user_email_login`, which call `op.create_index`
unconditionally. On a fresh PostgreSQL database, `alembic upgrade head` therefore stops with
`relation "ix_sim_created_at" already exists`; `entrypoint.sh` exits and the backend container restart-loops.
Verified by rendering the baseline DDL (it contains both `CREATE INDEX` statements). Existing databases are
not affected, because they were created before those indexes were added to the models.

Fix (two lines): pass `if_not_exists=True` to both `op.create_index(...)` calls (supported by Alembic 1.14 on
PostgreSQL), or check `sa.inspect(bind).get_indexes(...)` first, as the other migrations do. Then test
`alembic upgrade head` on an empty PostgreSQL 16 database.

### 2. Client IP behind Nginx (fixed 2026-12-11)
**Fixed:** `docker-compose.yml` sets `FORWARDED_ALLOW_IPS: "*"` on the backend, and `frontend/nginx.conf` sends
`X-Forwarded-For $remote_addr` (overwriting anything the client sent). **If a corporate load balancer sits in
front of Nginx**, also add `set_real_ip_from <LB address>; real_ip_header X-Forwarded-For;` to the Nginx
`server` block, otherwise every user appears as the load balancer. After deploying, check in the audit log that
sign-ins show users' own addresses. Original analysis:

Gunicorn/Uvicorn trust `X-Forwarded-For` only from `127.0.0.1` by default (`FORWARDED_ALLOW_IPS`), but Nginx
runs in another container. The backend therefore records Nginx's container IP for every request. Effects:
- the per-IP sign-in limit is shared by **all** users: 20 failed sign-ins by anyone within 15 minutes block
  everyone (HTTP 429);
- the access-request limit (5 per IP per hour) applies to the whole organisation;
- audit-log IP addresses are useless for investigations.

Fix: add `FORWARDED_ALLOW_IPS: "*"` to the backend's `environment` in `docker-compose.yml` (safe because only
Nginx can reach the backend on the internal network). Then make sure the header cannot be spoofed: if Nginx
is the edge, change `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` to
`proxy_set_header X-Forwarded-For $remote_addr;` in `frontend/nginx.conf`; if a corporate load balancer is in
front, use Nginx's `real_ip` module (`set_real_ip_from <LB address>; real_ip_header X-Forwarded-For;`) and pass
`$remote_addr`. Verify in the audit log that sign-ins show users' real addresses.

### 3. `CORS_ORIGINS` format (fixed 2026-12-11)
**Fixed:** the field is annotated `NoDecode` and the validator accepts a JSON array, a single URL or a
comma-separated list (covered by `tests/api/test_proposal_search.py::test_cors_origins_formats`). Original
analysis:

pydantic-settings parses list settings from the environment as JSON before the app's own comma-splitting
validator runs. `CORS_ORIGINS=http://lrrms.intranet.local` (root `.env.example`) and the compose default
`http://localhost` stop the backend at start-up with `SettingsError: error parsing value for field
"CORS_ORIGINS"`. Verified. Workaround: `CORS_ORIGINS=["https://host1","https://host2"]`. Fix: annotate the field
with `NoDecode` (pydantic-settings ≥ 2.7) so the existing validator handles plain and comma-separated values,
and correct `.env.example` and the compose default.

### 4. Background jobs are in-process (High)
Bulk loan/schedule import, bulk simulation and emails run as FastAPI `BackgroundTasks` inside the Gunicorn
worker. A restart, deploy or crash during a job leaves the record in
`PROCESSING` / `RUNNING` permanently and drops queued emails. `run_batch` can resume from `processed_loans`, but
nothing calls it after a restart. Workaround and clean-up SQL: [RUNBOOK.md](RUNBOOK.md#66-a-bulk-simulation-stays-running-or-an-upload-stays-processing-forever).
Fix: a startup sweep that resumes or fails stale jobs; longer term a worker with a queue (RQ/Celery + Redis).

### 5. Files are not backed up (High)
The `backup` service dumps only PostgreSQL. Signed acceptance scans and final proposal PDFs on the `storage`
volume are not backed up. Workaround: daily `tar` of `lrrms_storage` ([RUNBOOK.md](RUNBOOK.md#4-backup-and-restore)).

### 6. Time zone (Medium)
Containers run in UTC (no `TZ`). `BACKUP_HOUR=1` means 06:30 IST, during office hours. The backend's
`date.today()` (e.g. bulk simulation "today", future-date checks on signed acceptances) uses UTC, so between
00:00 and 05:30 IST it is still the previous day. Workaround: set `BACKUP_HOUR` in UTC. Fix: set
`TZ: Asia/Kolkata` on `backend` and `backup` (the backend image may also need the `tzdata` package; verify),
or make date logic explicitly use IST.

### 7. Seed has no production mode (Medium)
`scripts/seed.py` always creates demo users, 5 sample branches, 8 sample loans and the SAMPLE schemes along
with the required roles and permissions. Clean-up after first start is manual
([DATABASE.md](DATABASE.md#5-seed-data-required-on-first-deploy)). Also, the default demo password is public
in the repo, so always override `SEED_DEFAULT_PASSWORD`.

### 8. Migrations run on every start (Medium)
`entrypoint.sh` runs `alembic upgrade head` before Gunicorn. With more than one backend replica, they would
race. Keep one replica until migrations run as a separate one-off job.

### 9. Settings not reachable in Docker (Medium)
`docker-compose.yml` passes only some variables to the backend, so `LOG_LEVEL`, DB pool sizes, password
policy, upload and batch limits and the login rate-limit values always use defaults in Docker
([ENVIRONMENT.md](ENVIRONMENT.md#3-backend-settings-not-passed-by-compose-defaults-apply-in-docker)). Fix: add an
`env_file: .env` to the backend service, or list them.

### 10. No log rotation (Medium)
Docker's default log driver keeps container logs forever. Configure `max-size`/`max-file`
([RUNBOOK.md](RUNBOOK.md#1-logs)).

### 11. No CI/CD or version control (Medium)
The handed-over working folder is not a Git repository and there is no pipeline. Builds happen on the server.
See [DEPLOYMENT.md](../DEPLOYMENT.md#3-cicd).

### 12. Rollback limits (Low)
`0021_role_descriptions.downgrade()` sets `roles.description` to NULL, but the column is NOT NULL, so it fails.
`0009` and `0012` have no downgrade by design. Roll back schema changes by restoring a backup.

### 13. Tests do not cover PostgreSQL or migrations (Low)
API tests use SQLite with `create_all()`. Issue #1 would have been caught by a migration test against PostgreSQL.

### 14. Wrong dev proxy port in `frontend/.env.example` (Low)
It sets `VITE_PROXY_TARGET=http://localhost:8000`, but the documented local backend runs on 8070
(`vite.config.ts` default). Copying the example breaks the dev proxy. Docker builds are not affected.

### 15. Bundle size (Low)
The SPA ships as one ~1.5 MB JS file (`chunkSizeWarningLimit` raised). Fine on the LAN; consider code
splitting if branches have slow links.

### 16. Open business questions
Eligible components, rates after restructuring, approval matrix, retention period and others are listed in
[ASSUMPTIONS.md](ASSUMPTIONS.md) §C. The seeded schemes are placeholders, not policy.

### 17. Lint debt (Low)
`ruff check .` in `backend/` reports 49 findings (unused imports, `lambda` assignments, `; continue` on one
line, ambiguous `l`), all in code that predates the handover; none are bugs. Until they are cleaned up, a CI
lint gate should check only changed files, or the clean-up should land first (`ruff check . --fix` handles 5).

## Documentation fixes made during handover
- `ARCHITECTURE.md` stated a 30-minute token expiry; the code and compose default is 60 minutes.
- `README.md` was reorganised; the development-only Windows instructions are kept under "Local development".

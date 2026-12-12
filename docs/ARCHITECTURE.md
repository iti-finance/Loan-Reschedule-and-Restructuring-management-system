# Tech stack and architecture

## 1. Summary

LRMS is a **modular monolith**: one stateless Python API, one single-page React app served by Nginx, and
one PostgreSQL database. There is **no cache, no message queue and no separate worker**. Long-running jobs
(bulk loan import, bulk simulation, outgoing email) run as in-process background tasks inside the API
worker that received the request.

Everything runs as four Docker containers defined in [`docker-compose.yml`](../docker-compose.yml) on one
host. Only the Nginx container publishes a port.

## 2. Tech stack

Versions are the ones pinned in `backend/requirements.txt`, `frontend/package-lock.json` and the Dockerfiles.

| Layer | Technology | Version |
|---|---|---|
| Runtime (API) | Python | 3.12 (`python:3.12-slim`); **must be 3.12**, the pins do not install on newer versions |
| Web framework | FastAPI / Starlette | 0.115.6 |
| App server | Gunicorn with Uvicorn workers | gunicorn 23.0.0, uvicorn 0.34.0 |
| Validation / settings | Pydantic, pydantic-settings | 2.10.4 / 2.7.1 |
| ORM / migrations | SQLAlchemy, Alembic | 2.0.36 / 1.14.0 |
| DB driver | psycopg2-binary | 2.9.10 |
| Auth | PyJWT (HS256), bcrypt | 2.10.1 / 4.2.1 |
| Documents | reportlab (PDF), openpyxl (Excel) | 4.2.5 / 3.1.5 |
| Calculation engine | Pure Python `Decimal` (`backend/app/engine`), no framework imports | engine version reported by `/api/v1/health` |
| Database | PostgreSQL | 16 (`postgres:16-alpine`) |
| Frontend | React, TypeScript | 18.3.1 / 5.6.3 |
| UI | MUI (Material UI), Emotion, Recharts | 6.5.0 / 11.14.0 / 2.15.4 |
| Frontend libs | React Router, React Hook Form, Axios | 6.30.6 / 7.92.0 / 1.22.0 |
| Build tool / tests | Vite, Vitest | 6.4.6 / 2.1.9 |
| Build runtime (frontend) | Node.js | 22 (`node:22-alpine`, build stage only) |
| Web server / reverse proxy | Nginx | 1.27 (`nginx:1.27-alpine`) |
| Orchestration | Docker Engine 24+ with the Compose plugin | |

## 3. Components

| Component | Container | What it does | Port |
|---|---|---|---|
| **Frontend / reverse proxy** | `frontend` (Nginx) | Serves the built SPA from `/usr/share/nginx/html`; proxies `/api/` to the backend; adds security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy); gzip; 12 MB request body limit | 80 in the container, published as `HTTP_PORT` (default 80) |
| **Backend API** | `backend` (Gunicorn + Uvicorn workers) | REST API under `/api/v1`: auth, RBAC, loans, uploads, schemes, simulations, workflow, bulk simulation, reports, documents, settings. Runs `alembic upgrade head` (and optionally the seed) on every start | 8000 (internal only) |
| **In-process background tasks** | inside `backend` | FastAPI `BackgroundTasks`, run after the response by the same worker: bulk loan/schedule import (`services/uploads.process_upload`), bulk simulation (`services/batch_simulations.run_batch`), invitation/reset emails (`services/account_links.send_quietly`) | n/a |
| **Database** | `db` (PostgreSQL 16) | All application data. The audit table is append-only through a trigger | 5432 (internal only) |
| **Backup** | `backup` (postgres:16-alpine) | Loops forever; once a day at `BACKUP_HOUR` runs `pg_dump --format=custom` to `./backups`, writes a `.sha256`, deletes dumps older than `BACKUP_RETENTION_DAYS` | none |
| **File storage** | Docker volume `storage` → `/app/storage` | `uploads/signed/`: borrower-signed proposal scans; `outputs/`: final (approved) proposal PDFs | n/a |
| **Branding** | bind mount `./branding` → `/app/branding` (read-only) | Optional `logo.png` printed on proposal PDFs (`COMPANY_LOGO_PATH`) | n/a |

## 4. Architecture diagram

```mermaid
flowchart LR
    user["Employee browser<br/>(React SPA)"]
    lb["Corporate load balancer / TLS<br/>(optional, not in repo)"]
    smtp["SMTP relay<br/>(optional)"]

    subgraph host["Docker host (one server)"]
        subgraph net["Compose network: internal"]
            fe["frontend<br/>Nginx 1.27<br/>static SPA + /api proxy"]
            be["backend<br/>Gunicorn + Uvicorn workers<br/>FastAPI app, engine,<br/>background tasks"]
            db[("db<br/>PostgreSQL 16")]
            bk["backup<br/>daily pg_dump"]
        end
        vol1[("volume pgdata")]
        vol2[("volume storage<br/>uploads/ outputs/")]
        dir1[["./backups"]]
        dir2[["./branding (ro)"]]
    end

    user -- "HTTPS" --> lb
    lb -- "HTTP :HTTP_PORT" --> fe
    user -. "HTTP :HTTP_PORT (if no LB)" .-> fe
    fe -- "HTTP /api/* → backend:8000" --> be
    be -- "SQL, psycopg2 pool → db:5432" --> db
    bk -- "pg_dump → db:5432" --> db
    db --- vol1
    be --- vol2
    be --- dir2
    bk --- dir1
    be -- "SMTP :587 STARTTLS<br/>(reset / invite emails)" --> smtp
```

## 5. How the components communicate

| From → To | Protocol | Details |
|---|---|---|
| Browser → Nginx | HTTP (HTTPS when TLS is added) | Static files from `/`; API calls to the same origin under `/api/v1` (`VITE_API_BASE_URL`, baked in at build time), so the browser never needs CORS in the Docker setup |
| Nginx → backend | HTTP/1.1 keep-alive, `proxy_read_timeout 180s` | Upstream `backend:8000`. Sends `X-Forwarded-For` (set to the client address, overwriting any value the client sent), `X-Real-IP`, `X-Forwarded-Proto`; the backend trusts them (`FORWARDED_ALLOW_IPS=*`), so audit logs and sign-in limits see users' own IPs |
| Backend → PostgreSQL | PostgreSQL wire protocol via psycopg2 | SQLAlchemy pool per worker process: `DB_POOL_SIZE` 10 + `DB_MAX_OVERFLOW` 20, `pool_pre_ping`, recycle 1800 s. One session (transaction) per request: commit on success, rollback on error |
| Backend → SMTP | SMTP with STARTTLS (port 587 by default) | Only if `SMTP_HOST` is set. Used for password reset, account invitations and access-request decisions |
| Backend → file system | Local files on the `storage` volume | Signed acceptances and final proposal PDFs; the DB stores the path and SHA-256 |
| Backup → PostgreSQL | `pg_dump` over the internal network | Credentials from the same `.env` |

Authentication is a bearer JWT in the `Authorization` header (no cookies, no server-side session store), so
any backend worker or replica can serve any request.

## 6. Backend layout

```
backend/
  app/
    main.py          app factory, CORS, request-ID/security-header/logging middleware, router registration, /health
    core/            config (env), database (pool/session), security (bcrypt/JWT), logging (JSON), exceptions
    api/deps.py      authentication, permission checks, branch scope
    api/v1/          routers: auth, admin, loans (+uploads), schemes, simulations, batches,
                     reports (+dashboard), schedules (repayment-schedules), settings (masters)
    services/        business logic, no HTTP concerns: loans, uploads, simulations, workflow,
                     batch_simulations, documents (PDF), reports, schedule_downloads, audit, mailer, account_links
    engine/          financial engine (pure Decimal): core, scenarios, policy, comparison, explanation, simulate
    models/          SQLAlchemy models, one file per domain
    schemas/         Pydantic request/response models and validation
  alembic/           migrations (0001 … 0021)
  scripts/seed.py    reference data, demo users, SAMPLE schemes, sample loans
  scripts/db_reference.py   regenerates docs/DATABASE_REFERENCE.md
  tests/engine       engine unit tests (no DB)
  tests/api          end-to-end API tests (SQLite)
```

## 7. Frontend layout

```
frontend/
  src/main.tsx, App.tsx      routing, theme, auth provider
  src/api/client.ts          Axios instance: base URL, bearer token from sessionStorage, 401 → sign-in
  src/auth/AuthContext.tsx   current user, permissions, sliding token refresh (/auth/refresh)
  src/pages/                 one component per screen (Loans, Simulator, Simulations, Bulk*, Reports, Users, ...)
  src/components/            shared UI, dashboard tiles, bulk-simulation wizard steps
  src/utils/                 formatting (Indian number grouping), helpers
  nginx.conf                 production web server / reverse proxy config
  Dockerfile                 build with Node 22, serve with Nginx 1.27
```

The frontend never calculates financial figures: every number comes from the backend engine, and the UI
only formats it.

## 8. Key design decisions

- **The application never changes the live loan account.** Loans are a snapshot imported from the LMS;
  "implementation" only records the LMS reference number.
- **Reproducibility.** Each proposal stores its `input_snapshot`, scheme version and `engine_version`.
- **Immutability.** Active/retired scheme versions, approved/rejected proposals and the audit log cannot be
  changed; changes create new versions or revisions.
- **Configuration over code.** Scheme rules are JSONB configuration on `scheme_versions`.
- **Money** is `NUMERIC(18,2)` and rates `NUMERIC(9,4)` in the DB, `Decimal` in Python, decimal strings in JSON.

## 9. Workflow state machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT : save proposal
    DRAFT --> SUBMITTED : SUBMIT (maker)
    SUBMITTED --> DRAFT : WITHDRAW (maker, before verification)
    SUBMITTED --> UNDER_REVIEW : VERIFY (checker ≠ maker)
    SUBMITTED --> DRAFT : RETURN (checker, remarks)
    UNDER_REVIEW --> DRAFT : RETURN (checker, remarks)
    UNDER_REVIEW --> APPROVED : APPROVE (approver ≠ maker ≠ checker)
    UNDER_REVIEW --> REJECTED : REJECT (approver, remarks)
    APPROVED --> COMMUNICATED : COMMUNICATE (maker)
    COMMUNICATED --> IMPLEMENTED : IMPLEMENT (LMS reference)
    REJECTED --> [*]
    IMPLEMENTED --> [*]
```

- Submission is blocked when a scheme policy violation has severity `ERROR`.
- Approval is blocked above the scheme's approval authority limit.
- `START_REVIEW` (SUBMITTED → UNDER_REVIEW without verifying) is still accepted by the API but not offered in the UI.
- A scheme can set `review_sla_hours`; overdue proposals are flagged, nothing is blocked.
- An administrator (permission `workflow:override_segregation`) may act in several roles on one proposal;
  each such step is flagged `segregation_override` in the audit trail.

## 10. Scaling and future work

- Scale up today with more Gunicorn workers (`WEB_CONCURRENCY`). Each worker has its own DB pool, so keep
  `WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW)` below PostgreSQL's `max_connections` (default 100).
- Running more than one backend **replica** needs two changes first: migrations must run once (not on every
  container start), and background jobs must move to a real queue. See [KNOWN_ISSUES.md](KNOWN_ISSUES.md).
- Planned integration points: an LMS `LoanSource` adapter calling `services/loans.upsert_loan(..., source="LMS")`;
  an LMS hand-off on the `IMPLEMENT` transition in `services/workflow.py`; SMS/WhatsApp hooks on `COMMUNICATED`.

Related: [SECURITY.md](SECURITY.md) (security controls), [APPLICATION_FLOW.md](APPLICATION_FLOW.md),
[DATABASE.md](DATABASE.md), [CALCULATION_METHODOLOGY.md](CALCULATION_METHODOLOGY.md).

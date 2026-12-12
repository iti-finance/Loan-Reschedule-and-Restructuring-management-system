# LRMS – Loan Restructuring Management System

LRMS is an internal web application for a vehicle-finance NBFC. Employees use it to:

- simulate **rescheduling**, which changes the EMI or tenure without capitalising overdues
- simulate **restructuring**, which capitalises policy-eligible overdues into principal
- compare both schemes against the existing loan, for one loan or thousands at once (bulk simulation)
- explain the impact to the borrower in plain language and produce a proposal PDF
- take each proposal through a maker → checker → approver workflow, with a full audit trail

The application **never modifies the live loan account**. Loans are imported from the LMS (CSV/Excel), and
implementation in the LMS is a separate step whose reference is recorded in LRMS.

| Layer | Stack |
|---|---|
| Frontend | React 18, TypeScript 5.6, Vite 6, MUI 6, Recharts, served by Nginx 1.27 |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Gunicorn + Uvicorn |
| Calculation engine | Pure Python `Decimal` (`backend/app/engine`), independently unit-tested |
| Database | PostgreSQL 16 |
| Deployment | Docker Compose on one internal server; no public-cloud dependency |

## Documentation

**Deploying or operating LRMS?** Read [DEPLOYMENT.md](DEPLOYMENT.md) and
[docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) first. All handover documents are listed in
[docs/README.md](docs/README.md): architecture, application flow, database, environment, infrastructure, API,
integrations, runbook, security, testing, contacts.

## Prerequisites

| For | You need |
|---|---|
| Running with Docker (UAT / production) | Linux server, Docker Engine 24+ with the Compose plugin; access to Docker Hub, PyPI, npm (or internal mirrors) to build images |
| Local development | Python **3.12** (the pinned packages do not install on newer versions), Node.js 22, PostgreSQL 16 (a local install is fine), Git |

## Quick start with Docker

```bash
cp .env.example .env
# edit .env: POSTGRES_PASSWORD, JWT_SECRET_KEY (48+ random chars), SEED_DEFAULT_PASSWORD,
#            and CORS_ORIGINS (the site URL, e.g. http://localhost)
docker compose up -d --build
docker compose logs -f backend          # first run: wait for "Seed complete"
```

Open `http://localhost:8080/` (or `http://localhost:${HTTP_PORT}/` if you changed the port). The frontend is
published on loopback for local use.

### Deploying on the shared server

The server frontend must join the external `shared_proxy` network so the shared Nginx proxy can route the LRMS
domain to it. After pulling changes, run the deployment script from the project root:

```bash
./ops/deploy-server.sh
```

The script validates the merged configuration and builds/starts LRMS with both Compose files, including the
shared proxy network. It can also be run by path from another working directory. Do not deploy on the shared
server with only `docker-compose.yml`; that omits the proxy network and can cause the domain to return 502.
Keep `docker-compose.server.yml` in the checkout; it is a tracked deployment file.

With `SEED_ON_START=true` the demo users below are created; each must change the
password (`SEED_DEFAULT_PASSWORD`) at first sign-in. Users sign in with their **email address**.

| Login email | Role | Branch |
|---|---|---|
| admin@example.com | Admin | – (head office) |
| maker1@example.com | Maker | Pune Main |
| maker2@example.com | Maker | Indore |
| checker1@example.com | Checker | – |
| approver1@example.com | Approver | – |

After the first start set `SEED_ON_START=false`. For production, follow [DEPLOYMENT.md](DEPLOYMENT.md):
it covers removing demo data, TLS, backups and the known issues.

## Local development

Local ports are **8070** (backend) and **5260** (frontend).

**Backend**

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate   # Windows: py -3.12 -m venv .venv; .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env            # point DATABASE_URL at your local PostgreSQL
alembic upgrade head
python -m scripts.seed --demo-simulations
uvicorn app.main:app --reload --reload-dir app --port 8070     # API docs: http://localhost:8070/api/docs
```

With `uv`: `uv venv --python 3.12 .venv`. `--reload` restarts the API when a `.py` file under `app/` changes;
drop it when you are not coding.

**Frontend**

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5260, proxies /api to http://localhost:8070
```

On Windows, if the project path contains `&` (as this folder's does), `npm run dev` fails. Start Vite directly:
`node node_modules\vite\bin\vite.js`.

**Ports and CORS.** The ports are set in `frontend/vite.config.ts` (`server.port`, with `strictPort`, and the
`/api` proxy target) and in `CORS_ORIGINS` in `backend/.env`. To use other ports, change all three, or set
`VITE_PROXY_TARGET` to change only the proxy target. `CORS_ORIGINS` takes a JSON array, one URL or a comma-separated list, e.g.
`CORS_ORIGINS=["http://localhost:5260","http://localhost"]`.

**Access from other devices on the LAN.** Vite listens on all interfaces, so other devices can open
`http://<this-PC-IP>:5260`; API calls go through the Vite proxy, so the backend can stay on localhost. Allow the
port once in an **Administrator** PowerShell, with the network set to **Private**:

```powershell
New-NetFirewallRule -DisplayName "LRMS Frontend (Vite 5260)" -Direction Inbound -Protocol TCP -LocalPort 5260 -Action Allow -Profile Private,Domain
```

## Tests

```bash
cd backend && pytest            # 173 tests: calculation engine (no DB) + API end-to-end (SQLite)
cd frontend && npm test         # Vitest unit tests
```

Details and post-deployment smoke tests: [docs/TESTING.md](docs/TESTING.md).

## Using the application

1. **Load loans**: manually (**Loan Accounts → New loan**) or by **Bulk Upload** (download the template, upload,
   review row-wise errors, import the valid rows). Samples are in `sample_data/`.
2. **Load the actual schedule** (recommended) from the loan page; otherwise the existing schedule is projected
   and flagged as such.
3. **Simulate**: open **Simulate relief schemes** on the loan, pick scheme versions and a calculation mode
   (additional months, proposed EMI, maturity date, keep tenure, reduced EMI period, moratorium). The backend
   recalculates on every change; green marks a borrower benefit, orange an additional cost.
4. **Review and save**: check the benefit panel and explanation, edit the text if needed, **Save as proposal**.
5. **Workflow**: maker submits → checker verifies or returns → approver approves or rejects (then locked) →
   maker marks communicated → approver/admin records the LMS reference. An administrator may act in several
   roles on one proposal; each such step is flagged `segregation_override` in the audit trail.
6. **Bulk simulation**: choose loans by criteria, run, review, save eligible results as proposals, submit;
   admins can bulk-approve; communicate and implement in bulk.
7. **Documents**: proposal PDF (DRAFT watermark until approved; every generation logged with SHA-256),
   schedules to Excel/PDF, signed-copy upload.
8. **Reports**: 10 registers and analyses with filters, exportable to Excel/PDF; dashboard.
9. **Schemes** (admin): create a draft version, edit, activate. Active versions are immutable; proposals keep
   the version they were calculated with.

## Project structure

```
backend/        FastAPI app, engine, models, migrations, seed, tests, Dockerfile
frontend/       React app, Nginx config, Dockerfile
docs/           handover documentation (index: docs/README.md)
ops/            backup / restore scripts
sample_data/    sample upload CSV (with intentional error rows) and schedule CSV
branding/       optional logo for proposal PDFs
docker-compose.yml, .env.example, DEPLOYMENT.md
```

## Important notes

- **No policy is invented.** Scheme rules are configuration. The seeded schemes are labelled SAMPLE and must be
  replaced with approved policy; open questions are in [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md).
- **Financial figures come only from the backend engine.** The frontend only formats them.
- **Invalid or missing data is rejected with a reason**, never silently defaulted.


# to run backend
cd backend
.\.venv\Scripts\activate
alembic upgrade head        # only needed after pulling new database changes; safe to run every time
uvicorn app.main:app --reload --reload-dir app --port 8070


# To run frontend
cd frontend
node node_modules\vite\bin\vite.js

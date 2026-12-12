# Infrastructure requirements

LRMS is built to run on **one internal Linux server with Docker**. It has no dependency on a public cloud.
The figures below are starting points: they are not from a load test. Confirm them with a UAT load test
using the expected number of users and loans.

## 1. Server

| Item | Minimum (UAT / small branch network) | Recommended (production) |
|---|---|---|
| OS | Any Linux with Docker Engine 24+ and the Compose plugin (e.g. RHEL 9, Ubuntu 22.04/24.04 LTS) | same |
| vCPU | 2 | 4 |
| RAM | 4 GB | 8 GB |
| Disk (SSD) | 40 GB | 100 GB, plus separate backup storage |
| Gunicorn workers (`WEB_CONCURRENCY`) | 2 | 4 (≈ 2 × vCPU; raise with measurement) |
| Architecture | x86-64 (the base images also exist for arm64) | x86-64 |

Windows Server with Docker Desktop / WSL2 also works, but Linux is the tested and recommended target.

Why these numbers: each Gunicorn worker is a separate Python process holding the app, its DB pool and
in-flight background work; plan roughly 200–300 MB per worker (estimate). Bulk simulation (up to
`MAX_BATCH_LOANS` = 5,000 loans) and large Excel/PDF exports are CPU-bound and run inside a worker, so
leave headroom. PostgreSQL gets the rest of the RAM for its cache.

## 2. Containers

| Container | Image | CPU / memory guidance | Restart policy | Health check |
|---|---|---|---|---|
| `frontend` | built from `frontend/Dockerfile` (`nginx:1.27-alpine`) | 0.25 vCPU / 64 MB | `unless-stopped` | `wget http://127.0.0.1/` every 30 s |
| `backend` | built from `backend/Dockerfile` (`python:3.12-slim`, runs as UID 10001) | 2–4 vCPU / 1–2 GB | `unless-stopped` | `GET /api/v1/health` every 30 s, 5 retries |
| `db` | `postgres:16-alpine` | 1–2 vCPU / 2–4 GB | `unless-stopped` | `pg_isready` every 10 s |
| `backup` | `postgres:16-alpine` | small; burst during dump | `unless-stopped` | none (check that dump files appear daily) |

Compose sets no CPU/memory limits. Add `deploy.resources.limits` if the host is shared.

## 3. Database sizing

Observed in development: **31 MB** for 713 loans, ~32,500 actual-schedule rows, 153 proposals, ~6,800 audit
rows. That is about **40–45 KB per loan** including its schedule, proposals and audit trail. A compressed
`pg_dump` is roughly 7–8 % of the live size.

| Loans in LRMS | Est. DB size | Est. one compressed dump | 30 days of dumps |
|---|---|---|---|
| 10,000 | ~0.5 GB | ~40 MB | ~1.2 GB |
| 100,000 | ~5 GB | ~400 MB | ~12 GB |
| 500,000 | ~25 GB | ~2 GB | ~60 GB |

These are linear extrapolations. The real driver is the number of proposals and bulk-simulation batches per
loan (each proposal stores two full schedules and a JSON snapshot) and the audit volume. Re-check after
the first month in production.

PostgreSQL settings: the container uses stock defaults (`max_connections` 100, `shared_buffers` 128 MB). For
production, set `shared_buffers` ≈ 25 % of the RAM given to the DB, and keep
`WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW)` (default 4 × 30 = 120) **below** `max_connections`. Either
lower `DB_MAX_OVERFLOW` (e.g. to 10) or raise `max_connections`.

## 4. Storage

| Data | Location | Growth | Backed up by |
|---|---|---|---|
| Database files | Docker volume `lrrms_pgdata` | see section 3 | `backup` service (daily `pg_dump`) |
| Signed acceptance scans (PDF/JPG/PNG, ≤ 10 MB each) | volume `lrrms_storage` → `/app/storage/uploads/signed` | one or more per implemented proposal; typically 0.1–1 MB | **Nothing yet**. Add a volume backup (see [RUNBOOK.md](RUNBOOK.md#4-backup-and-restore)) |
| Final proposal PDFs (~15 KB each) | volume `lrrms_storage` → `/app/storage/outputs` | one per approved PDF download | **Nothing yet** (they can be regenerated, but the stored copy is the record) |
| DB dumps | host folder `./backups` | retention × dump size | Must be copied off the server (NFS, backup agent) |
| Logo | host folder `./branding` (read-only) | static | repo / config management |
| Container logs | Docker `json-file` driver | unbounded by default | Configure rotation (see [RUNBOOK.md](RUNBOOK.md#1-logs)) |

Ask for an encrypted file system or encrypted volumes for the data, storage and backup locations: they
hold borrower personal data (see [SECURITY.md](SECURITY.md)).

## 5. Ports, network and firewall

Only the Nginx container publishes a port. PostgreSQL (5432) and the API (8000) stay on the private Compose
network `lrrms_internal` and are not reachable from outside the host.

| Direction | From | To | Port / protocol | Purpose | Required |
|---|---|---|---|---|---|
| Inbound | Employee network (branches, HO) or the corporate load balancer | LRMS server | TCP `HTTP_PORT` (80) | Web app and API | **Yes** |
| Inbound | Employee network / load balancer | LRMS server | TCP 443 | Only if TLS is terminated on the LRMS Nginx | If TLS on host |
| Inbound | Admin jump host | LRMS server | TCP 22 | SSH administration | Yes (restricted) |
| Outbound | LRMS server | Internal SMTP relay | TCP 587 (STARTTLS) or as configured | Password reset, invitations | If email is used |
| Outbound | LRMS server (build time) | Docker Hub, PyPI, npm registry, Debian mirrors (or internal mirrors) | TCP 443 | Building images | Only where images are built |
| Outbound | LRMS server | Backup target (NFS/SMB/agent) | as per backup tool | Off-server copies of `./backups` and the storage volume | **Yes** |
| Outbound | LRMS server | Monitoring / log platform | as per tool | Health probes, log shipping | Recommended |
| Internal (Docker) | `frontend` | `backend` | 8000/HTTP | API proxy | automatic |
| Internal (Docker) | `backend`, `backup` | `db` | 5432 | SQL | automatic |

No inbound access from the internet is needed. The application makes **no calls to external internet
services at runtime** (no CDN, analytics, fonts or third-party APIs).

Docker's default bridge subnets (172.17.0.0/16 and up) must not clash with corporate address ranges; if
they do, set `default-address-pools` in `/etc/docker/daemon.json`.

## 6. DNS and TLS

| Item | Value |
|---|---|
| Hostname | _To be assigned by the deployment team_ (examples in this repo use `lrrms.intranet.local`) |
| TLS | Not configured in the repo: Nginx listens on HTTP 80 only. Terminate TLS on the corporate load balancer (preferred), or on the LRMS Nginx ([DEPLOYMENT.md](../DEPLOYMENT.md#7-hosting-domains-and-tls)) |
| Certificate | From the internal CA or the public CA in use; owner and renewal date to be recorded in [CONTACTS.md](CONTACTS.md) |

## 7. External services

| Service | Used for | Required |
|---|---|---|
| SMTP relay | Password reset, invitations, access-request decisions | Optional: without it, admins set temporary passwords |
| Container registry (internal) | Storing built images | Recommended (see [DEPLOYMENT.md](../DEPLOYMENT.md)) |
| Package registries (Docker Hub, PyPI, npm) | Build time only | Yes for builds, unless mirrored |
| Backup storage | Off-server copies | **Yes** |
| LMS | No live connection. Loans come in as CSV/XLSX uploads; LMS references are typed or uploaded back | n/a |

Details and owners: [INTEGRATIONS.md](INTEGRATIONS.md).

## 8. Environments

| Environment | Purpose | Notes |
|---|---|---|
| Development | Developer PC, no Docker: backend on :8070, Vite on :5260 | `ENVIRONMENT=development`; reset emails go to the log |
| UAT | Business testing with masked or sample data | `ENVIRONMENT=uat`; same compose file; may seed demo data |
| Production | Live use | `ENVIRONMENT=production`; no demo data |

Use separate servers (or at least separate Compose projects, volumes and secrets) for UAT and production.

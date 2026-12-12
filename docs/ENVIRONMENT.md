# Environment configuration

LRMS is configured only through environment variables (12-factor). **Secret values never go in the
repository or in this document.** Keep them in the organisation's secrets manager (for example HashiCorp
Vault, Azure Key Vault, AWS Secrets Manager or CyberArk) and render them into the server's `.env` at deploy
time with permissions `600`, owned by the deploy user.

## 1. Configuration files

| File | In git? | Used by | Purpose |
|---|---|---|---|
| `.env` (project root) | **No** (`.gitignore`) | `docker compose` | All values for the Docker deployment. Created from `.env.example` |
| `.env.example` (root) | Yes | humans | Template for the root `.env` |
| `backend/.env` | **No** | backend outside Docker (local dev) | Read by pydantic-settings from the working directory. Excluded from the image by `.dockerignore` |
| `backend/.env.example` | Yes | humans | Template for local development |
| `frontend/.env` | No | Vite (dev and build) | Optional; only `VITE_*` variables |
| `frontend/.env.example` | Yes | humans | Template |
| `docker-compose.yml` | Yes | Docker | Services, volumes, network, published port, and **which** variables reach each container |
| `frontend/nginx.conf` | Yes | Nginx | Reverse proxy, security headers, upload body limit (`client_max_body_size 12m`), TLS (if added) |
| `backend/alembic.ini` | Yes | Alembic | Migration settings (DB URL comes from `DATABASE_URL`) |
| `backend/entrypoint.sh` | Yes | backend container | Migrate → optional seed → start Gunicorn |
| `frontend/vite.config.ts` | Yes | Vite dev server | Dev port 5260, `/api` proxy target, allowed hosts |

> **Docker passes only the variables listed in `docker-compose.yml`** (section 2). Every other backend
> setting in section 3 keeps its default inside the container. To change one, add it under
> `services.backend.environment` in `docker-compose.yml` as well as in `.env`.

## 2. Variables used by the Docker deployment (root `.env`)

Legend: **Secret** = store in the secrets manager; never commit, log or paste in tickets.

| Variable | Secret | Required | Default | Example | Purpose |
|---|---|---|---|---|---|
| `ENVIRONMENT` | | yes | `production` (compose) | `production` | `development` \| `uat` \| `production`. Production disables `/api/docs`, refuses a weak JWT key, and never prints emails to the log |
| `HTTP_PORT` | | no | `80` | `80` | Host port published by the Nginx container |
| `POSTGRES_DB` | | no | `lrrms` | `lrrms` | Database name |
| `POSTGRES_USER` | | no | `lrrms` | `lrrms` | Database user |
| `POSTGRES_PASSWORD` | **Secret** | **yes** | none (compose stops) | `<from secrets manager>` | DB password; also used to build `DATABASE_URL` and by the backup service |
| `JWT_SECRET_KEY` | **Secret** | **yes** | none (compose stops) | `<48+ random chars>` | Signs session tokens (HS256). Production refuses fewer than 32 chars. Generate: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Rotating it signs everyone out |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | | no | `60` | `60` | Idle session lifetime; the SPA refreshes it while the user is active |
| `CORS_ORIGINS` | | no | `http://localhost` | `https://lrrms.example.internal` | Allowed browser origins: one URL, a comma-separated list, or a JSON array (`["https://a","https://b"]`). Same-origin through Nginx does not need CORS |
| `COMPANY_NAME` | | no | `Sample Vehicle Finance Ltd.` | `<legal entity name>` | Printed on proposal PDFs |
| `COMPANY_ADDRESS` | | no | `Registered Office` | `<registered address>` | Printed on proposal PDFs |
| `COMPANY_LOGO_PATH` | | no | empty | `/app/branding/logo.png` | Logo on PDFs; put the file in `./branding/` |
| `FRONTEND_URL` | | yes if SMTP | `http://localhost` | `https://lrrms.example.internal` | Base URL used in emailed reset/invite links |
| `SMTP_HOST` | | no | empty | `smtp.example.internal` | Mail relay. Empty = password reset and email invitations are off (outside development) |
| `SMTP_PORT` | | no | `587` | `587` | |
| `SMTP_USER` | Secret (treat as) | no | empty | `lrrms-mailer` | Leave empty for an unauthenticated internal relay |
| `SMTP_PASSWORD` | **Secret** | no | empty | `<from secrets manager>` | |
| `SMTP_FROM` | | no | empty (falls back to `SMTP_USER`) | `LRMS <no-reply@example.com>` | Sender address |
| `SMTP_STARTTLS` | | no | `true` | `true` | Upgrade the SMTP connection to TLS |
| `PASSWORD_RESET_MINUTES` | | no | `30` | `30` | Reset link lifetime |
| `INVITE_LINK_HOURS` | | no | `48` | `48` | Invitation link lifetime |
| `SEED_ON_START` | | no | `false` | `true` on the first start only | Run `scripts/seed.py` at container start |
| `SEED_ARGS` | | no | empty | empty in production; `--demo-simulations` for demo/UAT | Extra seed arguments |
| `SEED_DEFAULT_PASSWORD` | **Secret** | first start | `Lrrms@Demo2026` | `<one-time value>` | Initial password of seeded users (forced change at first login). **Override it**: the default is public in the repo |
| `WEB_CONCURRENCY` | | no | `4` | `4` | Gunicorn worker processes (≈ 2 × vCPU is a common start) |
| `FORWARDED_ALLOW_IPS` | | fixed in compose | `*` | `*` | Not in `.env`: set in `docker-compose.yml`. Lets the backend trust `X-Forwarded-For` from Nginx so it sees users' real IPs. Safe because only Nginx can reach the backend and Nginx overwrites the header |
| `BACKUP_RETENTION_DAYS` | | no | `30` | `30` | Days of dumps kept in `./backups` |
| `BACKUP_HOUR` | | no | `1` | `20` | Hour (0–23) of the daily backup **in the container's time zone, UTC by default**: `20` = 01:30 IST |

`DATABASE_URL` is built by compose as
`postgresql+psycopg2://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}` and therefore contains
the DB password: it is a secret too.

## 3. Backend settings not passed by compose (defaults apply in Docker)

Defined in `backend/app/core/config.py`. All can be set in `backend/.env` for local runs, or added to
`docker-compose.yml` for Docker.

| Variable | Default | Purpose |
|---|---|---|
| `APP_NAME` | `LRMS` | Name in email subjects |
| `API_V1_PREFIX` | `/api/v1` | API base path (the frontend build and Nginx assume `/api/v1`) |
| `LOG_LEVEL` | `INFO` | Python log level |
| `DATABASE_URL` | `postgresql+psycopg2://lrrms:lrrms@localhost:5432/lrrms` | Local dev; compose sets its own (section 2) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE` | `10` / `20` / `1800` | Connection pool **per worker process** |
| `JWT_ALGORITHM` | `HS256` | Do not change without a code review |
| `PASSWORD_MIN_LENGTH` | `8` | Plus upper, lower, digit and special character (fixed rules) |
| `PASSWORD_EXPIRY_DAYS` | `90` | Forced change after this many days |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | `5` / `15` | Per-account lockout |
| `LOGIN_FAILURES_PER_ADDRESS` / `LOGIN_ADDRESS_WINDOW_MINUTES` | `20` / `15` | Per-IP sign-in limit (0 = off). Needs real client IPs: behind a load balancer, see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) #2 |
| `PASSWORD_RESET_MAX_PER_HOUR` | `3` | Reset emails per account per hour |
| `ACCESS_REQUESTS_PER_HOUR` | `5` | Access requests per IP per hour |
| `UPLOAD_DIR` / `OUTPUT_DIR` | `/app/storage/uploads` / `/app/storage/outputs` | File storage (the `storage` volume) |
| `MAX_UPLOAD_MB` | `10` | Upload size limit. Nginx allows 12 MB; raise `client_max_body_size` too if you raise this |
| `MAX_UPLOAD_ROWS` | `20000` | Rows per loan upload |
| `MAX_SCHEDULE_UPLOAD_ROWS` | `150000` | Rows per bulk schedule upload |
| `MAX_BATCH_LOANS` | `5000` | Loans per bulk simulation |
| `BATCH_CHUNK_SIZE` | `100` | Loans simulated per commit in a batch |
| `BATCH_ACTION_LIMIT` | `500` | Proposals saved/submitted per bulk request |

Gunicorn also reads its own environment variables; compose sets `FORWARDED_ALLOW_IPS` (section 2).

## 4. Frontend variables

| Variable | When | Default | Purpose |
|---|---|---|---|
| `VITE_API_BASE_URL` | **build time** (baked into the JS bundle) | `/api/v1` | API base URL. Compose passes it as a build arg; keep `/api/v1` behind the bundled Nginx. Changing it needs a rebuild |
| `VITE_PROXY_TARGET` | dev server only | `http://localhost:8070` | Where `npm run dev` proxies `/api`. Note: `frontend/.env.example` says `:8000`, which is wrong for the documented local setup (8070) |

## 5. Secrets inventory

| Secret | Where it is used | Rotation impact |
|---|---|---|
| `POSTGRES_PASSWORD` | `db`, `backend` (`DATABASE_URL`), `backup` | Change it in PostgreSQL (`ALTER USER`) **and** in `.env`, then restart `backend` and `backup`. Changing only `.env` does not change an existing database's password |
| `JWT_SECRET_KEY` | `backend` | All users are signed out immediately |
| `SMTP_PASSWORD` (and `SMTP_USER`) | `backend` | Emails fail until updated |
| `SEED_DEFAULT_PASSWORD` | `backend` seed, first start only | None after first start (users must change it) |
| TLS private key (if TLS is terminated on Nginx) | `frontend` | Reload Nginx |

## 6. Example production `.env` (no real values)

```dotenv
ENVIRONMENT=production
HTTP_PORT=80
POSTGRES_DB=lrrms
POSTGRES_USER=lrrms
POSTGRES_PASSWORD=__FROM_SECRETS_MANAGER__
JWT_SECRET_KEY=__FROM_SECRETS_MANAGER__
ACCESS_TOKEN_EXPIRE_MINUTES=60
CORS_ORIGINS=https://lrrms.example.internal
COMPANY_NAME=Example Vehicle Finance Ltd.
COMPANY_ADDRESS=Registered Office, City, State - PIN
COMPANY_LOGO_PATH=/app/branding/logo.png
FRONTEND_URL=https://lrrms.example.internal
SMTP_HOST=smtp.example.internal
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=__FROM_SECRETS_MANAGER__
SMTP_FROM=LRMS <no-reply@example.com>
SMTP_STARTTLS=true
PASSWORD_RESET_MINUTES=30
INVITE_LINK_HOURS=48
SEED_ON_START=false
SEED_ARGS=
SEED_DEFAULT_PASSWORD=__FROM_SECRETS_MANAGER__
WEB_CONCURRENCY=4
BACKUP_RETENTION_DAYS=30
BACKUP_HOUR=20
```

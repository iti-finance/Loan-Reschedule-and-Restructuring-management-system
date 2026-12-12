# Deployment guide

For the team that builds, deploys and operates LRMS. Read these before the first deployment:
[docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) (#4–#7 affect operations; #1–#3 were fixed before handover),
[docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) and [docs/INFRASTRUCTURE.md](docs/INFRASTRUCTURE.md).

## 1. What gets deployed

Four containers from [`docker-compose.yml`](docker-compose.yml) on one Linux host:

| Service | Built from | Notes |
|---|---|---|
| `frontend` | `frontend/Dockerfile` (Node 22 build → Nginx 1.27) | Container port 80; shared server routes through `shared_proxy` |
| `backend` | `backend/Dockerfile` (Python 3.12 slim) | Migrates the DB on every start, then runs Gunicorn on :8000 |
| `db` | `postgres:16-alpine` | Volume `pgdata` |
| `backup` | `postgres:16-alpine` + `ops/backup.sh` | Daily dump to `./backups` |

## 2. Build

### 2.1 Build steps

```bash
docker compose build                 # builds backend and frontend images
# or explicitly:
docker build -t lrrms-backend:<version> ./backend
docker build -t lrrms-frontend:<version> --build-arg VITE_API_BASE_URL=/api/v1 ./frontend
```

| Image | Build steps (from the Dockerfile) |
|---|---|
| backend | `python:3.12-slim` → apt `fonts-dejavu-core` (PDF fonts), `libpq5` → `pip install -r requirements.txt` → copy code → create user `lrrms` (UID 10001), `/app/storage/{uploads,outputs}` → `USER lrrms` → `ENTRYPOINT /app/entrypoint.sh` |
| frontend | Stage 1 `node:22-alpine`: `npm ci` → `npm run build` (`tsc --noEmit && vite build`) with `VITE_API_BASE_URL` baked in. Stage 2 `nginx:1.27-alpine`: copy `nginx.conf` and `dist/` |

The `.dockerignore` files keep `.env`, `.venv`, `node_modules`, tests and local storage out of the images.

### 2.2 Servers without internet access

The build pulls base images from Docker Hub and packages from PyPI, npm and Debian. Either mirror these in
the internal registry/proxy (Artifactory, Nexus, Harbor), or build on a connected build machine and move the
images:

```bash
docker save lrrms-backend:<version> lrrms-frontend:<version> postgres:16-alpine | gzip > lrrms-<version>.tar.gz
# on the server
gunzip -c lrrms-<version>.tar.gz | docker load
```

If you deploy pre-built images, add `image: lrrms-backend:<version>` / `image: lrrms-frontend:<version>`
to the two services in `docker-compose.yml` (or a `docker-compose.override.yml`) so Compose uses them instead
of building.

### 2.3 Versioning

There is no version-tagging scheme yet. Recommended: tag images with the release version and the git commit
(`1.0.0-<short-sha>`), and record in each release note the version and the Alembic head
(`docker compose exec backend alembic current`).

## 3. CI/CD

**Current state: there is no CI/CD pipeline.** The working copy handed over is not under version control
yet, and builds and deployments are manual (`docker compose up -d --build` on the server). Before go-live,
put the code in the organisation's Git server and add a pipeline. Recommended stages:

| Stage | Trigger | Commands | Gate |
|---|---|---|---|
| 1. Lint | every push / merge request | `cd backend && ruff check .` · `cd frontend && npm ci && npm run lint` | must pass |
| 2. Unit + API tests | every push / MR | `cd backend && pip install -r requirements-dev.txt && pytest` · `cd frontend && npm test` | must pass |
| 3. Migration test | every MR | Start a throwaway `postgres:16`, run `alembic upgrade head` on an **empty** DB, then `python -m scripts.seed` | must pass (would have caught [KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) #1) |
| 4. Build images | merge to main / release tag | `docker build` both images, tag `<version>-<sha>`, push to the internal registry | |
| 5. Security scan | after build | Image scan (Trivy, Grype or the registry's scanner); `pip-audit` / `npm audit` | High/critical reviewed |
| 6. Deploy to UAT | automatic on main | Section 5 steps with the new tag; then smoke tests ([docs/TESTING.md](docs/TESTING.md#3-smoke-tests-after-each-deployment)) | smoke tests pass |
| 7. Deploy to production | manual approval on a release tag | Same steps on the production host | Change ticket approved, backup taken |

Deployments are triggered by a release tag plus manual approval for production. Until the pipeline
exists, a deployment is triggered by an operator running section 5 by hand.

## 4. First deployment (new server)

1. **Prepare the host.** Install Docker Engine 24+ and the Compose plugin. Open the firewall as listed in
   [docs/INFRASTRUCTURE.md](docs/INFRASTRUCTURE.md#5-ports-network-and-firewall). Create a deploy user and a
   directory, e.g. `/opt/lrrms`.
2. **Get the code** for the release (git clone/checkout of the release tag, or copy the release archive).
   Do not copy `backups/`, `backend/storage/`, `backend/.env`, `.venv` or `node_modules` from a developer
   machine: they contain data and local secrets.
3. **Load balancer in front?** If TLS or routing is done by a corporate load balancer, add its address to
   `frontend/nginx.conf` (`set_real_ip_from <LB address>; real_ip_header X-Forwarded-For;`) so the audit log and
   sign-in limits see users' own IPs ([docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) #2).
4. **Create `.env`** from `.env.example` and fill it from the secrets manager
   ([docs/ENVIRONMENT.md](docs/ENVIRONMENT.md#6-example-production-env-no-real-values)). Then:
   - `CORS_ORIGINS` = the site's URL, e.g. `https://lrrms.example.internal` (several: comma-separated or a JSON array)
   - `ENVIRONMENT=production`
   - `COMPOSE_FILE=docker-compose.yml:docker-compose.server.yml` so Compose uses the server-only proxy network override
   - `SEED_ON_START=true`, `SEED_ARGS=--production`, a one-time `SEED_DEFAULT_PASSWORD`. Production seed creates only required roles, reference masters and the initial admin; it does not create sample loans or sample schemes.
   - `BACKUP_HOUR` in UTC
   - `chmod 600 .env`
   PostgreSQL bootstrap credentials are reserved for administration and backups. `APP_DB_USER` and
   `APP_DB_PASSWORD` are used by the API and own the application database on a fresh volume. For an existing
   database, transfer ownership during a maintenance window before switching the API to that account; the
   init script does not run again on an existing PostgreSQL volume.
5. **Branding (optional).** Copy `logo.png` to `./branding/` and set `COMPANY_LOGO_PATH=/app/branding/logo.png`.
6. **Start:**
   ```bash
   docker compose up -d --build
   docker compose logs -f backend      # wait for "Seed complete" and Gunicorn "Booting worker"
   docker compose ps                   # all services Up; backend and frontend (healthy)
   ```
7. **Check health:** `curl -fsS http://localhost:${HTTP_PORT:-80}/api/v1/health` returns
   `{"status":"ok","database":"ok",...,"environment":"production"}`.
8. **Turn the seed off:** set `SEED_ON_START=false` in `.env`, then `docker compose up -d backend`.
9. **Secure the admin account:** sign in as `admin@example.com` with `SEED_DEFAULT_PASSWORD`, set a strong
   password, and change the admin's email to a real, monitored mailbox (**Users**).
10. **Configure the application:** add real branches and review the product master before loading production
    data. The production seed does not create demo loans or SAMPLE schemes.
11. **Load real configuration:** branches (bulk upload in **Settings → Branches**), users (or enable access
    requests with SMTP), approved schemes from Credit/Compliance, the `proposal_footer_note` setting.
12. **Run the smoke tests** in [docs/TESTING.md](docs/TESTING.md#3-smoke-tests-after-each-deployment).
13. **Take and verify the first backup** ([docs/RUNBOOK.md](docs/RUNBOOK.md#4-backup-and-restore)) and confirm
    that off-server copying of `./backups` and the storage volume works.

## 5. Upgrade deployment (new release)

1. **Announce a short maintenance window.** Check that no bulk upload or bulk simulation is running: in-flight
   background jobs are lost on restart ([docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) #4).
   ```sql
   -- docker compose exec db psql -U lrrms -d lrrms
   SELECT id, status FROM simulation_batches WHERE status IN ('QUEUED','RUNNING');
   SELECT id, status FROM bulk_upload_history WHERE status = 'PROCESSING';
   ```
2. **Back up** the database and the storage volume:
   ```bash
   docker compose exec backup sh /backup.sh
   docker run --rm -v lrrms_storage:/data -v "$PWD/backups":/out alpine \
     tar czf /out/storage_$(date +%Y%m%d_%H%M%S).tgz -C /data .
   ```
3. **Record the current state:** current commit/tag and `docker compose exec backend alembic current`.
4. **Get the new code** (checkout the release tag) and review the release notes for new environment variables
   and migrations.
5. **Build and restart:**
   ```bash
   docker compose build
   docker compose up -d          # backend runs alembic upgrade head before serving
   docker compose logs -f backend
   ```
6. **Verify:** health endpoint, `alembic current` shows the new head, smoke tests pass.

Downtime is usually under a minute (backend restart plus migrations). Nginx returns 502 while the backend
restarts.

## 6. Rollback

Decide first whether the release included a database migration (compare `alembic current` before and after).

**A. No migration in the release (code only):**
```bash
git checkout <previous-tag>          # or restore the previous release folder / image tags
docker compose build && docker compose up -d
```

**B. The release ran migrations.** Prefer restoring the backup taken in step 5.2. It is the only option that
always works, because some downgrades are missing or broken (0009 and 0012 cannot be undone; 0021's downgrade
fails):
```bash
docker compose stop backend
sh ops/restore.sh backups/lrrms_<timestamp>.dump       # verifies the .sha256, then pg_restore --clean
docker run --rm -v lrrms_storage:/data -v "$PWD/backups":/in alpine \
  sh -c 'rm -rf /data/* && tar xzf /in/storage_<timestamp>.tgz -C /data'   # only if files changed
git checkout <previous-tag>
docker compose build && docker compose up -d
```
Data entered between the backup and the rollback is lost; tell the business owner before restoring.

**C. Downgrade with Alembic** (only when the new migrations have working downgrades and you have tested them
in UAT): with the **new** code still deployed, run
`docker compose exec backend alembic downgrade <previous-revision>`, then deploy the previous code as in A.

After any rollback: health check, smoke tests, and note the incident.

## 7. Hosting, domains and TLS

| Environment | Host | URL | TLS terminated at | Certificate (issuer, expiry, owner) |
|---|---|---|---|---|
| Development | Developer PC (Windows) | `http://localhost:5260` (API `:8070`) | none | n/a |
| UAT | _to be filled by the deployment team_ | _to be filled_ | _to be filled_ | _to be filled_ |
| Production | _to be filled by the deployment team_ | _to be filled_ | _to be filled_ | _to be filled_ |

The repository has no hosting, DNS or certificate configuration; the deployment team decides these and
records them above.

**Option 1 (preferred): TLS on the corporate load balancer / reverse proxy.** Forward HTTP to the LRMS host on
`HTTP_PORT`, preserve `X-Forwarded-For`, and restrict port 80 on the LRMS host to the load balancer.

**Option 2: TLS on the LRMS Nginx.** Mount the certificate and key, publish 443, and add to
`frontend/nginx.conf`:

```nginx
server {
    listen 80;
    server_name lrrms.example.internal;
    return 301 https://$host$request_uri;
}
server {
    listen 443 ssl;
    http2 on;
    server_name lrrms.example.internal;
    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    add_header Strict-Transport-Security "max-age=31536000" always;
    # ... keep the existing client_max_body_size, headers, gzip and location blocks ...
}
```
```yaml
# docker-compose.yml, service frontend
    ports: ["80:80", "443:443"]
    volumes: ["/etc/lrrms/certs:/etc/nginx/certs:ro"]
```

Either way, set `FRONTEND_URL` and `CORS_ORIGINS` to the `https://` URL so emailed links are correct.

## 8. Checklist

- [ ] Load balancer address added to `nginx.conf` (if there is one); audit log shows users' own IPs
- [ ] `.env` from the secrets manager, `chmod 600`, `ENVIRONMENT=production`, `CORS_ORIGINS` set to the site URL
- [ ] First start on the empty database migrated cleanly (`alembic current` shows head)
- [ ] TLS in place; `FRONTEND_URL` uses https
- [ ] Seed run once, then `SEED_ON_START=false`
- [ ] Admin password and email changed; demo users, sample loans and SAMPLE schemes removed
- [ ] Real branches, products, users and approved schemes loaded
- [ ] Backups running at the intended hour, copied off-server, restore tested; storage volume backed up
- [ ] Log rotation configured; health monitoring in place
- [ ] Smoke tests passed; contacts in [docs/CONTACTS.md](docs/CONTACTS.md) filled in

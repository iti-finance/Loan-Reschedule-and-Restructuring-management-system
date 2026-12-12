# Operations runbook

All commands run from the deployment directory (the one with `docker-compose.yml`), as a user allowed to
run Docker. The Compose project is named `lrrms`, so volumes are `lrrms_pgdata` and `lrrms_storage`.

## 1. Logs

| Source | Command | Format |
|---|---|---|
| Backend (API, background jobs, emails, errors) | `docker compose logs -f --tail=200 backend` | One JSON object per line: `ts` (UTC), `level`, `logger`, `msg`, and for requests `request_id`, `method`, `path`, `status`, `duration_ms`; `exc` holds stack traces. Gunicorn's own access log lines are mixed in (plain text) |
| Nginx | `docker compose logs -f frontend` | Nginx combined access log + error log |
| PostgreSQL | `docker compose logs -f db` | PostgreSQL text log |
| Backups | `docker compose logs -f backup` | `<time> backup written: /backups/lrrms_….dump` |
| Audit trail (business events) | UI **Audit** page, or `GET /api/v1/audit-logs`, CSV export | DB table `audit_logs` |

**Tracing a user's error:** every API response carries an `X-Request-ID` header (visible in the browser's
network tab). Search for it: `docker compose logs backend | grep <request-id>`.

Useful loggers: `lrrms.request` (every request), `lrrms.errors` (unhandled errors, integrity conflicts),
`lrrms.mail` / `app.services.account_links` (email failures).

**Log rotation is not configured.** Docker's default `json-file` driver grows without limit. Set it host-wide in
`/etc/docker/daemon.json` (then restart Docker), or per service in compose:
```json
{ "log-driver": "json-file", "log-opts": { "max-size": "50m", "max-file": "5" } }
```
For central logging, ship the container logs (stdout) with the organisation's agent (Fluent Bit, Filebeat,
Splunk forwarder); the backend lines are already JSON.

## 2. Health checks and monitoring

| Check | How | Healthy |
|---|---|---|
| Application + DB | `curl -fsS http://<host>/api/v1/health` (no auth) | HTTP 200 `{"status":"ok","database":"ok","engine_version":"…","environment":"production"}`. A DB failure returns 500 |
| Container health | `docker compose ps` | `backend` and `frontend` show `(healthy)`; `db` healthy |
| Backups | `ls -lt backups/ | head` | A new `lrrms_YYYYmmdd_HHMMSS.dump` + `.sha256` every day |
| Stuck background jobs | SQL in section 6.6 | No rows older than ~1 hour |
| Disk | `df -h /var/lib/docker <deploy dir>` | < 80 % used |

There is **no built-in monitoring or alerting.** Recommended alerts in the organisation's monitoring tool:

| Alert | Condition |
|---|---|
| App down | `/api/v1/health` not 200 for 3 consecutive minutes |
| Container unhealthy / restarting | `docker inspect` health status ≠ healthy, or restart count increasing |
| Backup missing | No new dump file in 26 hours |
| Disk | > 80 % on the Docker or backup volume |
| Error rate | Backend log lines with `"level": "ERROR"` > N per 5 minutes |
| Certificate expiry | < 21 days (where TLS is terminated) |

## 3. Start, stop and restart

| Task | Command | Impact |
|---|---|---|
| Start everything | `docker compose up -d` | |
| Status | `docker compose ps` | |
| Restart API only | `docker compose restart backend` | ~10–30 s of 502s; runs migrations again (no-op if none); **kills running bulk jobs** (section 6.6) |
| Restart web/proxy only | `docker compose restart frontend` | A few seconds |
| Restart DB | `docker compose restart db` | API errors until it is back; pool reconnects automatically (`pool_pre_ping`) |
| Stop everything | `docker compose down` | Data stays in volumes. **Never** add `-v` (it deletes the database and file volumes) |
| Apply `.env` changes | `docker compose up -d` | Recreates the changed containers |
| Shell in the backend | `docker compose exec backend sh` | |
| SQL console | `docker compose exec db psql -U lrrms -d lrrms` | Use read-only queries unless a change is approved |
| Migration status | `docker compose exec backend alembic current` | |

All services use `restart: unless-stopped`, so they come back after a host reboot once Docker starts.

## 4. Backup and restore

### What must be backed up

| Data | Mechanism today | Action needed |
|---|---|---|
| Database | `backup` service: daily `pg_dump -Fc` to `./backups/lrrms_<ts>.dump` + `.sha256`, kept `BACKUP_RETENTION_DAYS` (30) | Copy `./backups` off the server daily |
| Files volume `lrrms_storage` (signed acceptance scans, final proposal PDFs) | `backup` service: daily `lrrms_storage_<ts>.tar.gz` + `.sha256`, kept `BACKUP_RETENTION_DAYS` | Copy archives off the server and test restores |
| `.env` | none | Keep in the secrets manager / config management, not in backups |

`BACKUP_HOUR` is in **UTC**: `1` = 06:30 IST, `20` = 01:30 IST.

### Manual backup (before every deployment)
```bash
docker compose exec backup sh /backup.sh
docker run --rm -v lrrms_storage:/data -v "$PWD/backups":/out alpine \
  tar czf /out/storage_$(date +%Y%m%d_%H%M%S).tgz -C /data .
```
The backup service writes both the database dump and storage archive at `BACKUP_HOUR`.

### Restore the database
```bash
docker compose stop backend                       # no writes during restore
sh ops/restore.sh backups/lrrms_<ts>.dump          # checks .sha256, then pg_restore --clean --if-exists
docker compose start backend
curl -fsS http://localhost/api/v1/health
```
`restore.sh` **replaces** the current database contents. To inspect a backup without touching production,
restore it into a separate database or a UAT server.

### Restore files
```bash
docker run --rm -v lrrms_storage:/data -v "$PWD/backups":/in alpine \
  sh -c 'tar xzf /in/lrrms_storage_<ts>.tar.gz -C /data'
```

### Restore test
Restore the latest dump and file archive on a UAT server at least quarterly, and after any change to the
backup setup. Record the date and the result.

## 5. Routine administration

| Task | Where |
|---|---|
| Unlock a user | Locks clear automatically after `LOCKOUT_MINUTES` (15). Sooner: an admin resets the user's password (**Users → edit → reset password**), or the user uses "Forgot password?" |
| Deactivate a leaver | **Users → edit → Active off** (takes effect on the user's next request) |
| Sign everyone out | Rotate `JWT_SECRET_KEY` and `docker compose up -d backend` |
| Change scheme rules | **Schemes**: new draft version → activate (admin, `scheme:manage`) |
| Rotate the DB password | `ALTER USER lrrms PASSWORD '…';` in psql, update `.env`, `docker compose up -d backend backup` |

## 6. Common errors and fixes

### 6.1 Backend restarts in a loop after start: a migration error (`relation … already exists`, …)
`docker compose logs backend` shows the failing revision. A migration that creates something the baseline
already made is the usual cause on a fresh DB (fixed for 0013/0014; see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) #1).
Fix the migration to check first, rebuild the backend image, `docker compose up -d backend`.

### 6.2 Backend exits: `CORS_ORIGINS is not a valid JSON array`
The value starts with `[` but is not valid JSON (e.g. missing quotes). Use `["https://host"]`, or just
`https://host` (several: comma-separated), then `docker compose up -d backend`.

### 6.3 Backend exits: `JWT_SECRET_KEY must be set to a strong value (>=32 chars) in production`
Set a random `JWT_SECRET_KEY` of at least 32 characters.

### 6.4 Browser shows "502 Bad Gateway"
The backend is starting, restarting or crashed. `docker compose ps` and `docker compose logs --tail=100 backend`.
A start takes a few seconds plus migrations.

### 6.5 Everyone gets "Too many failed sign-ins from this network" (HTTP 429)
The backend sees many users behind one address, so 20 failed sign-ins among them in 15 minutes block them all.
Check the IPs on recent `LOGIN_FAILED` rows in **Audit**. If they are all the load balancer's (or Nginx's)
address, add `set_real_ip_from` for the load balancer in `frontend/nginx.conf` and confirm compose still sets
`FORWARDED_ALLOW_IPS` ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #2). If many users really share one NAT address,
raise `LOGIN_FAILURES_PER_ADDRESS` (add it to compose). Immediate relief: wait 15 minutes.

### 6.6 A bulk simulation stays "RUNNING" or an upload stays "PROCESSING" forever
The backend restarted while the job ran in the background; jobs are not resumed. Find them:
```sql
SELECT id, batch_ref, status, processed_loans, total_loans, started_at FROM simulation_batches
 WHERE status IN ('QUEUED','RUNNING') AND updated_at < now() - interval '1 hour';
SELECT id, file_name, status, updated_at FROM bulk_upload_history
 WHERE status = 'PROCESSING' AND updated_at < now() - interval '1 hour';
```
Ask the user to run the batch or upload again. To clear the stuck record (approved change only):
```sql
UPDATE simulation_batches SET status='FAILED', error_message='Interrupted by restart', finished_at=now() WHERE id=<id>;
UPDATE bulk_upload_history SET status='FAILED', error_message='Interrupted by restart' WHERE id=<id>;
```
Note: rows of an interrupted upload that were already imported stay imported; a re-upload with
"update existing" handles them.

### 6.7 "Forgot password?" is missing / invitation emails do not arrive
`SMTP_HOST` is empty (the option is hidden outside development), or sending failed. Look for
`Email to … failed` in the backend log. Check the relay, port, STARTTLS and credentials; test with
`docker compose exec backend python -c "from app.services.mailer import send_email; send_email('you@example.com','LRMS test','test')"`.
Reset links point to `FRONTEND_URL`; if they open the wrong host, fix that value.

### 6.8 Upload fails with "413 Request Entity Too Large"
The file is over Nginx's 12 MB limit (backend limit 10 MB, error `FILE_TOO_LARGE`). Split the file.

### 6.9 `Cannot make email the login ID: these emails are shared by several users` during migration
Only when upgrading an old database through 0014: give each user a unique email, then restart the backend.

### 6.10 `INTEGRITY_ERROR` (HTTP 409) "Record conflicts with existing data"
A unique key was violated (duplicate loan number, branch code, email, …). The backend log line from
`lrrms.errors` names the constraint.

### 6.11 `audit_logs is append-only`
Something tried to UPDATE or DELETE audit rows. This is intended. Archiving needs an approved change that
drops and recreates the trigger.

### 6.12 Users are logged out after about an hour
Expected: `ACCESS_TOKEN_EXPIRE_MINUTES` (60) of inactivity. Active users are refreshed automatically. A
password reset also ends all of that user's sessions.

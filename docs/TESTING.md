# Testing and verification

## 1. Automated test suites

| Suite | Location | Count | Needs | Command |
|---|---|---|---|---|
| Calculation engine | `backend/tests/engine` | 68 | Python 3.12 + `requirements-dev.txt`; no DB | `cd backend && pytest tests/engine` |
| API end-to-end | `backend/tests/api`, `backend/tests/test_history_overrides.py` | 105 | same; uses a temporary **SQLite** DB, no PostgreSQL | `cd backend && pytest tests/api tests/test_history_overrides.py` |
| All backend | `backend/tests` | 173 | | `cd backend && pytest` |
| Frontend unit | `frontend/src/**/*.test.ts` | 19 | Node 22 + `npm ci` | `cd frontend && npm test` |
| Backend lint | | | ruff 0.8.4 | `cd backend && ruff check .` (49 older findings outstanding: [KNOWN_ISSUES.md](KNOWN_ISSUES.md) #17) |
| Frontend type check | | | | `cd frontend && npm run lint` (`tsc --noEmit`) |

**Last run: 2026-12-11, all green:** backend 173 passed, frontend 19 passed, `tsc --noEmit` clean.

Setup from scratch:
```bash
cd backend
python3.12 -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest                                               # add --cov=app for coverage
cd ../frontend && npm ci && npm test
```
On Windows, if the path contains `&`, `npm test` may fail; run `node node_modules\vitest\vitest.mjs run`.

What the engine tests cover: EMI and tenure calculation, zero-interest loans, rounding, month-end and leap-year
due dates, ACTUAL/365 broken periods, early closure, negative-amortisation rejection, actual-schedule continuity,
part payments, moratorium, reduced-EMI periods, rescheduling vs restructuring, policy violations, explanation
wording and reproducibility. The API tests cover authentication (including refresh, rate limits, password
reset, access requests), roles and branch scope, the full workflow including bulk approve/communicate/implement,
uploads, schedules, schemes, bulk simulation, dashboard, reports and the audit trail.

**Gaps:** the API tests run on SQLite, so PostgreSQL-only behaviour (audit trigger, JSONB queries) and the
**Alembic migrations** are not tested automatically. Add a pipeline step that migrates an empty PostgreSQL 16
database and runs the seed ([DEPLOYMENT.md](../DEPLOYMENT.md#3-cicd)). There are no browser end-to-end
(UI) tests and no load tests.

## 2. Test data

`python -m scripts.seed --demo-simulations` creates demo users, 8 internally consistent sample loans and 6
proposals. `sample_data/sample_loans_upload.csv` (with intentional error rows) and
`sample_data/sample_schedule_VFL2500101.csv` exercise the upload validation.

## 3. Smoke tests after each deployment

Run immediately after every deployment and rollback, in UAT first, then production. About 10 minutes.

### 3.1 Automated checks (shell)

```bash
BASE=https://lrrms.example.internal          # or http://localhost
# 1. Health: app and DB up, right environment
curl -fsS $BASE/api/v1/health
# expect {"status":"ok","database":"ok","engine_version":"…","environment":"production"}

# 2. SPA served with security headers
curl -sI $BASE/ | grep -Ei 'HTTP/|content-security-policy|x-frame-options'

# 3. API docs hidden in production (expect 404)
curl -s -o /dev/null -w '%{http_code}\n' $BASE/api/docs

# 4. Auth works: a wrong password gives 401, not 500
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/api/v1/auth/login \
     -d 'username=smoke-test@example.invalid&password=wrong'

# 5. Containers healthy, migration at head
docker compose ps
docker compose exec backend alembic current     # shows "(head)"
```

Check 4 records one `LOGIN_FAILED` audit row; that is expected.

### 3.2 Manual checks (browser, with a test account per role)

| # | Check | Expected |
|---|---|---|
| 1 | Sign in as an admin | Dashboard loads with figures, no error banner |
| 2 | Open **Loan Accounts**, open one loan | List and detail load; schedule tab shows |
| 3 | Open the simulator on that loan, change the additional months | Figures recalculate within ~1 s |
| 4 | **Reports**: open one report, export to Excel | File downloads; an export row appears in **Audit** |
| 5 | Open an approved proposal, download the proposal PDF (head-office user) | PDF opens with the logo and no DRAFT watermark; file name ends `_FINAL.pdf` |
| 6 | **Settings → Branches** and **Schemes** load | Lists show production data |
| 7 | "Forgot password?" on the sign-in page (if SMTP is configured) | Email arrives within a few minutes with an https link to the right host |
| 8 | Sign in as a branch maker test user | Sees only their branch's loans |

In UAT also run one full workflow (save → submit → verify → approve → communicate → implement) and one small
bulk upload. **Do not** create test proposals or loans in production; if a check needs data, use a dedicated
test loan agreed with the business and record it.

### 3.3 After a restore or rollback
Also check that the most recent proposals and audit entries are the ones expected for the backup time, and
that a signed-acceptance file from before the backup still downloads.

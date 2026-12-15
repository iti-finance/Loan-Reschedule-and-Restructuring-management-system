# API reference (v1)

Base path: `/api/v1` (126 operations). Money values are decimal **strings**.

- **Machine-readable spec:** [openapi.json](openapi.json) (OpenAPI 3.1, every path, parameter and schema).
  Regenerate after API changes:
  `cd backend && python -c "import json; from app.main import app; json.dump(app.openapi(), open('../docs/openapi.json','w'), indent=2)"`
  (with `ENVIRONMENT=development` and a valid `CORS_ORIGINS`).
- **Interactive docs (Swagger UI):** `/api/docs` when `ENVIRONMENT` is not `production`; disabled in production.
- The table below is the human summary with the permission each endpoint needs.

## Authentication

All endpoints require `Authorization: Bearer <token>` except: `GET /health`, `POST /auth/login`,
`GET /auth/password-reset/options`, `POST /auth/forgot-password`, `POST /auth/reset-password/check`,
`POST /auth/reset-password`, `POST /auth/request-access`, `POST /auth/activate/check`, `POST /auth/activate`.

Sign in (OAuth2 password form; the `username` field carries the **email**):

```http
POST /api/v1/auth/login
Content-Type: application/x-www-form-urlencoded

username=maker1%40example.com&password=...
```

```json
200 OK
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer",
  "expires_in": 3600,
  "must_change_password": false,
  "user": { "id": 2, "username": "maker1", "full_name": "Priya Sharma", "email": "maker1@example.com",
            "role": { "...": "..." }, "branch": { "...": "..." }, "additional_branches": [],
            "permissions": ["loan:read", "..."], "is_active": true, "activation_pending": false }
}
```

Then send the token on every call, and refresh it before `expires_in` runs out while the user is active:

```http
GET /api/v1/loans?page=1&page_size=20
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
```
```http
POST /api/v1/auth/refresh
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
→ 200 {"access_token": "...", "token_type": "bearer", "expires_in": 3600}
```

Sign-in errors: `401 INVALID_CREDENTIALS`, `403 ACCOUNT_DISABLED`, `423 ACCOUNT_LOCKED`,
`429 TOO_MANY_ATTEMPTS`. Any request with an expired or revoked token gets `401 TOKEN_EXPIRED`; a missing
permission gets `403 FORBIDDEN`.

## Errors

Every error uses one envelope:

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "Invalid input", "details": [ {"field": "...", "message": "..."} ] } }
```

| HTTP | Typical `code` |
|---|---|
| 400 | `APP_ERROR`, `RESET_LINK_INVALID`, `INVITE_LINK_INVALID` |
| 401 | `INVALID_CREDENTIALS`, `TOKEN_EXPIRED`, `INVALID_TOKEN`, `INVALID_USER` |
| 403 | `FORBIDDEN`, `HEAD_OFFICE_ONLY`, `ACCOUNT_DISABLED` |
| 404 | `NOT_FOUND` |
| 409 | `CONFLICT`, `INVALID_TRANSITION`, `INVALID_STATE`, `INTEGRITY_ERROR` |
| 413 | `FILE_TOO_LARGE` |
| 422 | `VALIDATION_ERROR`, engine errors (`details.field`, `details.minimum`), `WEAK_PASSWORD`, `REMARKS_REQUIRED`, `BRANCH_INACTIVE` |
| 423 | `ACCOUNT_LOCKED` |
| 429 | `TOO_MANY_ATTEMPTS` |
| 500 | `INTERNAL_ERROR` (details only in the server log; quote the `X-Request-ID` response header) |

Every response carries `X-Request-ID`. Send your own `X-Request-ID` header to correlate with your logs.

## Endpoints

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | /health | – | DB connectivity, engine version |
| POST | /auth/login | – | Form `username` (carries the user's **email**, per the OAuth2 field name), `password` → JWT, user, `must_change_password`. An active login returns HTTP 409 (`ACTIVE_SESSION`). After confirmation, repeat the form with `replace_session` set to the returned `error.details.session_id`. |
| GET | /auth/me | any | Current user and permissions |
| POST | /auth/change-password | any | `{current_password, new_password}` |
| POST | /auth/logout | any | End the active session and record logout |
| GET | /masters/branches, /masters/products, /masters/states, /masters/roles, /masters/users | any | Lookups |
| POST | /masters/branches, /masters/products | user:manage | Create masters (a branch's state is added to the State master) |
| GET/POST | /settings/branches | user:manage | Branch master with loan and user counts / add a branch (`code`, `name`, `state`, optional `region`; a new state is added to the State master) |
| PATCH/DELETE | /settings/branches/{id} | user:manage | Edit name, state, region, `is_active` (the code is fixed) / delete (refused while loans or users use it). An inactive branch keeps its loans and users but gets no new ones (422 BRANCH_INACTIVE on new loans, loan uploads and user assignment) |
| POST | /settings/branches/bulk-delete | user:manage | `{ids}` ("Delete all"): deletes each branch not used by loans or users; returns `deleted` codes and `skipped` with the reason |
| GET | /settings/branches/template.xlsx | user:manage | Upload template pre-filled with the current branches, plus How-to-fill and States sheets |
| POST | /settings/branches/upload | user:manage | Multipart `file` (xlsx/csv, up to 2,000 rows): a new code adds a branch, an existing code updates it. Returns `created`, `updated`, `unchanged` and `skipped` rows with the reason |
| GET/POST | /settings/products, /settings/states | user:manage | Settings: list (with loan / branch usage counts) and add |
| PATCH/DELETE | /settings/products/{id}, /settings/states/{id} | user:manage | Edit (product code is fixed; state rename updates its branches) / delete (refused while in use by loans, branches or draft/active scheme versions) |
| GET/POST | /users | user:manage | List / create users. `branch_id` = home branch, null = head office; a branch-restricted role needs a branch. `additional_branch_ids` = other branches the user covers (branch users only; returned as `additional_branches`). A branch-restricted user sees and maintains the loans, proposals and reports of the home and additional branches |
| GET | /users/bulk-template.xlsx | user:manage | Excel template for bulk user creation (with Roles, Branches and How-to-fill sheets) |
| POST | /users/bulk-upload | user:manage | Multipart `file` (xlsx/csv, up to 500 rows) and `delivery` = invite \| password. Creates each valid row; returns `created` (with a one-off `temporary_password` per user when delivery=password) and `skipped` rows with the reason |
| PATCH | /users/{id} | user:manage | Update role, branch, additional branches (left out = unchanged; moving to head office clears them), active flag; reset password |
| GET | /permissions | user:manage | All permission codes with descriptions; `head_office_only` marks those that work for head office users only (proposal:generate). A branch-restricted role cannot hold them (422 HEAD_OFFICE_PERMISSION on create / edit) |
| GET/POST | /roles | user:manage | List roles (permissions, user count, branch restriction) / create a role |
| PATCH/DELETE | /roles/{id} | user:manage | Edit name, description, branch restriction, permissions / delete an unassigned role. ADMIN always holds every permission and cannot be changed or deleted |
| GET | /system-config ; PUT /system-config/{key} | scheme:manage | Key/value configuration |
| GET | /audit-logs?action=&entity_type=&entity_id=&user=&since=&until= | audit:view | Paginated audit trail, newest first. action, entity_type and user take comma-separated lists; since/until are ISO times (until exclusive). Each item carries `entity_label` (e.g. the user's name, the simulation ref) when the entity still exists |
| GET | /audit-logs/facets | audit:view | Values for the audit filters: actions and entity types that occur, users (username, full_name) |
| GET | /audit-logs/export.csv | audit:view | Same filters as the list; CSV of up to 100,000 rows with a changed-fields column. Recorded as AUDIT_EXPORTED |
| GET | /loans?search=&branch_id=&product_id=&page=&page_size= | loan:read | Paginated loans |
| GET | /loans/{id} | loan:read | Loan detail |
| POST | /loans | loan:write | Manual entry (full validation) |
| PUT | /loans/{id} | loan:write | Update (audited old→new) |
| GET | /loans/{id}/schedule | loan:read | Actual schedule and validation notes |
| PUT | /loans/{id}/schedule | loan:write | Replace actual schedule (JSON rows) |
| POST | /loans/{id}/schedule/upload | loan:upload | Upload actual schedule (.csv/.xlsx) |
| GET | /uploads/templates/{loans\|schedule} | loan:read | Excel templates |
| POST | /uploads/loans | loan:upload | Multipart `file`, `update_existing` → row-wise validation |
| POST | /uploads/{id}/process | loan:upload | Import valid rows (background) |
| GET | /uploads ; /uploads/{id} | loan:upload | History / detail with row results |
| GET | /schemes?scheme_type= | any | Schemes with all versions |
| GET | /schemes/active-versions | any | Active versions for simulation |
| POST | /schemes | scheme:manage | Create scheme and draft v1 |
| POST | /schemes/{id}/versions | scheme:manage | New draft version |
| PUT | /schemes/versions/{vid} | scheme:manage | Edit a draft (active versions immutable) |
| POST | /schemes/versions/{vid}/activate | scheme:manage | Activate (retires the previous version) |
| POST | /schemes/{id}/status | scheme:manage | Enable or disable a scheme |
| POST | /simulations/preview | simulation:create | Three-column recalculation (not saved) |
| POST | /simulations/preview/schedules.xlsx \| .pdf | simulation:create | Same body as preview; downloads Existing + each proposed schedule (Excel adds a Summary sheet) |
| POST | /simulations | simulation:create | Save proposal (DRAFT) |
| GET | /simulations?status=&scheme_type=&loan_account_id=&loan_number=&search=&mine=&queue=checker\|approver&date_from=&date_to=&branch_id=&state=&product_id=&dpd_bucket=&attention=&returned= | simulation:read | List. `loan_number` matches any part of the loan account number, ignoring case (e.g. `433948`); `search` matches any part of the loan account number, the borrower's name or the proposal reference. Both also narrow the tab counts and the bulk "select all". Each item carries `superseded_by`: the reference of an approved later revision that replaces it (also on `GET /simulations/{id}`); superseded proposals are refused for COMMUNICATE and IMPLEMENT (`SUPERSEDED`, 409) and left out of their "select all". Dates select by creation day; `attention` is a dashboard action-centre key (stale_approvals, awaiting_signed_copy, ready_to_implement, lms_mismatch, drafts_with_violations) and lists exactly the proposals that item counts |
| GET | /simulations/{id} | simulation:read | Full detail and `allowed_actions` |
| GET | /simulations/{id}/verify | simulation:read | Independent recomputation |
| PUT | /simulations/{id}/explanation | simulation:create (maker) | Edit borrower text (DRAFT only) |
| POST | /simulations/{id}/revise | simulation:create | Controlled revision (new simulation) |
| POST | /simulations/{id}/workflow | per action | `{action, remarks, implementation_reference}` |
| GET | /simulations/{id}/proposal.pdf | proposal:generate | Borrower proposal (DRAFT watermark until approved). Head office users only (no home branch); branch users get 403 HEAD_OFFICE_ONLY |
| GET | /simulations/{id}/schedules.xlsx \| .pdf | simulation:read | Existing and proposed schedules |
| GET | /dashboard?filters | dashboard:view | KPIs (with the previous period of equal length when `date_from` is set), workflow pipeline, action centre, DPD / branch / state / product breakdowns, monthly trend, 12-month KPI sparklines, borrower-impact points (latest 500), and `my_work`: the caller's own queues by permission (returned / drafts / to communicate, checker queue, approval queue), each with the list parameters that show exactly what it counts and `overdue`, how many have waited in that queue over 7 days (timed from submission, approval, communication or the last action as fits the queue; null for drafts). Takes the same filters as reports; the action centre and `my_work` ignore them where noted (action centre: dates; my_work: all) |
| GET | /reports | report:view | Report catalogue |
| GET | /reports/{code}?filters | report:view | Paginated report |
| GET | /reports/{code}/export?fmt=xlsx\|pdf&filters | report:export | Export (audited). REPAYMENT_SCHEDULES is Excel only, up to 150,000 rows; others up to 50,000 |
| GET | /repayment-schedules/loans?q= | simulation:read | Loans with an approved proposal (approved, communicated, implemented) matching the loan number or borrower; each with its approved proposals, latest first |
| GET | /repayment-schedules/approved?q=&scheme_type=&status=&branch_id=&date_from=&date_to=&page=&page_size=&numbers_only= | simulation:read | Rescheduled / restructured loans to pick from: one row per loan with its latest approved proposal; dates filter the approval date. `numbers_only=true` returns `{total, loan_account_numbers}` (at most 2,000) for "select all matching" |
| GET | /repayment-schedules/template.xlsx | simulation:read | Template: one column "Loan account number" |
| POST | /repayment-schedules/check (multipart `file`) | simulation:read | Reads up to 2,000 loan numbers; returns `found` (latest approved proposal per loan), `no_approved` (with reason), `not_found` (or outside the user's branches), `rows`, `repeated` |
| POST | /repayment-schedules/check-pasted | simulation:read | Body `{text}`: loan numbers pasted one per line or separated by commas, semicolons or spaces; same answer as /check |
| POST | /repayment-schedules/download | simulation:read | Body `{loan_account_numbers, include_existing, format: xlsx\|zip, layout: single\|per_loan}`. Excel: Summary + Schedules (or one sheet per loan, max 500) + Not included; ZIP: one PDF per loan (max 500) + not_included.csv. Audited as SCHEDULES_DOWNLOADED |
| GET | /reports/bulk-runs | report:view | Bulk simulation runs with saved proposals (id, batch_ref, name, proposals), for the `batch_id` filter |
| POST | /auth/refresh | any | New token for a still-valid one (sliding session) |
| GET | /auth/password-reset/options | – | `{enabled, minutes, invites, request_access}`: what the sign-in page offers |
| POST | /auth/forgot-password | – | `{email}` → same answer whether or not the account exists; emails a one-time link |
| POST | /auth/reset-password/check ; /auth/reset-password | – | `{token}` / `{token, new_password}`; a reset lifts a lockout and ends all sessions |
| POST | /auth/request-access | – | Request an account (pending admin approval) |
| POST | /auth/activate/check ; /auth/activate | – | Validate an invitation link / set the first password |
| GET | /access-requests ; /access-requests/count | user:manage | Pending and decided access requests |
| POST | /access-requests/{id}/approve ; /reject | user:manage | Approve (role, branch, delivery invite \| password) / reject with reason |
| POST | /users/{id}/invite | user:manage | Resend the invitation to a user who has not signed in yet |
| GET | /loans/counts ; /loans/export | loan:read | Tab counts / Excel export of the Loan Accounts list (same filters) |
| DELETE | /loans/{id} ; POST /loans/bulk-delete | loan:delete | Soft delete (one / several, each checked). Creating or uploading the same loan number later creates a new record and status. |
| POST | /uploads/schedules | loan:upload | Bulk repayment schedules (LMS extract), validated per loan |
| DELETE | /uploads ; /uploads/{id} | loan:upload | Clear upload history (imported data stays) |
| PUT/DELETE | /schemes/{id} | scheme:manage | Edit / delete a scheme |
| POST | /simulations/selection-summary | workflow:check + workflow:approve + workflow:override_segregation (admin) | KPIs of the ticked proposals, incl. what a bulk approval would skip and why |
| POST | /simulations/bulk-approve | workflow:check + workflow:approve + workflow:override_segregation (admin) | Take each proposal through VERIFY and APPROVE; skips with reasons |
| POST | /simulations/bulk-workflow | per action | COMMUNICATE several approved proposals, or IMPLEMENT several under one LMS reference |
| POST | /simulations/implement-template.xlsx | workflow:implement | Excel of the selected proposals with an empty `LMS_Reference` column |
| POST | /simulations/bulk-implement-upload | workflow:implement | Upload the filled template; implements each row with a reference |
| POST | /simulations/{id}/signed-acceptances | workflow:submit or workflow:implement | Upload the borrower-signed copy (PDF/JPG/PNG, ≤ 10 MB) once approved; re-uploads are new versions |
| GET | /simulations/{id}/signed-acceptances/{doc_id} | simulation:read | Download a signed copy |

Report filters also take `batch_id` (comma-separated bulk run ids: proposals saved from those runs). `REPAYMENT_SCHEDULES` lists one row per instalment of each saved proposal's proposed schedule; `include_existing=true` adds the current loan's schedule (column "Schedule" = Existing / Proposed).

Report codes are listed below. The filters they accept are `date_from`, `date_to`,
`branch_id`, `state`, `product_id`, `scheme_type`, `dpd_bucket` (0, 1-30, 31-60, 61-90,
90+), `loan_account_number`, `status`, `maker_id` and `approver_id`.
- `RESCHEDULING_REGISTER`
- `RESTRUCTURING_REGISTER`
- `PENDING_APPROVAL`
- `APPROVED_CASES`
- `EMI_REDUCTION`
- `ADDITIONAL_INTEREST`
- `BRANCH_PERFORMANCE`
- `PRODUCT_PERFORMANCE`
- `BORROWER_BENEFIT`
- `SCHEME_PORTFOLIO`

### Example: preview

```json
POST /api/v1/simulations/preview
{
  "loan_account_id": 1,
  "rescheduling_scheme_version_id": 1,
  "rescheduling": { "tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12 },
  "restructuring_scheme_version_id": 2,
  "restructuring": { "tenure_mode": "PROPOSED_EMI", "proposed_emi": "15000" }
}
```

The response contains:
- `existing`: a scenario with its schedule
- `rescheduling` and `restructuring`, each containing `proposed`, `comparison` (metrics with BENEFIT/COST/NEUTRAL and a verdict), `benefit` and `explanation`

## Bulk (multi-loan) simulation

All endpoints need the `simulation:bulk` permission. Saving results as proposals also needs `simulation:create`, and submitting needs `workflow:submit`. Branch-restricted users always work only on their own branch's loans and see only the batches they created.

| Method | Path | Purpose |
|---|---|---|
| GET | `/simulation-batches/filter-options` | Values in the loan book for the criteria dropdowns (manufacturers, NPA flags, NACH, ...) |
| POST | `/simulation-batches/match` | Body: `LoanCriteria`. Number of loans, total POS / overdue, DPD mix, first 50 loans |
| POST | `/simulation-batches` | Queue a batch (`202`); runs in the background. Poll `GET /simulation-batches/{id}` |
| GET | `/simulation-batches` | Batch history (paged) |
| GET | `/simulation-batches/{id}` | Status and progress (`processed_loans` / `total_loans`), counts |
| GET | `/simulation-batches/{id}/summary` | Totals, per scheme, by DPD bucket, by branch, top reasons for ineligibility |
| GET | `/simulation-batches/{id}/items` | Per-loan results; filters `outcome`, `search`, `dpd`, `scheme_version_id`, `saved`, `reason` |
| GET | `/simulation-batches/{id}/items/{item_id}` | One loan's full result (comparison, explanation, schedules), recomputed from the live loan |
| GET | `/simulation-batches/{id}/export.xlsx` | Summary sheet + one row per loan and scheme |
| POST | `/simulation-batches/{id}/promote` | Save eligible results as DRAFT proposals: `{"item_ids": [...]}` or `{"all_eligible": true}`. At most `BATCH_ACTION_LIMIT` per call; repeat while `remaining > 0` |
| POST | `/simulation-batches/{id}/submit` | Submit the batch's saved DRAFT proposals to the checker (normal workflow rules apply to each) |
| GET/POST | `/simulation-criteria-presets` | Saved criteria, shared across the organisation |
| PUT/DELETE | `/simulation-criteria-presets/{id}` | Only the creator or an administrator |

`LoanCriteria` (every field optional): `loan_ids`, `loan_numbers`, `pos_min/max`, `overdue_min/max`, `emi_min/max`, `dpd_min/max`, `dpd_buckets` (`0`, `1-30`, `31-60`, `61-90`, `90+`), `emis_paid_min/max`, `emis_pending_min/max`, `vintage_min/max` (months since disbursement), `rate_min/max`, `states`, `branch_ids`, `product_ids`, `manufacturers`, `vehicle_conditions`, `npa_flags`, `npa_sub_classes`, `nach_flags`, `exclude_in_progress`, `exclude_restructured`, `exclude_flagged` (the last three default to `true`).

Scheme modes: `SINGLE` (one version), `COMPARE` (every version on every loan), `AUTO` (the first version in the given order that the loan qualifies for).

Parameters are relative, so one template fits loans of any size: `ADDITIONAL_TENURE` (`additional_tenure`), `PROPOSED_EMI` (`proposed_emi_pct` of the current EMI, rounded to the rupee), `REDUCED_EMI_PERIOD` (`reduced_emi_pct`, `reduced_emi_months`), `MORATORIUM` (`moratorium_months`, `moratorium_emi_basis`, optional `additional_tenure`, or `proposed_emi_pct` for `CUSTOM`), `MATURITY_DATE` (`maturity_extension_months` on the current maturity, or a fixed `proposed_maturity_date`), `KEEP_TENURE`.

```json
POST /api/v1/simulation-batches
{
  "name": "Dec drive - 61-90 DPD",
  "criteria": { "dpd_buckets": ["61-90"], "pos_min": "200000", "states": ["Maharashtra"] },
  "scheme_mode": "AUTO",
  "scheme_version_ids": [1, 2],
  "params": { "tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12 }
}
```

When a result is saved, the loan is simulated again on its current data. A loan that changed after the batch ran, now has a proposal in progress, or no longer meets the scheme rules is skipped, with the reason recorded on the item.

# Security overview

## 1. Authentication

| Aspect | Implementation |
|---|---|
| Sign-in | Email (case-insensitive) + password → `POST /api/v1/auth/login` (OAuth2 password form; the `username` field carries the email) |
| Session token | JWT, HS256, signed with `JWT_SECRET_KEY`; claims `sid` (active session ID), `sub` (username), `role`, `iat`, `iat_ms`, `exp`. Lifetime `ACCESS_TOKEN_EXPIRE_MINUTES` (60). The SPA slides it with `POST /auth/refresh` while the user is active |
| Concurrent sign-in | One active login per account. A second sign-in prompts for confirmation before replacing it. Logout and password reset release the session. |
| Token storage (browser) | `sessionStorage` (cleared when the tab closes); sent as `Authorization: Bearer …`. No cookies, so no CSRF exposure |
| Per-request checks | Signature, expiry and matching active session ID; user exists, is active and not deleted; token issued after `users.tokens_valid_after` (a password reset ends every earlier session) |
| Passwords | bcrypt, cost 12. Policy: ≥ 8 characters with upper, lower, digit and special character; must differ from the current one; forced change at first sign-in and after 90 days |
| Brute force | Per account: 5 failures → locked 15 min (HTTP 423). Per IP: 20 failures in 15 min → HTTP 429 for that address (real client IPs via Nginx; behind a load balancer see [KNOWN_ISSUES.md](KNOWN_ISSUES.md) #2). Failures are recorded even for unknown emails |
| Account creation | Only by an admin, directly or by approving a "Request access" submission. First password from an emailed one-time invitation (valid 48 h) or a temporary password that must be changed |
| Password reset | One-time emailed link, valid 30 min, only its SHA-256 stored, max 3 per account per hour. Public endpoints answer identically for known and unknown emails and send mail after responding (no account enumeration by message or timing) |
| Not provided | SSO / LDAP / Active Directory, multi-factor authentication, session list |

## 2. Authorization

Role-based: each role holds a set of permissions, checked on every endpoint (`require_permission` in
`backend/app/api/deps.py`); the UI hides what a user cannot do, but the API is the enforcement point.

| Permission | Maker | Checker | Approver | Admin |
|---|:-:|:-:|:-:|:-:|
| `loan:read` | ✓ | ✓ | ✓ | ✓ |
| `loan:write`, `loan:upload` | ✓ | | | ✓ |
| `loan:delete` | | | | ✓ |
| `simulation:create`, `simulation:bulk` | ✓ | | | ✓ |
| `simulation:read` | ✓ | ✓ | ✓ | ✓ |
| `workflow:submit` (submit, communicate) | ✓ | | | ✓ |
| `workflow:check` | | ✓ | | ✓ |
| `workflow:approve`, `workflow:implement` | | | ✓ | ✓ |
| `workflow:override_segregation` | | | | ✓ |
| `proposal:generate` (admin can grant to Maker) | | ✓ | ✓ | ✓ |
| `report:view`, `dashboard:view` | ✓ | ✓ | ✓ | ✓ |
| `report:export` | | ✓ | ✓ | ✓ |
| `scheme:manage`, `user:manage`, `audit:view` | | | | ✓ |

These are the seeded defaults; admins can change roles in **Users → Roles** (ADMIN always keeps every
permission).

Additional rules:
- **Branch scope:** users of a `branch_restricted` role (Maker) see only loans, proposals and reports of their
  home branch plus any assigned additional branches. Every query applies this filter.
- **Segregation of duties:** a proposal's maker cannot check or approve it, and its checker cannot approve it.
  Only the admin override permission bypasses this, and every bypass is flagged `segregation_override` in the audit log.
- **Approval limit:** approval is blocked above the scheme's authority limit.
- **Head-office-only:** the borrower proposal PDF can be generated only by users without a home branch.

## 3. Sensitive data stored

| Data | Where | Classification (suggested) |
|---|---|---|
| Borrower name, customer ID, mobile number | `borrowers` | Personal data |
| Loan details: amounts, rates, DPD, NPA flags, vehicle registration, dealer | `loan_accounts`, `loan_schedules`, `loan_overdue_components`, `simulations.input_snapshot` | Confidential + personal |
| Borrower-signed proposal scans (signature, possibly ID details) | files under `/app/storage/uploads/signed`, metadata in `signed_acceptances` | Personal, high sensitivity |
| Proposal PDFs | `/app/storage/outputs` | Personal |
| Employee name, email, employee code, designation | `users`, `access_requests` | Personal (staff) |
| Password hashes (bcrypt), reset/invite token hashes (SHA-256) | `users`, `password_reset_tokens` | Secret |
| IP address and browser user agent of every audited action | `audit_logs` | Personal (staff) |
| DB dumps (contain all the above) | `./backups` and off-server copies | As the most sensitive content |

## 4. How it is protected

| Layer | Control | Status |
|---|---|---|
| In transit, browser ↔ server | TLS | **Must be added at deployment** (load balancer or Nginx); the repo serves HTTP only |
| In transit, inside the host | Private Docker network; DB and API ports not published | In place |
| In transit, SMTP | STARTTLS | In place when `SMTP_STARTTLS=true` |
| At rest, DB / files / backups | Encrypted disks or volumes | **Infrastructure responsibility**: no application-level encryption |
| Secrets | Environment only; production refuses a weak JWT key; `.env` excluded from git and images | In place; move values to a secrets manager |
| Input validation | Pydantic schemas with cross-field checks; engine validation; uploads: extension allow-list, 10 MB, magic-byte check, row limits, parsed in memory, SHA-256 recorded | In place |
| SQL injection | SQLAlchemy parameterised queries | In place |
| Browser hardening | CSP (`default-src 'self'`, no inline scripts), `X-Frame-Options DENY`, `nosniff`, `Referrer-Policy same-origin`, `Cache-Control no-store` on API responses | In place; add HSTS with TLS |
| CORS | Explicit origin allow-list | In place |
| API surface | OpenAPI/Swagger UI disabled when `ENVIRONMENT=production` | In place |
| Containers | Backend runs as non-root UID 10001; `branding` mounted read-only | In place |
| Audit | Every create/update of loans, schedules, schemes, users, configuration, workflow actions, explanation edits, PDF generation, exports, sign-ins and password events, with old/new values, IP and user agent; DB trigger makes it append-only | In place |
| Exports | `report:export` / `audit:view` permission, row caps, every export audited | In place |

## 5. Compliance

The code does not encode a compliance regime. The business owner and Compliance should confirm which apply.
For an Indian NBFC these are likely:

- **RBI requirements for NBFCs**, including the IT governance / IT framework directions, the outsourcing
  guidelines (if hosting or operations are outsourced), the fair practices code and the circulars on
  restructuring/resolution and penal charges. Business-rule questions are in [ASSUMPTIONS.md](ASSUMPTIONS.md).
- **Digital Personal Data Protection Act, 2023 (DPDP)**: purpose limitation, security safeguards, breach
  notification and a defined **retention period** (not yet decided; see ASSUMPTIONS.md question 11). There is
  no automated purge today.
- The organisation's information-security policy: VAPT before go-live, access reviews, log retention.

## 6. Gaps and recommendations

1. Add TLS and HSTS before any real data is loaded.
2. If a load balancer is in front of Nginx, configure `set_real_ip_from` ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #2),
   so audit IPs and IP limits stay meaningful.
3. Encrypt data, storage and backup volumes, and restrict who can read `./backups`.
4. Consider SSO (Azure AD / LDAP) and MFA for admin and approver roles.
5. `/api/v1/health` is unauthenticated and reveals the environment name and engine version. That is low
   risk, but restrict it to the internal network if policy requires.
6. Run a VAPT and a dependency/image scan (see [DEPLOYMENT.md](../DEPLOYMENT.md#3-cicd)) before go-live.
7. Decide the data retention period and implement archiving/purging.
8. Do not hand over developer artefacts: `backups/*.dump`, `backend/storage/`, and `backend/.env` in the
   working folder contain data and local credentials.

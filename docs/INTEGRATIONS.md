# Third-party integrations

LRMS has very few external dependencies. At runtime it talks only to its own PostgreSQL database and,
optionally, an SMTP relay. It makes no calls to internet APIs, CDNs, analytics or font services.

Account owners are not recorded in the code. The deployment team fills in the **Owner** column with the
business owner (see [CONTACTS.md](CONTACTS.md)).

| Service | Used for | Runtime / build | Account owner | Credentials location | Limits / costs |
|---|---|---|---|---|---|
| **SMTP relay** (corporate mail, or a provider such as Microsoft 365 / SES / SendGrid) | Password-reset links, account invitations, access-request rejection notices | Runtime, optional | _to fill_ | `SMTP_USER`, `SMTP_PASSWORD` in the secrets manager → server `.env` | App-side: 3 reset emails per account per hour; 5 access requests per IP per hour. Provider limits: _to fill_. Volume is low (a few emails per user per year) |
| **LMS** (loan management system) | Source of loan data and repayment schedules; target of implementation | **No live connection.** Data in: CSV/XLSX uploads (`/uploads/loans`, `/uploads/schedules`, per-loan schedule upload). Data out: users change the loan in the LMS and record the LMS reference in LRMS (single, or bulk via the implement template) | _to fill_ (LMS owner) | none | Upload limits: 10 MB per file, 20,000 loan rows, 150,000 schedule rows |
| **PostgreSQL 16** | Application database | Runtime | Infrastructure / DBA team | `POSTGRES_PASSWORD` in the secrets manager | Open source; no licence cost |
| **Docker Hub** (`python:3.12-slim`, `node:22-alpine`, `nginx:1.27-alpine`, `postgres:16-alpine`) | Base images | Build | Platform team | Registry credentials if a mirror/proxy is used | Anonymous pulls are rate-limited by Docker Hub; use an internal mirror |
| **PyPI** | Python packages (`backend/requirements.txt`, pinned versions) | Build | Platform team | none (or the mirror's) | Free |
| **npm registry** | Frontend packages (`frontend/package-lock.json`) | Build | Platform team | none (or the mirror's) | Free |
| **Debian package mirrors** | `fonts-dejavu-core`, `libpq5` in the backend image | Build | Platform team | none | Free |

## Notes per integration

### SMTP
- Code: `backend/app/services/mailer.py` (send), `backend/app/services/account_links.py` (links, `send_quietly`).
- Emails are sent **after** the HTTP response (background task). A failure is logged (`lrrms.mail` /
  `account_links` loggers) and is not shown to the user; the admin can resend an invitation.
- Without `SMTP_HOST`: in `development` the email text is written to the backend log; in `uat`/`production`
  the "Forgot password?" option is hidden, and admins create users with a temporary password instead.
- Connection: plain SMTP to `SMTP_HOST:SMTP_PORT`, `STARTTLS` when `SMTP_STARTTLS=true`, login only if
  `SMTP_USER` is set, 20-second timeout. Implicit TLS (port 465) is **not** supported.
- The sending domain needs SPF/DKIM for `SMTP_FROM`, or emails may land in spam.

### LMS
- Upload formats and validation rules: the downloadable templates (`GET /uploads/templates/loans|schedule`,
  `GET /repayment-schedules/template.xlsx`) and the samples in `sample_data/`.
- Planned (not built): an LMS `LoanSource` adapter and an implementation hand-off. See
  [ARCHITECTURE.md](ARCHITECTURE.md#10-scaling-and-future-work) and [ASSUMPTIONS.md](ASSUMPTIONS.md) question 9.

### Not used
No SSO/LDAP/Active Directory, no SMS/WhatsApp gateway, no payment gateway, no e-sign provider, no object
storage, no external monitoring SDK. Adding any of these is new development.

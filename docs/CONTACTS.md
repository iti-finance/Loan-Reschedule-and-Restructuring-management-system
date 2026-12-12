# Ownership and contacts

Fill in names, teams and contact channels during the handover meeting, and keep this page up to date.
Use role mailboxes or team channels where possible rather than personal addresses.

## Who to ask

| Area | Covers | Owner (name / team) | Backup | Contact |
|---|---|---|---|---|
| Business owner | Scope, priorities, go-live sign-off, data retention | _to fill_ | _to fill_ | _to fill_ |
| Credit / Risk policy | Scheme rules, approval matrix, eligibility ([ASSUMPTIONS.md](ASSUMPTIONS.md)) | _to fill_ | | |
| Compliance | RBI requirements, DPDP, audit requirements | _to fill_ | | |
| Application development | Backend, frontend, calculation engine, migrations | _to fill_ | | |
| Calculation methodology | Engine results, rounding, disputes on figures ([CALCULATION_METHODOLOGY.md](CALCULATION_METHODOLOGY.md)) | _to fill_ | | |
| Deployment / platform | Servers, Docker, CI/CD, DNS, TLS certificates | _to fill_ | | |
| Database administration | PostgreSQL, backups, restores | _to fill_ | | |
| Information security | Access reviews, VAPT, incident response | _to fill_ | | |
| Email (SMTP relay) | Relay access, sender domain (SPF/DKIM) | _to fill_ | | |
| LMS team | Loan/schedule extracts, LMS references | _to fill_ | | |
| Application administrators (LRMS Admin role) | Users, roles, branches, schemes in the app | _to fill_ | | |
| First-line support | User questions, password issues | _to fill_ | | |

## Who has access to what

| Asset | Access type | Who | How granted / reviewed |
|---|---|---|---|
| Source code repository | read / write / admin | _to fill_ | |
| CI/CD pipeline | run / approve production deploy | _to fill_ | |
| Container registry | push / pull | _to fill_ | |
| Production server (SSH, Docker) | admin | _to fill_ | |
| UAT server | admin | _to fill_ | |
| Secrets manager entries (`POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `SMTP_PASSWORD`, `SEED_DEFAULT_PASSWORD`, TLS key) | read / rotate | _to fill_ | |
| Database (psql) | read-only / read-write | _to fill_ | |
| Backups (`./backups` and off-server copies) | read / restore | _to fill_ | |
| LRMS Admin role in the app | full application admin | _to fill_ | Review quarterly in **Users** |
| SMTP relay account | config | _to fill_ | |
| DNS and TLS certificate | manage / renew | _to fill_ | Certificate expiry: _to fill_ |

## Escalation

| Severity | Example | Response | Escalate to |
|---|---|---|---|
| P1 | LRMS down, data loss, security incident | _to fill_ | _to fill_ |
| P2 | One feature broken (uploads, PDFs, email) | _to fill_ | _to fill_ |
| P3 | Cosmetic, single-user issue | _to fill_ | _to fill_ |

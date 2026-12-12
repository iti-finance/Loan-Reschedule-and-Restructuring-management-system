# LRMS handover documentation

Start with the top-level [README](../README.md), then [DEPLOYMENT.md](../DEPLOYMENT.md). Read
[KNOWN_ISSUES.md](KNOWN_ISSUES.md) before the first deployment.

| # | Document | Contents |
|---|---|---|
| 1 | [README](../README.md) | What LRMS does, prerequisites, running locally |
| 2 | [ARCHITECTURE.md](ARCHITECTURE.md) | Tech stack and versions, components, how they communicate, architecture diagram, workflow state machine |
| 3 | [APPLICATION_FLOW.md](APPLICATION_FLOW.md) | Roles, user journeys, request lifecycle (sequence diagram), business processes |
| 4 | [DATABASE.md](DATABASE.md) | Overview ER diagram, relationships, constraints, migrations, seed data |
| 4a | [DATABASE_REFERENCE.md](DATABASE_REFERENCE.md) | Generated: per-domain ER diagrams; every table's columns, types, nullability, defaults, keys, indexes |
| 5 | [DEPLOYMENT.md](../DEPLOYMENT.md) | Build, CI/CD, first deployment, upgrades, rollback, hosting/domains/TLS |
| 6 | [ENVIRONMENT.md](ENVIRONMENT.md) | Every environment variable and config file, secrets inventory |
| 7 | [INFRASTRUCTURE.md](INFRASTRUCTURE.md) | Server and container sizing, DB sizing, storage, ports, firewall, external services |
| 8 | [API.md](API.md) + [openapi.json](openapi.json) | Authentication, errors, endpoint reference with permissions, examples; OpenAPI 3.1 spec |
| 9 | [INTEGRATIONS.md](INTEGRATIONS.md) | SMTP, LMS, registries: purpose, owner, credentials, limits |
| 10 | [RUNBOOK.md](RUNBOOK.md) | Logs, health checks, monitoring, backup/restore, restarts, common errors and fixes |
| 11 | [SECURITY.md](SECURITY.md) | Authentication, authorization matrix, sensitive data, protections, compliance, gaps |
| 12 | [TESTING.md](TESTING.md) | Test suites and how to run them, smoke tests after each deployment |
| 13 | [KNOWN_ISSUES.md](KNOWN_ISSUES.md) | Open issues, tech debt, workarounds, planned fixes |
| 14 | [CONTACTS.md](CONTACTS.md) | Ownership, access, escalation (to be filled in at handover) |
| – | [CALCULATION_METHODOLOGY.md](CALCULATION_METHODOLOGY.md) | Financial formulas, rounding, rescheduling vs restructuring |
| – | [ASSUMPTIONS.md](ASSUMPTIONS.md) | Implementation assumptions and business questions to confirm before go-live |

## Keeping the docs in sync

| When you change… | Update |
|---|---|
| A model / migration | Run `python -m scripts.db_reference` (rewrites DATABASE_REFERENCE.md); update the migration table in DATABASE.md |
| An endpoint | Regenerate `openapi.json` (command in API.md); update the API.md table |
| A setting in `config.py` or `docker-compose.yml` | ENVIRONMENT.md |
| Dockerfiles, compose, Nginx | DEPLOYMENT.md, INFRASTRUCTURE.md, ARCHITECTURE.md |
| Fixing a known issue | KNOWN_ISSUES.md (and remove its workaround from RUNBOOK.md) |

Diagrams are Mermaid code blocks; they render on GitHub/GitLab/Azure DevOps and in VS Code's Markdown preview.

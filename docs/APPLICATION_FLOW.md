# Application flow

How users move through LRMS, how one request travels from the browser to the database and back, and the
key business processes. Diagrams are Mermaid; they render on GitHub, GitLab, Azure DevOps and in VS Code.

## 1. Users and roles

| Role | Typical user | Can do (seeded permissions) | Data scope |
|---|---|---|---|
| **Maker** | Branch collections officer | Load loans (manual or bulk), run single and bulk simulations, save and submit proposals, mark approved proposals communicated, upload the borrower-signed copy | Own home branch plus any additional assigned branches (`branch_restricted`) |
| **Checker** | Credit analyst (head office) | Verify submitted proposals or return them with remarks; download proposal PDFs; export reports | All branches |
| **Approver** | Regional credit manager | Approve or reject verified proposals; record LMS implementation; download proposal PDFs; export reports | All branches |
| **Admin** | IT / business administrator | Everything, including users, roles, masters, schemes, system configuration, audit log, bulk approve; may override maker/checker/approver segregation (flagged in audit) | All branches |

Administrators can create more roles from **Users → Roles**. The permission list is in
[SECURITY.md](SECURITY.md#2-authorization).

## 2. User journeys

### 2.1 Getting an account and signing in

```mermaid
flowchart TD
    A[New employee opens LRMS] --> B{Has an account?}
    B -- No --> C[Request access form<br/>POST /auth/request-access]
    C --> D[Admin sees pending request<br/>Users → Access requests]
    D -- Approve: choose role + branch --> E[Account created]
    D -- Reject --> R[Rejection email, if SMTP set]
    E --> F{Delivery}
    F -- Invite --> G[Email with one-time link<br/>valid INVITE_LINK_HOURS]
    F -- Temporary password --> H[Admin passes it on]
    G --> I[Set own password<br/>POST /auth/activate]
    H --> J[Sign in, forced to change password]
    B -- Yes --> K[Sign in with email + password<br/>POST /auth/login]
    I --> K
    J --> L[Dashboard]
    K --> M{Password expired<br/>or first login?}
    M -- Yes --> J
    M -- No --> L
    K -. forgot password .-> N[POST /auth/forgot-password<br/>emailed link, valid PASSWORD_RESET_MINUTES]
    N --> O[POST /auth/reset-password<br/>ends all existing sessions]
    O --> K
```

Admins can also create users directly (**Users → New user** or the bulk user upload).

### 2.2 Single-loan proposal (the core journey)

```mermaid
flowchart TD
    L1[Maker: load loan<br/>manual entry or bulk upload] --> L2[Optional: load actual LMS schedule]
    L2 --> S1[Open the simulator from the loan page]
    S1 --> S2["Pick scheme versions and calculation mode<br/>backend recalculates on every change<br/>POST /simulations/preview"]
    S2 --> S3[Review comparison and borrower explanation<br/>edit the explanation if needed]
    S3 --> S4[Save as proposal → DRAFT<br/>POST /simulations]
    S4 --> W1[Submit → SUBMITTED]
    W1 --> W2{Checker}
    W2 -- Return with remarks --> S4
    W2 -- Verify --> W3{Approver}
    W3 -- Reject with remarks --> X[REJECTED, locked<br/>maker may create a revision]
    W3 -- Approve --> W4[APPROVED, locked]
    W4 --> P1[Head office downloads final proposal PDF]
    P1 --> W5[Maker: mark COMMUNICATED]
    W5 --> W6[Upload borrower-signed copy<br/>optional, any time after approval]
    W5 --> W7[Approver/Admin: record LMS reference<br/>→ IMPLEMENTED]
```

Every step writes an audit record. The application **never changes the live loan in the LMS**; the
implementation step only records the LMS reference after someone has changed the loan there.

### 2.3 Bulk (multi-loan) simulation

```mermaid
flowchart TD
    B1[Maker/Admin: choose loan criteria<br/>or a saved preset] --> B2[Live match count<br/>POST /simulation-batches/match]
    B2 --> B3[Choose scheme mode SINGLE / COMPARE / AUTO and terms]
    B3 --> B4[Run → batch QUEUED<br/>POST /simulation-batches → 202]
    B4 --> B5[Background task simulates loans<br/>in chunks of BATCH_CHUNK_SIZE → RUNNING]
    B5 --> B6[UI polls GET /simulation-batches/id<br/>until COMPLETED or FAILED]
    B6 --> B7[Review ELIGIBLE / INELIGIBLE / ERROR items, export Excel]
    B7 --> B8[Save eligible results as DRAFT proposals<br/>POST .../promote, ≤ BATCH_ACTION_LIMIT per call]
    B8 --> B9[Submit drafts to checker<br/>POST .../submit]
    B9 --> B10[Normal per-proposal workflow, or<br/>Admin bulk approve POST /simulations/bulk-approve]
    B10 --> B11[Bulk communicate POST /simulations/bulk-workflow]
    B11 --> B12[Bulk implement: download template,<br/>fill LMS_Reference, upload<br/>POST /simulations/bulk-implement-upload]
```

### 2.4 Bulk loan / schedule upload

```mermaid
sequenceDiagram
    actor M as Maker
    participant UI as SPA
    participant API as Backend
    participant BG as Background task (same worker)
    participant DB as PostgreSQL
    M->>UI: Download template, fill it, upload
    UI->>API: POST /uploads/loans (multipart .csv/.xlsx)
    API->>API: Check extension, size, magic bytes, row limit, then parse in memory
    API->>DB: INSERT bulk_upload_history (status VALIDATED, row_results)
    API-->>UI: Row-wise errors and valid count
    M->>UI: Import valid rows
    UI->>API: POST /uploads/ID/process
    API->>DB: status PROCESSING
    API-->>UI: 200 with status PROCESSING, import continues in background
    API->>BG: process_upload(id)
    BG->>DB: Upsert each row in its own SAVEPOINT
    BG->>DB: status COMPLETED (or FAILED with error_message)
    loop until finished
        UI->>API: GET /uploads/ID
    end
```

### 2.5 Scheme configuration (Admin)

Create a scheme → its v1 is a **DRAFT** → edit the draft (JSON rules: max extra tenure, rate mode, eligible
components, fees, rounding, approval limit, SLA) → **Activate** (the previous active version becomes
**RETIRED**). Active and retired versions are immutable; existing proposals keep the version they were
calculated with.

### 2.6 Reports, dashboard and audit

The dashboard (`GET /dashboard`) and the report catalogue (`GET /reports`, `GET /reports/{code}`) read from the
denormalised `simulation_results` and workflow tables, scoped by branch for branch users. Exports
(`/reports/{code}/export`, `/loans/export`, `/audit-logs/export.csv`) need `report:export` or `audit:view` and
are themselves audited.

## 3. Request lifecycle (browser → database → browser)

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser (React SPA)
    participant N as Nginx (frontend container)
    participant G as Gunicorn → Uvicorn worker
    participant MW as Middleware (CORS, request context)
    participant R as Router (api/v1/*)
    participant D as Dependencies (api/deps.py)
    participant S as Service + Engine
    participant P as PostgreSQL

    B->>N: GET/POST /api/v1/... with Authorization: Bearer token
    N->>G: proxy_pass http://backend:8000 (adds X-Forwarded-For, X-Real-IP)
    G->>MW: ASGI request
    MW->>MW: Assign X-Request-ID (or reuse the caller's), start timer
    MW->>R: Route match
    R->>D: get_db(): open a SQLAlchemy session from the pool
    R->>D: get_current_user(): decode JWT (HS256, expiry)
    D->>P: SELECT user (active, not deleted), check tokens_valid_after
    R->>D: require_permission(...): role permissions, branch_scope() for branch users
    D-->>R: User or 401 / 403
    R->>R: Pydantic validates the body (422 VALIDATION_ERROR on failure)
    R->>S: Call service (loans, simulations, workflow, ...)
    S->>P: Queries (parameterised), engine calculates in Decimal
    S->>P: INSERT audit_logs for every change
    S-->>R: Result
    R->>D: get_db() teardown: COMMIT (or ROLLBACK on any exception)
    R-->>MW: JSON response, or the error envelope with code, message, details
    MW->>MW: Add X-Request-ID, nosniff, X-Frame-Options DENY, Cache-Control no-store, then log a JSON line
    MW-->>N: Response
    N-->>B: Response (+ CSP and other security headers)
    Note over R,S: Background tasks (uploads, bulk simulation, email) run after the response,<br/>in the same worker, with their own DB session
```

Error handling: `AppError` subclasses map to 4xx with a stable `code` (e.g. `INVALID_TRANSITION`,
`TOKEN_EXPIRED`, `BRANCH_INACTIVE`); engine errors map to 422; DB integrity errors to 409; anything else to
500 `INTERNAL_ERROR` with the stack trace in the backend log only.

Session handling in the browser: the JWT lives in `sessionStorage` (cleared when the tab closes). While the
user is active the SPA calls `POST /auth/refresh` to slide the expiry; an idle session expires after
`ACCESS_TOKEN_EXPIRE_MINUTES`. Any 401 sends the user to the sign-in page.

## 4. Key business rules (where they live)

| Rule | Enforced in |
|---|---|
| Rescheduling never capitalises overdues; restructuring capitalises only policy-eligible components | `engine/scenarios.py`, scheme config |
| Proposals with an `ERROR` policy violation cannot be submitted | `services/workflow.py` |
| Maker ≠ checker ≠ approver (except audited admin override) | `services/workflow.py` |
| Approval blocked above the scheme's approval authority limit | `services/workflow.py` |
| Approved / rejected proposals are locked; changes create a revision | `services/simulations.py` |
| Branch users see only their branches' loans, proposals and reports | `api/deps.branch_scope` + every query |
| Proposal PDF only for head-office users (no home branch) | `api/v1/simulations.py` |
| Audit log is append-only | DB trigger `trg_audit_logs_immutable` |

Calculation details: [CALCULATION_METHODOLOGY.md](CALCULATION_METHODOLOGY.md). Open business questions:
[ASSUMPTIONS.md](ASSUMPTIONS.md).

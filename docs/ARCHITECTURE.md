# Architecture

## Starting shape

FlowPilot remains a Python modular monolith. A single FastAPI application can host the API, domain rules, provider adapters, proposal processing, approval service, and background jobs while each stays in a clear module. This makes the early system easier to learn and operate than a collection of microservices.

```text
Provider APIs / manual import
          │
Provider-specific connectors
          │
Normalized source items ── access/visibility metadata
          │
Proposal pipeline (AI may suggest; deterministic code validates)
          │
Canonical work items ── tasks / commitments / events
          │
Unified UI + action proposals
          │
Human approval → idempotent executor → provider verification
```

## Current code and next persistence step

The default local dashboard uses the legacy SQLite adapter. A separate verified
workspace API uses PostgreSQL, SQLAlchemy transactions, and Alembic migrations for
users, workspaces, memberships, manual sources, evidence, typed work, and audit.
Workspace onboarding and owner-only membership administration are increment 0008.
Private task proposals and review history are increment 0009. Provider
connections, action proposals, approvals, and executions remain future records.
Every tenant-owned record needs a workspace key and server-enforced
authorization. Workspace projects group tasks through a workspace-qualified
foreign key. [0038](implementation/0038-workspace-projects.md) describes
assignment and sharing. Task checklist steps live in `task_checklist_steps`,
keyed to their task, and the task row carries recomputed progress counts
([0064a](implementation/0064a-task-checklists.md)). Repeating tasks keep their
rule on the task row and link each next occurrence to its predecessor
([0064b](implementation/0064b-recurring-tasks.md)). The signed-in workspace has an opt-in HTTPS mode and
deployable Linux image. The Railway pilot signs in through Auth0
([0057](implementation/0057-auth0-pilot-identity.md)). See [0031](implementation/0031-hosted-workspace.md).

Pilot feedback is keyed to the account rather than a workspace.
`pilot_feedback` rows reference `users`, and `FeedbackService` scopes every read
and delete by the verified issuer and subject. Sends lock the person's `users`
row so the daily and stored limits hold under concurrent requests. There is no
operator HTTP route: the operator uses the `list_feedback` and
`delete_feedback` commands inside the container
([0065](implementation/0065-pilot-feedback.md)).

Write rate limits are also keyed to the account, not a workspace.
`write_rate_limits` holds one row per verified issuer and subject, with no
foreign key, because a first write can come before the `users` row exists.
`write_identity` and session starts call `WriteLimiter.admit`, one upsert in
its own committed transaction, before the route runs
([0077](implementation/0077-write-rate-limits.md)).

Optional AI task suggestions (`ai_suggestions.py`, `ai_anthropic.py`,
`ai_routes.py`) are the first model call. They sit in front of the existing
private review pipeline rather than beside it: the model answers through one
forced tool, a pure `postprocess` keeps only grounded commitments and requests,
and each becomes a private source plus the ordinary single proposal, so the
inbox, export, erasure, and version-checked acceptance are unchanged. Suggestions from
an imported email are the exception: they are numbered proposals of the email's own
source ([0114](implementation/0114-email-suggestions.md)). A request
uses two transactions and holds none during the call: T1 checks membership,
consent, the per-person daily cap, and the monthly budget under an advisory
lock and reserves a usage row; T2 rechecks membership, inserts, and settles the
row. Consent and usage rows (no text) are account-keyed like feedback. The SDK
is imported only when `FLOWPILOT_AI_SUGGESTIONS=1`
([0068](implementation/0068-ai-task-suggestions.md)).

## Module boundaries

Increment 0030 gets a consistent work and evidence preview under the same row
lock used for evidence linking. The confirmation uses the preview's version.
The existing workspace share operation commits visibility and history together.
See [0030](implementation/0030-workspace-sharing.md).

Increment 0025 resolves local event times with `zoneinfo` before writing canonical
events through `WorkService`. The browser Events filter uses the existing authorized
work pagination, and event edits follow its record-version and audit rules. See
[0025](implementation/0025-manual-workspace-events.md).

Increment 0055 adds `ProposalService.suggest_from_note`. It snapshots one note
version into `source_items` with `note_id` and `note_version` provenance and
reuses the manual source and proposal helpers in one transaction. See
[0055](implementation/0055-review-private-note-as-task.md).

Increment 0024 adds `notes.py` for private sticky notes and their metadata-only
audit history. Each read and write resolves stored membership and binds the
record to its author and workspace. The signed-in Notes view keeps draft state
in the selected browser context. See [0024](implementation/0024-private-sticky-notes.md).

Increment 0016 adds opt-in `login.py`: explicit trusted endpoint configuration,
PKCE redirect, callback presentation, same-origin completion, bounded HTTPS code
exchange and strict token/client verification before opaque session issuance.
No real provider is configured. See [0016](implementation/0016-browser-login.md).

Increment 0015 adds internal `login_transactions.py`: digest-only pending login
records, trusted configuration binding, fixed expiry and atomic one-time
consumption with lifecycle audit. It has no HTTP/provider adapter and grants no
identity. See [0015](implementation/0015-login-transactions.md).

Increment 0012 adds optional opaque browser sessions to the verified API.
`browser_sessions.py` stores credential digests, verified identity/scopes, exact
origin/audience binding, absolute expiry and atomic lifecycle audit.
`session_routes.py` enforces origin, CSRF and cookie rules; existing business
services continue to recheck stored permissions. It does not connect the dashboard
or configure a login provider. See [0012](implementation/0012-browser-sessions.md).

Increment 0140 adds `users.display_name`, one optional name per account.
`display_names.py` decides what a name may be. `MembershipService.list_people` is the only
query that returns other people's names; it requires the reader and each listed person to
be active members. See [0140](implementation/0140-names.md).

Increment 0008 adds `MembershipService` and a shared stored-membership resolver.
Workspace creation establishes the verified caller as owner with an atomic audit.
Role/active-state changes lock the workspace before actor/target memberships and
require the target version, serializing last-owner decisions. The new migration
adds membership versions and immutable workspace history; it rejects pre-existing
ownerless workspaces rather than guessing an owner. Invitation delivery remains
future work.

Increment 0007 adds a separate `workspace_api:create_workspace_app` factory with
signed access-token verification and API scopes before invoking the PostgreSQL
service. Its request identities are verified issuer/subject pairs. It does not
mount legacy routes or the dashboard. The Railway pilot uses Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)).
API onboarding is in 0008. See implementation 0007 for token-profile
requirements and the explicit separation from the local demo.

Increment 0005 adds PostgreSQL migrations and an internal `WorkService` using
SQLAlchemy transactions and psycopg. The service resolves issuer/subject through
stored membership on every operation, scopes queries by workspace and visibility,
and commits state plus audit together. Composite foreign keys prevent tenant-mixed
relationships. Increment 0007 wraps it with separately verified HTTP routes.
The dashboard still uses the separate legacy SQLite API. See implementation 0005
for the exact storage boundary and deferred records.

Increment 0004 introduces pure `access.py` policy functions and `work.py`
discriminated contracts with isolated regression tests. They establish rules for
the next persistence adapter; the legacy SQLite HTTP endpoints do not yet resolve
verified identities or invoke these policies. Do not infer tenant isolation from
the presence of the policy module.

- **API:** HTTP routes, request authentication, authorization dependencies, and error mapping.
- **Domain:** work item semantics, permitted lifecycle transitions, and approval invariants.
- **Connectors:** provider-specific OAuth scopes, API calls, webhook verification, and normalization.
- **Sources:** provider references, minimal source snapshots, provenance, retention, and visibility.
- **Proposals:** extraction inputs/outputs and human review state; model responses are untrusted.
- **Workflow:** deterministic state changes, background work, retries, idempotency, and scheduled checks.
- **Actions:** exact action payloads, approval versions, provider execution, and outcome verification.
- **Persistence:** PostgreSQL repositories and versioned migrations.
- **Frontend:** Today, unified inbox, tasks/projects, schedule, review/send, and connection settings.

## Data isolation and visibility

Workspace membership is not enough to disclose every source item. A personal Gmail message or direct message stays private to its account owner by default. Shared work may be visible to a workspace only when a policy allows the derived fields and evidence to be shared. Records should carry source visibility and owner identity so the API can authorize reads and prevent accidental cross-team exposure.

Tokens are associated with a provider connection and its owner, never with a workspace-wide implicit identity. The connector records granted scopes and consent/revocation state. Read and action scopes should be separately requested where provider flows support it.

## Request and processing flows

### Ingest and propose

Fetch or receive a provider change → verify the provider request → deduplicate using provider event identity → store a minimal source reference → apply source access policy → optionally extract a structured proposal → validate schema and evidence references → place it in a review queue. A retry must not create duplicate source items or proposals.

### Review and track

An authenticated user views only authorized proposals, reviews source evidence, and confirms or corrects fields. Domain rules determine what can become canonical work state. Status changes and their audit events commit together.

### Prepare and execute an action

Generate an editable draft → bind approval to the exact target and payload version → require approval from an authorized user → re-check permission and expiry → execute with an idempotency key → save provider result → verify the provider state. A model response alone cannot bypass any step.

## Provider strategy

Each integration is an adapter, not a source of product-specific UI logic. Add one provider at a time after confirming its API supports the intended data, the required scopes, review requirements, retention limits, and user visibility model. Do not assume an API exposed to enterprise administrators is available for ordinary personal accounts.

## Local scaffold boundary

The current SQLite database is appropriate only for local development with synthetic data. It lacks migrations, identity, tenant isolation, and production backup/recovery controls. Keep the existing domain rules useful while replacing the persistence adapter; do not treat a file database as the multi-user product database.

## Local web shell

The first dashboard is a dependency-free static client served by the local FastAPI process. It reads and writes only the existing synthetic/manual commitment API. The task view uses DOM text nodes for API values and same-origin `fetch` requests; sample inbox and schedule content is presentation-only and is not persisted or connected to a provider. Keep this dashboard bound to loopback. Use the separate signed-in workspace for staging.

## Workspace page styling

`web/workspace.css` is a plain-CSS design system with no framework, build step
or CDN. One font, Archivo Latin, is bundled and served from the same origin
(decisions [0052 and 0069](DECISIONS.md)). Every color is a `--fp-`
custom property with a dark override chosen by `prefers-color-scheme`;
spacing, radii, and fonts are `--ds-` properties. On screens wider than 40rem,
`#workspace:has(#workspace-views:not([hidden]))` becomes a two-column grid:
the workspace switcher and views in `.app-sidebar`, panels in `.app-content`.
Browsers without `:has()`, and narrower screens, keep one column. Tests read
the tokens directly (`tests/test_dark_mode.py`) to check WCAG contrast. See
[0109a](implementation/0109a-design-foundation.md).

## Hosted pilot architecture

The planned Railway pilot uses one application container and its own PostgreSQL
service in a dedicated environment. Browsers reach Railway's HTTPS edge.
The pilot trusts the services in that environment. The
container serves the workspace UI and API from one origin. GitHub Actions
checks code and builds the image. Railway runs the database migrations before
starting each deployment and checks its readiness before switching traffic.
See [0032](implementation/0032-railway-pilot.md). Inside the app, requests pass
the ingress check, then the host check and security headers, then the
innermost request body limit, before routing and authentication
([0069](implementation/0069-request-body-limits.md)).

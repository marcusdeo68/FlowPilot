# FlowPilot portfolio evidence

Each claim below links to the implementation note, decision, test, or workflow
that supports it. Counts carry the revision or date they were measured at. For
the full history, see the [tracker](STATUS.md).

## What it is

FlowPilot is a multi-account work workspace: tasks, projects, events, private
notes, reminders, a review inbox, and versioned sharing. It is a Python
(FastAPI) and PostgreSQL app with a dependency-free JavaScript front end. It is
deployed on Railway with Auth0 sign-in as a small, invite-only portfolio pilot
([pilot guide](PILOT_GUIDE.md)) and holds synthetic or low-stakes data only.

The [three-screen walkthrough](implementation/0049-workspace-demo.md) shows a
real Chromium session reviewing a synthetic request and accepting it into
private work.

## Features

| Feature | Evidence |
| --- | --- |
| Tasks with status, priority, due dates, and projects | [0018](implementation/0018-manual-task-editing.md), [0019](implementation/0019-task-lifecycle-and-due-view.md), [0039](implementation/0039-task-priority.md), [0038](implementation/0038-workspace-projects.md) |
| Checklists and repeating tasks | [0064a](implementation/0064a-task-checklists.md), [0064b](implementation/0064b-recurring-tasks.md) |
| Reopen a finished task or undo a completion | [0066](implementation/0066-reopen-finished-tasks.md) |
| Events, schedule, and week agenda | [0025](implementation/0025-manual-workspace-events.md), [0041](implementation/0041-workspace-schedule.md), [0067](implementation/0067-week-agenda.md) |
| Private notes | [0024](implementation/0024-private-sticky-notes.md) |
| Private inbox: a pasted request or a note becomes a task only on acceptance, keeping its source as evidence | [0020](implementation/0020-signed-in-private-inbox.md), [0053](implementation/0053-task-source-evidence.md), [0055](implementation/0055-review-private-note-as-task.md) |
| Sharing: recipient-consented invitations, owner/member/observer roles, author-reviewed version-bound sharing | [0028](implementation/0028-workspace-access.md), [0029](implementation/0029-workspace-invitations.md), [0030](implementation/0030-workspace-sharing.md) |
| Title search, status filters including Unfinished, sort by due date or priority | [0036](implementation/0036-work-title-search.md), [0037](implementation/0037-task-status-filter.md), [0070](implementation/0070-tidy-work-items.md) |
| In-app reminders | [0026](implementation/0026-in-app-reminders.md), [0027](implementation/0027-reminder-settings.md), [0051](implementation/0051-individual-reminders.md), [0052](implementation/0052-priority-reminders.md), [0089](implementation/0089-persistent-reminder-choices.md), [0090](implementation/0090-advance-task-reminders.md) |
| In-app feedback | [0065](implementation/0065-pilot-feedback.md) |
| Export, leave, delete a workspace; sign-in record retention | [0062a](implementation/0062a-export-and-leave.md), [0062b](implementation/0062b-delete-workspace.md), [0063](implementation/0063-sign-in-retention.md) |
| Optional AI task suggestions, off by default and opt-in per person | [0068](implementation/0068-ai-task-suggestions.md), [evaluation](evals/task-suggestions.md) |
| Phone layout at 360 and 414 px | [0061](implementation/0061-mobile-layout-and-accessibility-baseline.md) |
| Dark mode that follows the device | [0072](implementation/0072-dark-mode.md) |

## Architecture

- **Server.** A Python modular monolith on FastAPI. SQLAlchemy and Alembic
  manage workspace-scoped PostgreSQL storage with transactional audit events
  ([0005](implementation/0005-postgres-work-storage.md),
  [architecture](ARCHITECTURE.md)). The repository has 21 Alembic migrations
  (`migrations/versions/`, at this revision).
- **Browser.** Same-origin HTML, CSS, and dependency-free JavaScript
  ([0017](implementation/0017-workspace-screen.md)), served with a strict
  Content Security Policy that allows only same-origin scripts
  ([`workspace_ui.py`](../services/api/src/flowpilot_api/workspace_ui.py)).
- **Identity.** OAuth authorization code with PKCE, with synthetic provider
  coverage in tests and live sign-in through Auth0
  ([0016](implementation/0016-browser-login.md),
  [0057](implementation/0057-auth0-pilot-identity.md)). The server then issues
  an opaque, revocable browser session
  ([0012](implementation/0012-browser-sessions.md)).
- **Paging.** Sorted work lists page with value cursors bound to their sort and
  filters (decision 0036 in [decisions](DECISIONS.md)).
- **Hosting.** A non-root Docker image on Railway, with a CI rehearsal of the
  hosted image and migrations
  ([0031](implementation/0031-hosted-workspace.md),
  [0032](implementation/0032-railway-pilot.md),
  [0046](implementation/0046-hosted-image-rehearsal.md)).
- **AI (optional).** The official `anthropic` SDK with one forced tool. Its
  suggestions enter the existing private review step and never write tasks
  directly ([0068](implementation/0068-ai-task-suggestions.md), decision 0035).

## Security and privacy

- **Authorization on the server.** Access to existing workspace data is
  checked against stored membership; a role claimed in a token does not grant
  access
  ([0007](implementation/0007-verified-workspace-api.md),
  [0008](implementation/0008-workspace-onboarding.md), decision 0015).
- **Sessions and CSRF.** Browser credentials are opaque and revocable, carry
  CSRF checks, and last at most a configured number of hours
  ([0012](implementation/0012-browser-sessions.md), decision 0017,
  [0059](implementation/0059-all-day-sign-in.md)).
- **Integrity.** Append-only audit events and version checks reject stale edits
  ([0005](implementation/0005-postgres-work-storage.md),
  [0018](implementation/0018-manual-task-editing.md)); sharing is bound to the
  version the author reviewed ([0030](implementation/0030-workspace-sharing.md)).
- **Abuse limits.** Anonymous sign-in starts are capped per hour
  ([0056](implementation/0056-bounded-sign-in-starts.md)). Request bodies are
  limited per route: a declared oversize body is refused with 413 before it is
  read, and a streamed one is cut off with 413 when it crosses the limit; a live Railway
  check on 2026-12-01 returned 413 for both declared and chunked 70 KB bodies
  ([0069](implementation/0069-request-body-limits.md), [tracker](STATUS.md)).
  Each account's changes are limited to 120 a minute and 2,000 a day by
  default, counted with one atomic PostgreSQL upsert so parallel requests
  cannot pass the limit; a refused change gets 429 with `Retry-After` before
  it runs ([0077](implementation/0077-write-rate-limits.md), decision 0038).
- **Data lifecycle.** People can export their data, leave a workspace, and
  delete a sole-member workspace. Sign-in attempts become eligible for
  deletion 7 days after they expire, and browser sessions 30 days after they
  end; a batched cleanup then purges them
  ([0062a](implementation/0062a-export-and-leave.md),
  [0062b](implementation/0062b-delete-workspace.md),
  [0063](implementation/0063-sign-in-retention.md)).
- **AI guardrails.** Off unless the operator enables it; each person opts in
  and clicks for each request. Suggestions must quote the pasted text, need a
  person's acceptance, and are capped per person per day and by a monthly
  budget checked under a database advisory lock. Startup refuses SDK settings
  that would log request bodies or replace headers
  ([0068](implementation/0068-ai-task-suggestions.md), decision 0035).
- **Supply chain.** GitHub Actions are pinned by commit SHA and Python
  dependencies are installed from a hash-locked `uv.lock`
  ([CI workflow](../.github/workflows/ci.yml), [tracker](STATUS.md)).
- See [security boundaries](SECURITY.md) for the threat model and open gaps.

## Testing evidence

- **CI.** GitHub Actions runs Ruff, the format check, Pyright 1.1.407, pytest,
  the package build, and JavaScript syntax checks on Windows and Linux with
  Python 3.11 and 3.12. Separate jobs run PostgreSQL 17 integration tests,
  Playwright Chromium workflows, and a hosted container-image rehearsal. A
  daily scheduled run is configured
  ([CI workflow](../.github/workflows/ci.yml)).
- **Suite size.** 1,079 tests passed in the independent audit of `e0e6d50`
  (0072, [tracker](STATUS.md)). The repository has 56 test modules under
  `tests/` at this revision.
- **Accessibility baseline.** Chromium checks 360 and 414 px layouts, 44 px tap
  targets, a keyboard-only core path, and axe-core 4.14.1 with zero serious or
  critical violations per view. This is an automated baseline, not a WCAG
  conformance claim
  ([0061](implementation/0061-mobile-layout-and-accessibility-baseline.md)).
- **AI evaluation.** 33 synthetic cases, including prompt-injection cases. The
  recorded-reply (fake) run on 2026-12-01 passed 33 of 33; it checks
  validation and grounding code, not model quality. No live model run has been
  recorded ([evaluation](evals/task-suggestions.md)).
- **Process.** Each change gets a written plan and an independent audit before
  merge ([engineering rules](ENGINEERING_GUARDRAILS.md)). At this revision the
  [tracker](STATUS.md) lists 64 issues by stable ID (59 resolved, 5 open), the
  repository has 75 numbered implementation notes, and
  [decisions](DECISIONS.md) holds 38 records.

## Deployment and provider claims

- **Railway.** Deployed with live Auth0 sign-in. Two synthetic test accounts
  could not see each other's work in a live check. Cold public checks took
  about 5 seconds after idle (FP-044). The friend pilot has not started. See
  [Railway pilot](implementation/0032-railway-pilot.md),
  [0057](implementation/0057-auth0-pilot-identity.md), and the
  [launch checklist](PILOT_CHECKLIST.md).
- **Anthropic.** The optional AI feature calls Anthropic's API only when the
  operator sets a key and enables it; it is off by default
  ([0068](implementation/0068-ai-task-suggestions.md)).
- **Cloudflare Worker.** An optional gateway was implemented and tested locally
  with Node. The pilot uses Railway only; hosted Worker operations remain
  unverified ([authenticated ingress](implementation/0034-authenticated-pilot-ingress.md)).
- **AWS.** Evaluated during planning. ECS/Fargate, ECR, RDS, IAM/VPC
  deployment, Secrets Manager, CloudWatch, Terraform, and GitHub-to-AWS OIDC
  are unused in FlowPilot.
- **Not integrated.** Gmail, Google Calendar, Slack, and external notification
  or invitation delivery remain future work. Private notes are implemented
  directly in FlowPilot.

## Skills demonstrated

- Python and FastAPI service design
- PostgreSQL schema design and Alembic migrations
- OAuth/OIDC with PKCE, server-side sessions, CSRF, and role-based access
- Web security: CSP, request limits, sign-in caps, and audit trails
- Concurrency: row locks, advisory locks, and optimistic versioning
- Dependency-free JavaScript with phone layouts and automated accessibility checks
- Playwright end-to-end testing against real PostgreSQL
- CI/CD with GitHub Actions, Docker, and Railway
- LLM integration with grounding, human approval, cost caps, and an evaluation harness
- Privacy engineering: export, deletion, and retention
- Technical writing: implementation notes, decision records, and a defect tracker

## Limitations and next steps

- No email, chat, or calendar provider integration, and invitations are not
  delivered by email (FP-010).
- The AI feature has no live evaluation.
- The pilot database has no backups ([launch checklist](PILOT_CHECKLIST.md)).
- The friend pilot has not started.
- CI runs the full browser suite in Chromium and a focused smoke test in
  Firefox and WebKit. Real Safari, iOS, and manual screen-reader checks remain
  open (FP-009).
- Cold starts add a few seconds after idle (FP-044).

Once the pilot runs, record the dates, the number of people who actually
tested it, and what changed in response to their feedback.

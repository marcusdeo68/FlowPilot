# FlowPilot

**From conversation to completion.** FlowPilot is a shared workspace for tasks,
projects, events, private notes, and reminders. Its review inbox turns a pasted
request or note into a task only after a person accepts it. It is a Python
(FastAPI) and PostgreSQL app with a dependency-free JavaScript front end, built
as a portfolio project and deployed on Railway with Auth0 sign-in. The longer-term
[product direction](docs/PRODUCT.md) is to bring permitted email, chat, and
calendar signals into the same view; no email, chat, or calendar integration
exists yet.

## Status

- **Invite-only portfolio pilot.** The Railway deployment signs in through
  Auth0, and two synthetic test accounts could not see each other's work in a
  live check ([0057](docs/implementation/0057-auth0-pilot-identity.md)). The
  friend pilot has not started; the [launch checklist](docs/PILOT_CHECKLIST.md)
  still has open items. Participants: see the [pilot guide](docs/PILOT_GUIDE.md).
- **Synthetic or low-stakes data only.** No email, chat, or calendar account is
  connected.
- **Evidence:** the [portfolio summary](docs/PORTFOLIO.md) cites a note, test,
  or workflow for each claim, and the [tracker](docs/STATUS.md) records each
  increment, its verification, and every known issue.

| Light | Dark |
| --- | --- |
| ![Today view in light mode with synthetic data: an agenda task, a planning session, and a pending room request.](docs/demo/today.png) | ![The same Today view in dark mode.](docs/demo/today-dark.png) |

The Today view with synthetic data in light and dark mode, captured in
Chromium on 2026-12-02 for the
[three-screen walkthrough](docs/implementation/0049-workspace-demo.md).

## Features

- **Tasks** with status, priority, due dates, and projects
  ([0018](docs/implementation/0018-manual-task-editing.md),
  [0019](docs/implementation/0019-task-lifecycle-and-due-view.md),
  [0039](docs/implementation/0039-task-priority.md),
  [0038](docs/implementation/0038-workspace-projects.md)); checklists and
  repeating tasks ([0064a](docs/implementation/0064a-task-checklists.md),
  [0064b](docs/implementation/0064b-recurring-tasks.md)); reopen or undo a
  completion ([0066](docs/implementation/0066-reopen-finished-tasks.md));
  permanently delete a canceled private task or event
  ([0092](docs/implementation/0092-delete-canceled-work.md)).
- **Events and schedule**, including a week agenda
  ([0025](docs/implementation/0025-manual-workspace-events.md),
  [0041](docs/implementation/0041-workspace-schedule.md),
  [0067](docs/implementation/0067-week-agenda.md)).
- **Private notes**, which you can archive and then delete permanently
  ([0024](docs/implementation/0024-private-sticky-notes.md),
  [0091](docs/implementation/0091-delete-archived-notes.md)).
- **Private inbox review:** a pasted request or a note becomes a pending
  suggestion, and accepting it creates a task that keeps its source as evidence
  ([0020](docs/implementation/0020-signed-in-private-inbox.md),
  [0053](docs/implementation/0053-task-source-evidence.md),
  [0055](docs/implementation/0055-review-private-note-as-task.md)); a source no
  task uses can be deleted permanently
  ([0095](docs/implementation/0095-delete-inbox-sources.md)).
- **Optional AI task suggestions, off by default:** when the operator enables
  it and a person opts in, Anthropic's Claude suggests tasks from pasted text
  or an imported email into the same review inbox; nothing becomes a task until
  accepted ([0068](docs/implementation/0068-ai-task-suggestions.md),
  [0114](docs/implementation/0114-email-suggestions.md),
  [evaluation](docs/evals/task-suggestions.md)).
- **Sharing:** recipient-consented invitations, owner/member/observer roles, and
  author-reviewed, version-bound sharing of tasks and events
  ([0028](docs/implementation/0028-workspace-access.md),
  [0029](docs/implementation/0029-workspace-invitations.md),
  [0030](docs/implementation/0030-workspace-sharing.md)).
- **Find work:** title search, status filters (including Unfinished), and sort
  by due date or priority
  ([0036](docs/implementation/0036-work-title-search.md),
  [0037](docs/implementation/0037-task-status-filter.md),
  [0070](docs/implementation/0070-tidy-work-items.md)).
- **In-app reminders** ([0026](docs/implementation/0026-in-app-reminders.md),
  [0027](docs/implementation/0027-reminder-settings.md),
  [0051](docs/implementation/0051-individual-reminders.md),
  [0089](docs/implementation/0089-persistent-reminder-choices.md),
  [0090](docs/implementation/0090-advance-task-reminders.md)) and in-app
  feedback ([0065](docs/implementation/0065-pilot-feedback.md)).
- **Your data:** download an export, leave a workspace, delete a sole-member
  workspace, and time-limited sign-in records
  ([0062a](docs/implementation/0062a-export-and-leave.md),
  [0062b](docs/implementation/0062b-delete-workspace.md),
  [0063](docs/implementation/0063-sign-in-retention.md)).
- **Phone layout** at 360 and 414 px
  ([0061](docs/implementation/0061-mobile-layout-and-accessibility-baseline.md))
  and **dark mode** that follows the device
  ([0072](docs/implementation/0072-dark-mode.md)).

## Architecture

- **Server:** a Python modular monolith on FastAPI, with SQLAlchemy and
  Alembic migrations on PostgreSQL (17 in CI and Compose)
  ([0005](docs/implementation/0005-postgres-work-storage.md),
  [architecture](docs/ARCHITECTURE.md)).
- **Browser:** same-origin HTML, CSS, and dependency-free JavaScript
  ([0017](docs/implementation/0017-workspace-screen.md)), served under a strict
  Content Security Policy with `script-src 'self'`
  ([`workspace_ui.py`](services/api/src/flowpilot_api/workspace_ui.py)).
- **Sign-in:** OAuth authorization code with PKCE, live against Auth0, then an
  opaque server-side browser session
  ([0016](docs/implementation/0016-browser-login.md),
  [0012](docs/implementation/0012-browser-sessions.md),
  [0057](docs/implementation/0057-auth0-pilot-identity.md)).
- **Hosting:** a non-root Docker image on Railway
  ([0031](docs/implementation/0031-hosted-workspace.md),
  [0032](docs/implementation/0032-railway-pilot.md)).
- **AI (optional):** the official `anthropic` SDK with one forced tool, behind
  the existing review step ([0068](docs/implementation/0068-ai-task-suggestions.md)).

## Security and privacy

- Access to existing workspace data is authorized on the server from stored
  membership; a role claimed in a token or request grants nothing by itself
  ([0007](docs/implementation/0007-verified-workspace-api.md),
  [0008](docs/implementation/0008-workspace-onboarding.md)).
- Revocable sessions with CSRF checks, lasting at most a configured number of
  hours ([0012](docs/implementation/0012-browser-sessions.md),
  [0059](docs/implementation/0059-all-day-sign-in.md)).
- Append-only audit events and version checks that reject stale edits
  ([0005](docs/implementation/0005-postgres-work-storage.md),
  [0018](docs/implementation/0018-manual-task-editing.md)).
- Anonymous sign-in starts are capped per hour
  ([0056](docs/implementation/0056-bounded-sign-in-starts.md)), and request
  bodies are limited per route: a declared oversize body gets 413 before it is
  read, and a streamed one is cut off with 413 when it crosses the limit
  ([0069](docs/implementation/0069-request-body-limits.md)).
- Each account's changes are limited per minute and per day, counted in
  PostgreSQL so the limit survives restarts; a refused change gets 429 with
  `Retry-After` before it runs
  ([0077](docs/implementation/0077-write-rate-limits.md)).
- AI output is checked against the pasted text, needs a person's acceptance,
  and is capped per person per day and by a monthly budget
  ([0068](docs/implementation/0068-ai-task-suggestions.md)).
- See [security boundaries](docs/SECURITY.md) for the threat model and open gaps.

## Testing

- GitHub Actions runs Ruff, the format check, Pyright 1.1.407, pytest, the
  package build, and JavaScript syntax checks on Windows and Linux with Python
  3.11 and 3.12. Separate jobs run the PostgreSQL 17 integration tests, the
  Playwright Chromium workflows, and a hosted container-image rehearsal
  ([workflow](.github/workflows/ci.yml)).
- After `uv.lock` moves to a new Playwright version, sync the `dev` and `browser`
  extras, then download its browsers for the local browser tests:
  `python -m playwright install chromium firefox webkit`. `PLAYWRIGHT_BROWSERS_PATH`
  must name the same folder when you install and when you test.
- 1,079 tests passed in the independent audit of `e0e6d50`
  ([tracker](docs/STATUS.md)). The suites cover unit and HTTP behavior, real
  PostgreSQL, and Playwright Chromium workflows, including phone widths and an
  axe-core 4.14.1 scan per view
  ([0061](docs/implementation/0061-mobile-layout-and-accessibility-baseline.md)).
  The scan is an automated baseline, not a WCAG conformance claim.
- The AI evaluation harness has 33 synthetic cases; the recorded-reply run
  passes 33 of 33. No live model run has been recorded
  ([evaluation](docs/evals/task-suggestions.md)).
- Each change gets an independent audit before merge. The
  [tracker](docs/STATUS.md) lists defects by stable ID.

## Limitations

- No email, chat, or calendar integration; invitations are not delivered by
  email.
- The AI feature has no live evaluation yet.
- The pilot database has no backups
  ([checklist](docs/PILOT_CHECKLIST.md)).
- CI runs the full browser suite in Chromium, with sign-in and task smoke tests
  in Firefox and WebKit. Real Safari, iOS, and manual screen-reader checks
  remain open (FP-009).
- The app sleeps when idle; a cold check took about 5 seconds (FP-044).

## Documentation map

- [Product](docs/PRODUCT.md), [roadmap](docs/ROADMAP.md), and
  [decisions](docs/DECISIONS.md)
- [Architecture](docs/ARCHITECTURE.md), [security](docs/SECURITY.md), and
  [API contracts](docs/API_CONTRACTS.md)
- [Implementation notes](docs/implementation/) and
  [learning exercises](docs/LEARNING.md)
- [Tracker](docs/STATUS.md) and [portfolio summary](docs/PORTFOLIO.md)
- [Pilot guide](docs/PILOT_GUIDE.md) and
  [launch checklist](docs/PILOT_CHECKLIST.md)

## Legacy loopback dashboard (early prototype, local only)

The first prototype is separate from the signed-in workspace above. It runs
only on your own machine at `/`, has no sign-in, and stores sample records in
SQLite.

- Same-origin local dashboard for Today, inbox, tasks, schedule, and review/send workflow previews.
- Dashboard task capture and lifecycle changes use the existing local API; the task view distinguishes loading, empty, failed, and saved results. Inbox, schedule, and draft previews remain labeled samples.
- FastAPI service with separate liveness and database-readiness endpoints.
- SQLite-backed commitment records for local development.
- Validated API inputs and explicit, server-enforced commitment state transitions.
- Optimistic concurrency using a record version, so stale updates are rejected.
- Append-only event history for creation and status changes.
- No external actions, integrations, or authentication; use synthetic data only.

## Run locally

To try the signed-in workspace with sample data, follow the
[interactive workspace preview](docs/implementation/0040-local-workspace-preview.md).
It includes a sample task, a project, a private note, and an upcoming event.

Requires Python 3.11 or newer.

For the reproducible development environment, install
[uv](https://docs.astral.sh/uv/getting-started/installation/) and run:

```powershell
uv sync --locked --extra dev --python 3.12
uv run uvicorn flowpilot_api.main:app --reload --host 127.0.0.1 --port 8000
```

On this workstation uv is also available as `.tools\uv.exe`; that directory is
ignored by Git. The managed environment avoids depending on global Python or
PowerShell activation settings. A conventional Python installation also works:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
py -m pip install -e .
py -m uvicorn flowpilot_api.main:app --reload --host 127.0.0.1 --port 8000
```

The API binds to loopback (`127.0.0.1`) by default. Open `http://127.0.0.1:8000/` for the dashboard or `http://127.0.0.1:8000/docs` for the generated local API reference. The default SQLite database is created under `data/flowpilot.sqlite3`; set `FLOWPILOT_DB_PATH` to choose another local path.

In Cursor, use **Terminal > Run Task > FlowPilot: Run local app** after setup.
The **FlowPilot: Tests** task runs the regression suite without activating a shell.

`/healthz` reports whether the process is responding. `/readyz` also checks that the database can be opened. Neither endpoint is an authentication check.

The dashboard is an early local prototype. Its inbox, event, draft, and connection cards are illustrative only; only manually entered commitments are stored. The API has no authentication or workspace authorization, so keep it on loopback and use synthetic data. Do not deploy it or connect personal accounts yet.

## Project map

- `services/api/src/flowpilot_api/`: API routes, domain rules, schemas, and persistence.
- `services/api/src/flowpilot_api/web/`: dependency-free local dashboard assets.
- `docs/`: product intent, architecture, security boundaries, decisions, and learning notes.
- `docs/implementation/`: feature-by-feature implementation notes and software/design explanations.
- `docs/STATUS.md`: maintenance tracker, known issues, verification gaps, and next milestones.

Read [the product direction](docs/PRODUCT.md), [the roadmap](docs/ROADMAP.md), and [security boundaries](docs/SECURITY.md) before extending this foundation.

## Verify changes

```powershell
uv run --locked --extra dev pytest -q
uv run --locked --extra dev ruff check .
uv run --locked --extra dev ruff format --check .
npx --yes --package pyright@1.1.407 pyright
uv run --locked --extra dev python -m build
node --check services/api/src/flowpilot_api/web/app.js
node --check services/api/src/flowpilot_api/web/workspace.js
node --check services/api/src/flowpilot_api/web/workspace-inbox.js
node --check services/api/src/flowpilot_api/web/workspace-reply.js
node --check services/api/src/flowpilot_api/web/workspace-notes.js
node --check services/api/src/flowpilot_api/web/workspace-events.js
node --check services/api/src/flowpilot_api/web/workspace-reminders.js
node --check services/api/src/flowpilot_api/web/workspace-sw.js
node --check services/api/src/flowpilot_api/web/workspace-place.js
node --check services/api/src/flowpilot_api/web/workspace-access.js
node --check services/api/src/flowpilot_api/web/workspace-invitations.js
node --check services/api/src/flowpilot_api/web/workspace-sharing.js
node --check services/api/src/flowpilot_api/web/workspace-checklist.js
node --check services/api/src/flowpilot_api/web/workspace-feedback.js
node --check services/api/src/flowpilot_api/web/workspace-week.js
node --check services/api/src/flowpilot_api/web/workspace-ai.js
node --check services/api/src/flowpilot_api/web/workspace-data.js
node --check services/api/src/flowpilot_api/web/workspace-connections.js
node --check services/api/src/flowpilot_api/web/workspace-quality.js
```

GitHub Actions runs these checks on Windows and Linux with Python 3.11 and 3.12.
The access policy and typed-work modules are groundwork for Stage 1; the current
commitment endpoints still have no identity or workspace authorization. See
[implementation 0004](docs/implementation/0004-verification-and-access-policies.md).

## PostgreSQL foundation (internal service)

The signed-in workspace uses versioned Alembic migrations and authorized
PostgreSQL services for manual sources, typed work, sharing, and audit history.
The legacy dashboard uses SQLite. Optional local PostgreSQL
setup, test isolation, design, and remaining limits are documented in
[implementation 0005](docs/implementation/0005-postgres-work-storage.md).
CI runs real-database checks separately; local runs skip them unless
`FLOWPILOT_TEST_DATABASE_URL` points to a dedicated database ending in `_test`.

For a separate local PostgreSQL 17 test database (Docker Desktop must be running):

```powershell
docker compose -f compose.test.yaml up -d --wait
$env:FLOWPILOT_TEST_DATABASE_URL = 'postgresql+psycopg://flowpilot:synthetic-test-only@127.0.0.1:5433/flowpilot_test'
uv run --locked --extra dev pytest -q -m 'postgres and not browser'
```

The test project uses its own volume and loopback port 5433; it does not use
`flowpilot_dev`. Fixtures migrate and clean up isolated schemas automatically.
For concurrent runs, give each runner a separate
[test database](docs/implementation/0013-local-postgres-tests.md#run-tests-in-parallel).
Once every test runner has finished, stop it with
`docker compose -f compose.test.yaml stop`. See
[local test environment](docs/implementation/0013-local-postgres-tests.md) for
browser checks, full verification and troubleshooting.

Chromium workflow checks and optional local browser setup are documented in
[implementation 0006](docs/implementation/0006-browser-regressions.md). CI also
supports manual dispatch and a daily 10:17 UTC maintenance check.

The separate bearer-verified workspace API is described in
[implementation 0007](docs/implementation/0007-verified-workspace-api.md). It requires
explicit identity and PostgreSQL configuration. It runs separately from the local
dashboard. Use loopback for local development and synthetic data for local or
staging verification. See the [Railway pilot guide](docs/implementation/0032-railway-pilot.md)
for the planned deployment and [portfolio evidence](docs/PORTFOLIO.md) for work
already exercised.

Verified-user workspace creation/discovery and owner-only membership management
are documented in [implementation 0008](docs/implementation/0008-workspace-onboarding.md).
This removes manual user/workspace SQL setup once a compatible access token is
available; live sign-in configuration and dashboard migration remain future work.

For a worked example of turning a synthetic note into an accepted private task,
see [the source review walkthrough](docs/implementation/0009-private-task-review.md).

Optional bounded browser sessions for the verified API are described in
[implementation 0012](docs/implementation/0012-browser-sessions.md). These require
a compatible verified access token and an explicit browser origin. CI tests
their lifecycle in Chromium with PostgreSQL.

An opt-in generic authorization-code sign-in adapter is documented in
[implementation 0016](docs/implementation/0016-browser-login.md). It is disabled
by default and tested synthetically; no real provider is configured. Review its
token compatibility requirements and suppress callback query access logs before
configuring any provider. The first signed-in workspace screen is available at
`/api/v2/workspace` when browser sessions are enabled. See
[increment 0017](docs/implementation/0017-workspace-screen.md).

The signed-in workspace can create private tasks and edit their details. Apply
`alembic upgrade head` to the workspace database before starting the updated
verified API. See [increment 0018](docs/implementation/0018-manual-task-editing.md).
Task status controls and the Due tasks view are described in
[increment 0019](docs/implementation/0019-task-lifecycle-and-due-view.md).
Open **Private inbox** in the signed-in workspace to capture a synthetic source
and review it into a private task. See
[increment 0020](docs/implementation/0020-signed-in-private-inbox.md).

Optional AI task suggestions are off by default. To enable them for the
workspace API, set:

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLOWPILOT_AI_SUGGESTIONS` | `0` | `1` turns the feature on; then the next three are required. |
| `FLOWPILOT_ANTHROPIC_API_KEY` | none | A workspace-scoped Anthropic API key with a spend limit. |
| `FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK` | none | Input price in USD per million tokens, from Anthropic's pricing page. |
| `FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK` | none | Output price in USD per million tokens. |
| `FLOWPILOT_AI_MONTHLY_BUDGET_USD` | `5` | Deployment-wide spend cap per UTC month. |
| `FLOWPILOT_AI_REPLIES` | `0` | `1` lets the AI write the first text of an empty reply ([0121b](docs/implementation/0121b-ai-reply-drafts.md)). Needs AI suggestions and Gmail drafts; hosted mode refuses it unless the owner approved its notice (version 2 was, on 2026-12-19). |
| `FLOWPILOT_AI_DAILY_LIMIT` | `20` | Requests per person per rolling 24 hours. |
| `FLOWPILOT_AI_MODEL` | `claude-haiku-5-5` | Claude model ID. |

Use ASCII digits for the numbers; a budget smaller than one request's reserved
cost is refused. Leave `ANTHROPIC_LOG` and `ANTHROPIC_CUSTOM_HEADERS` unset
(startup refuses them). Proxy and CA-bundle variables are ignored for this
call. Apply `alembic upgrade head`
first. Each person turns the feature on in **Private inbox**. See
[increment 0068](docs/implementation/0068-ai-task-suggestions.md) and the
[evaluation](docs/evals/task-suggestions.md).

Read-only Gmail, Google Calendar and Slack imports are off by default too. They need
signed-in browser sessions, and Gmail and Calendar each need their own Google Cloud
project:

| Variable | Default | Meaning |
| --- | --- | --- |
| `FLOWPILOT_GMAIL`, `FLOWPILOT_CALENDAR`, `FLOWPILOT_SLACK` | `0` | `1` turns that import on. |
| `FLOWPILOT_GOOGLE_CLIENT_ID`, `FLOWPILOT_GOOGLE_CLIENT_SECRET` | none | The Gmail project's web client. |
| `FLOWPILOT_CALENDAR_CLIENT_ID`, `FLOWPILOT_CALENDAR_CLIENT_SECRET` | none | The Calendar project's web client. |
| `FLOWPILOT_SLACK_CLIENT_ID`, `FLOWPILOT_SLACK_CLIENT_SECRET`, `FLOWPILOT_SLACK_TEAM_ID` | none | The Slack app, and the only Slack workspace it may connect. |
| `FLOWPILOT_GMAIL_DRAFTS`, `FLOWPILOT_GMAIL_DRAFTS_CLIENT_ID`, `FLOWPILOT_GMAIL_DRAFTS_CLIENT_SECRET` | `0`, none | Saving approved replies as Gmail drafts, from a separate Google project ([0121a](docs/implementation/0121a-gmail-reply-drafts.md)). Needs `FLOWPILOT_GMAIL=1`. Hosted mode refuses it until the owner approves its notice ([0129](docs/implementation/0129-drafts-startup-guards.md)). |
| `FLOWPILOT_TOKEN_KEYS` | none | `id:key` pairs that encrypt the stored provider tokens. [Replace a key](docs/PILOT_GUIDE.md#replace-the-token-encryption-key) in the documented order. |

While Slack is on, `python -m flowpilot_api.purge_expired` must run at least every two
weeks. Set `FLOWPILOT_CLEANUP_KEY` so a weekly job can start it
([0120](docs/implementation/0120-scheduled-cleanup.md)).
See increments [0113](docs/implementation/0113-gmail-import.md),
[0117](docs/implementation/0117-calendar-import.md) and
[0118](docs/implementation/0118-slack-import.md).

Open **Notes** in the signed-in workspace to create private sticky notes. Apply
`alembic upgrade head` before starting this version of the workspace API. See
[increment 0024](docs/implementation/0024-private-sticky-notes.md).

Open **Events** under **Work items** in the signed-in workspace to create a
private event, reschedule it, or cancel it. **Today** shows upcoming and ongoing
events. See [increment 0025](docs/implementation/0025-manual-workspace-events.md).
Choose **Schedule** in **Work view** or **Open schedule** from Today to browse
ongoing and upcoming events by start time. The view includes events beyond
Today’s seven-day window. See [increment 0041](docs/implementation/0041-workspace-schedule.md).
Choose **Week** in Schedule to see seven local days of events and unfinished
due tasks. See [increment 0067](docs/implementation/0067-week-agenda.md).
In All, Shared, or private work, choose **Unfinished** in **Task status** and
**Due date** or **Priority** in **Sort by** to put tasks in order. See
[increment 0070](docs/implementation/0070-tidy-work-items.md).
The workspace turns dark when your device or browser is set to dark mode. See
[increment 0072](docs/implementation/0072-dark-mode.md).
**Task deadlines** in Schedule starts from today. Choose a date and use
**Load more deadlines** to browse unfinished tasks from that date.
See [increment 0043](docs/implementation/0043-schedule-deadline-browsing.md).
**Open due tasks** carries the selected Schedule date into the task management
view. You can apply or clear the date there. See
[increment 0044](docs/implementation/0044-due-task-date-filter.md).
Use **Load more** in Due tasks to manage deadlines beyond the first 20.
See [increment 0045](docs/implementation/0045-due-task-pagination.md).

Turn on **In-app reminders** in a signed-in workspace to see tasks due today
and events starting within 15 minutes. Use **Snooze 5 minutes** or **Dismiss
reminders** to clear the group. See [increment 0026](docs/implementation/0026-in-app-reminders.md).
Use **Reminder settings** to choose tasks, events, or both, plus your event
lead time and future snooze length. See [increment 0027](docs/implementation/0027-reminder-settings.md).
These choices, and the reminders you snooze or dismiss, are remembered in this
browser across reloads and tabs until you sign out. Reminders appear only
while FlowPilot is open and on screen, and nothing arrives while FlowPilot is
closed. See
[increment 0089](docs/implementation/0089-persistent-reminder-choices.md).
**Background notifications** (opt-in) add a generic OS notification, "You have
a reminder", while FlowPilot is open in a background tab. See
[increment 0103](docs/implementation/0103-background-reminder-notifications.md).
**Remind about due tasks** can start a task's reminder up to a week before its
due date; dismissing that heads-up still leaves the due-day reminder. See
[increment 0090](docs/implementation/0090-advance-task-reminders.md).

Open **Workspace access** to find your role and registered user ID. Workspace
owners can review membership history, invite registered synthetic users, and
change existing roles. Recipients register and decide from **Invitations**.
Apply `alembic upgrade head` before running the updated workspace API. See
[increment 0029](docs/implementation/0029-workspace-invitations.md).

Authors can open **Share with workspace** from a private task or scheduled event and
review what members will see. Use **Shared work** and **My private work** in
the Work view selector. See [increment 0030](docs/implementation/0030-workspace-sharing.md).

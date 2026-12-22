# FlowPilot roadmap

The product direction is a unified cross-app work coordination hub. The first proof remains narrow: reliably turn source changes into reviewed tasks/commitments/events, then prepare a useful follow-up. Stages are dependencies, not delivery promises.

Gmail, Google Calendar, and Slack are the intended integration set. FlowPilot
provides native private Notes for quick capture.
The product must centralize communication and task organization while reducing
overwhelm. Each integration still needs its own API, scope, privacy and account
support review; naming the targets does not select the first pilot or connect them.

## Stage 0 — Local foundation (scaffolded)

- [x] FastAPI local app and liveness/readiness endpoints.
- [x] SQLite records for synthetic/manual commitments.
- [x] Explicit commitment transitions, record versions, and append-only status events.
- [x] Product, architecture, API, security, learning, and implementation notes.
- [x] Create the GitHub repository and connect the workspace (public by user choice).
- [x] Install/use a Python runtime, validate the local app, and add automated quality checks.

## Stage 1 — Multi-source work model and access foundation (next implementation segment)

Before live provider data, replace the single-user local storage model with the basic multi-user domain and authorization design:

Implemented portions include typed work contracts, PostgreSQL persistence, and a
separate verified-token workspace API. Workspace onboarding and member administration
are increment 0008. Stage 1 remains incomplete: live sign-in, remaining unified
records, and authenticated dashboard wiring still need implementation and review.

- [x] Initial PostgreSQL schema, reversible migration, and real database CI tests
  for manual typed work, evidence privacy, and audit transactions (increment 0005).
- [x] Separate signed-access-token workspace API factory with stored-member authorization (0007).
- [x] API workspace creation/discovery, owner-only member administration, and last-owner protection (0008).
- [x] Signed-in workspace access view for owners to manage memberships and review recent changes (0028).
- [x] Register a synthetic profile and accept or decline a workspace invitation in the browser (0029).
- [x] Private manual-source task suggestion, correction, dismissal, and version-bound acceptance (0009).
- [x] Cursor-paginated owner-only source inbox with current review state (0010).
- [x] Optional token-bounded browser sessions with CSRF, revocation and real-browser coverage (0012).
- [x] Authorized creation-order work pagination for browsing beyond capped lists (0014).
- [x] Internal single-use, browser-bound PKCE login transaction storage and audit (0015).
- [x] Opt-in generic authorization-code browser adapter with synthetic provider tests (0016).
- [x] Browser workspace selection, creation, and authorized work browsing (0017).
- [x] Create private tasks and edit owned task details in the signed-in workspace (0018).
- [x] Track a task through its status changes and find the earliest unfinished deadlines (0019).
- [ ] Invitation delivery (pilot identity is done in [0057](implementation/0057-auth0-pilot-identity.md)), remaining Stage 1 records,
  and dashboard persistence migration.
- Users, workspaces, memberships, roles, and server-side authorization boundaries.
- Provider connections with owner, provider, granted scopes, and connection/revocation status.
- Source items with provider identity, timestamps, link, minimal retained content, and visibility metadata.
- Typed work items for commitments, tasks, and events; relationships to source evidence and projects.
- Proposals, human review state, action proposals, exact-payload approvals, executions, and audit events.
- Synthetic fixtures; no OAuth connection or real messages in this segment.

The detailed design and acceptance criteria are in `docs/implementation/0002-unified-work-model.md`.

## Stage 2 — Unified manual workflow UI (shell started)

- Today / Command Center for changes, due work, events, blockers, and approvals.
- [x] Signed-in Today view for due-today and overdue tasks (0021).
- [x] Open all visible blocked tasks from Today, including undated tasks (0050).
- [x] Show View blocked tasks on Today only when a visible task is blocked (0087).
- [x] Surface recent pending private reviews in the signed-in Today view (0022).
- [x] Open a specific pending suggestion and its evidence directly from Today (0048).
- [x] Surface authorized upcoming and ongoing manual events in signed-in Today (0023).
- [x] Create, edit, archive, and restore native private sticky notes (0024).
- [x] Permanently delete an archived note; Private inbox copies stay, detached (0091).
- [x] Permanently delete a canceled private task or event; sources and the suggestion stay (0092).
- [x] Permanently delete a Private inbox source no task uses; its suggestion goes too (0095).
- [x] Review a private note as a task suggestion in the private inbox (0055).
- [x] Browse, create, reschedule, and cancel manual workspace events (0025).
- [x] Opt-in reminders for due-today tasks and imminent events in an open workspace tab (0026).
- [x] Choose reminder categories, event lead time, and snooze duration for the signed-in tab (0027).
- [x] Snooze or dismiss individual occurrences alongside grouped reminder actions (0051).
- [x] Filter due-task reminders by High priority independently of upcoming events (0052).
- [x] Remember reminder choices, snoozes and dismissals in this browser across reloads and tabs; in-page only (0089).
- [x] Remind about tasks from a day, two days or a week before they are due; a heads-up is acknowledged separately from the due-day reminder (0090).
- [x] Review and share private tasks and events, and browse shared work by visibility (0030).
- [x] Read authorized source evidence from a task in Today or Work items (0053).
- [x] Open the exact saved task from its accepted inbox suggestion (0054).
- [x] Search authorized work by title across pages (0036).
- [x] Filter authorized tasks by status and combine with title search (0037).
- [x] Create workspace projects, group tasks, and filter Work items (0038).
- [x] Set and filter task priorities (0039).
- [x] Open an interactive local workspace preview with synthetic records (0040).
- [x] Browse ongoing and future manual events in chronological order in Schedule (0041).
- [x] See upcoming task deadlines alongside events in Schedule (0042).
- [x] Choose a start date and page through unfinished task deadlines in Schedule (0043).
- [x] Carry a selected Schedule date into Due tasks and filter tasks while managing them (0044).
- [x] Page through matching deadlines while managing tasks in Due tasks (0045).
- [x] Add checklist steps to tasks and track progress in every task list (0064a).
- [x] Repeat tasks daily, weekly, or monthly; completing one creates the next (0064b).
- [x] Reopen completed or canceled tasks and undo a completion (0066).
- [x] See a week agenda of events and due tasks in Schedule (0067).
- [x] Show only unfinished tasks and sort Work items by due date or priority (0070).
- Unified Inbox with source evidence and review/edit/confirm/dispute actions.
- Tasks & Projects and a schedule view.
- Action review UI that makes sender account, recipients, target, and content visible before approval.
- Seeded synthetic sources to validate the product without provider access.
- [x] Configurable popup reminders for important/upcoming items and deadlines,
  with timing, snooze/dismiss controls, grouped updates and duplicate-alert
  suppression, delivered within an open FlowPilot view (0026, 0027, 0051, 0052,
  0089, 0090).
- [x] Browser/OS notifications with generic text while a FlowPilot tab is open,
  through a service worker with no fetch handler (decision 0047,
  [0103](implementation/0103-background-reminder-notifications.md)).
- [ ] Closed-app delivery: Web Push with VAPID keys, a push-service privacy
  review, and a scheduler that wakes at reminder time. Railway's Free plan has
  no cron, so this needs the owner's plan decision (decision 0047).
- [x] First local dashboard shell with a today view and API-backed manual commitment capture.
- [x] Capture and browse private manual sources and review task suggestions in the signed-in workspace (0020).
- [x] ~~Replace sample-only inbox and schedule cards with typed synthetic source/evidence fixtures.~~
  Superseded: the loopback legacy dashboard keeps its labelled sample cards as
  a static demo, and the signed-in workspace replaced it. Its preview and demo
  use typed synthetic sources, tasks and events through the real API
  ([0040](implementation/0040-local-workspace-preview.md),
  [0049](implementation/0049-workspace-demo.md)).
- [x] Connect inbox review and task/project screens to the unified work model after Stage 1 access boundaries exist
  ([0020](implementation/0020-signed-in-private-inbox.md),
  [0038](implementation/0038-workspace-projects.md),
  [0053](implementation/0053-task-source-evidence.md),
  [0055](implementation/0055-review-private-note-as-task.md)).

- [x] Design tokens in light and dark, a sidebar for the workspace switcher
  and views, and button roles
  ([0109a](implementation/0109a-design-foundation.md)).
- [x] Work cards, status and priority chips, and button roles
  ([0109b](implementation/0109b-work-cards.md)).
- [x] Mint and lavender visual pass with compact workspace controls and a
  responsive Today layout ([0110](implementation/0110-workspace-visual-pass.md)).
- Jade workspace and on-demand filters, creation forms and secondary actions
  ([0110b](implementation/0110b-jade-workspace.md)).
- Planned redesign: Today dashboard summaries and empty states, then
  additional polish and screenshots.

- [x] Compact work list, phone menu, and quick filters ([0110f](implementation/0110f-mint-workspace.md)).

## Stage 3 — AI proposal pipeline and evaluation

- Structured proposals for commitments, tasks, dates, owners, events, and changed/canceled work.
- Evidence references into source items; explicit uncertainty and abstention.
- Evaluation data that distinguishes a promise from a suggestion, question, or hypothetical statement.
- Regression checks for duplicates, state reconciliation, prompt injection, quality, latency, and cost.
- Models can propose; deterministic code validates and users confirm. Models do not write canonical state or execute tools.
- [x] Opt-in suggestions of tasks from pasted text, grounded in quotes, reviewed in Private inbox, with cost caps and a synthetic evaluation harness (0068).

## Stage 4 — One read-only provider pilot

- Pick the first provider after API, scope, consent, data retention, and verification review.
- Begin with read-only data synchronization and a narrow set of approved sources.
- Add verified webhooks or safe polling, deduplication, backoff, revocation, and user-scoped data visibility.
- Start with synthetic fixtures; only move to consented real data after access controls and retention are ready.

Gmail is the first provider, read-only and limited to email the person labels
**FlowPilot**: connect and disconnect ([0111](implementation/0111-gmail-connect.md)),
then import with retention ([0113](implementation/0113-gmail-import.md)), AI
suggestions from imported email
([0114](implementation/0114-email-suggestions.md)), and key rotation
([0115](implementation/0115-key-rotation.md)). On the
[shared connection code](implementation/0116-shared-connections.md), Google Calendar
imports the next 14 days as private events ([0117](implementation/0117-calendar-import.md)),
and Slack imports messages the person marked with an emoji
([0118](implementation/0118-slack-import.md)). The official Gmail API classifies full message-read scopes as restricted; storage/transmission of restricted data can bring security assessment requirements. This needs early planning before product architecture depends on broad inbox access ([Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes), [Google Workspace user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)).

## Stage 5 — Human-approved actions

- Create editable professional email drafts with exact sender, recipient, subject, body, and attachment preview.
- Prepare Slack messages with the exact sending account, channel or conversation,
  and content. Apply explicit version-bound approval and execution safeguards.
- Start with saving drafts where supported; sending is a separate capability and permission grant.
- Approval binds an authorized user to the exact action payload, account, target, version, and expiry.
- Editing after approval invalidates it; execution re-checks authorization and uses an idempotency key.
- Record provider responses and verify whether the action happened before offering retries.

- [x] Save a reply the person approved as a Gmail draft, bound to its version and content,
  through a separate grant, never sending ([0121a](implementation/0121a-gmail-reply-drafts.md)).
- [x] Let the AI write the first text of an empty reply, which the person still edits and
  approves ([0121b](implementation/0121b-ai-reply-drafts.md)). Its notice was approved on 2026-12-19; still off by default.

Gmail `gmail.send` is sensitive, while `gmail.compose` is a restricted scope; the appropriate scope depends on whether FlowPilot only saves drafts or sends email. App verification and any assessment obligations must be addressed before launch ([Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)).

## Stage 6 — Expand sources based on pilot value

- Google Calendar is a target integration for permitted events and deadlines in
  the unified schedule; review its API, minimum scopes, sync and privacy model
  before implementation. Calendar writes require the Stage 5 approval workflow.
- Slack: scope only the channels/conversations a user or app is permitted to access; keep per-provider app permissions explicit ([Slack permission scopes](https://api.slack.com/scopes)).
- Microsoft Teams: review delegated vs application permissions and admin consent requirements for the target chat/channel features ([Microsoft Graph permissions](https://learn.microsoft.com/graph/permissions-reference?view=graph-rest-1.0)).
- Consider Drive, Google Docs, Notion, or other additional sources only when a pilot demonstrates a clear workflow and their access model passes the same review.

## Stage 7 — Pilot and reliability

- Pilot with one small team and a bounded number of sources.
- Measure missed/incorrect proposals, duplicate rate, user corrections, time to resolve, action success, latency, and model/API costs.
- Improve observability, retries, data deletion/export, permission transparency, and recovery from provider outages.

- [x] Show each person their own AI quality: requests by outcome, suggestions accepted,
  corrected or dismissed, AI replies saved, spend and latency, from existing records
  ([0123](implementation/0123-ai-quality-report.md)), on a page in **Your data**
  ([0128](implementation/0128-ai-quality-view.md)).

## Stage 8 — Hosted portfolio pilot

The first hosted release is a signed-in personal project for a small group of
invited friends. Start at zero cost with one Railway web service, a private
PostgreSQL service in a dedicated environment, and Railway's HTTPS URL. Use synthetic
data during staging. Measure usage and cold starts before promising ongoing
availability. The owner decides whether to pay for upgrades or a custom domain.
See [Railway's free plan](https://docs.railway.com/pricing/free-plan).

- [x] Package the signed-in workspace as a non-root container. Verify exact HTTPS origin, synthetic sign-in and trusted proxy behavior locally. See [0031](implementation/0031-hosted-workspace.md).
- [x] Document the Railway deployment settings and verify migration and readiness behavior locally. See [0032](implementation/0032-railway-pilot.md).
- [x] Add an option to close database connections when work finishes. Verify
  that writes and rollbacks work with PostgreSQL. See [0033](implementation/0033-idle-database-connections.md).
- [x] Cap anonymous sign-in starts per deployment before enabling live identity. See [0056](implementation/0056-bounded-sign-in-starts.md).
- [ ] Measure Railway sleep, cold-start latency, and combined app and database
  usage during staging. Sleep is confirmed by configuration, and cold
  start and cost are measured, in [0124](implementation/0124-railway-measurement.md); the memory fit under the Free
  plan and the database wake remain.
- [x] Implement and test the Railway-only ingress and a public HTTPS smoke check locally. See [0035](implementation/0035-railway-direct-pilot.md).
- [x] Rehearse packaged startup, migrations, and Railway-mode responses with disposable PostgreSQL (0046).
- [x] Publish a [synthetic workspace demo with screenshots](implementation/0049-workspace-demo.md) for visitors to try while the hosted pilot is unavailable.
- [x] Configure Auth0 as the pilot identity provider. Verify live sign-in, callback log privacy, and two-account isolation. See [0057](implementation/0057-auth0-pilot-identity.md).
- [x] End the provider session on sign-out (FP-056) and show the signed-in account (FP-057). See [0058](implementation/0058-provider-sign-out-and-account.md).
- [x] Keep one sign-in for a working day, with operator revocation. See [0059](implementation/0059-all-day-sign-in.md).
- [x] Guide first run, copy the user ID for joining, and publish the pilot guide. See [0060](implementation/0060-first-run-onboarding-and-joining.md).
- [x] Make the workspace usable on phones and add an automated accessibility baseline. See [0061](implementation/0061-mobile-layout-and-accessibility-baseline.md).
- [x] Follow the device's dark mode in the workspace. See [0072](implementation/0072-dark-mode.md).
- [x] Let members download their data and leave a workspace. See [0062a](implementation/0062a-export-and-leave.md).
- [x] Delete a workspace when you are its only member. See [0062b](implementation/0062b-delete-workspace.md).
- [x] Apply retention to sign-in records and sessions. See [0063](implementation/0063-sign-in-retention.md).
- [x] Publish the launch checklist and privacy notice. See [PILOT_CHECKLIST](PILOT_CHECKLIST.md).
- [x] Collect in-app feedback (0065). See [0065](implementation/0065-pilot-feedback.md).
- [x] Bound request body sizes before reading them. See [0069](implementation/0069-request-body-limits.md).
- Verify the private network and teardown (both verified 2026-11-30). Use the smallest deployment that passes these checks.
- Invite friends to use the manual task, notes, events, and reminders workflow with sample content. Collect feedback, then prioritize the next product increment. Keep a short demo and screenshots available if the free app sleeps or reaches its allowance.
- Review one external integration at a time before introducing real accounts or provider data. See [SECURITY](SECURITY.md).

AWS and Terraform were evaluated as a learning path and are deferred. Track
implemented skills and tested services in [portfolio evidence](PORTFOLIO.md).

## Commitment lifecycle in the current scaffold

```text
detected → confirmed → active → completed
    │          │         │  ↘ blocked → active
    └──────────┴─────────┴──→ canceled / disputed
```

The transition table in `services/api/src/flowpilot_api/domain.py` applies to the current local API. The broader work-item lifecycle will be specified in Stage 1 and must preserve event history.

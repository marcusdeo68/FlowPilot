# FlowPilot maintenance and implementation tracker

Updated: 2026-12-23 UTC. This file records implementation evidence, known issues, and
the next increment. Implementation notes explain design; GitHub Actions records
verification for each revision. Update this file when an item's state changes.

## Current checkpoint

- [0151](implementation/0151-visible-outcomes.md) says at the top of the page that a workspace was
  left, deleted or lost, so a phone or a collapsed sidebar shows it (FP-101). An accepted
  workspace that cannot be opened is no longer called a first run (FP-095). Client only.
- [0147](implementation/0147-removal-focus.md) keeps keyboard focus when **Delete workspace** or
  **Leave** fails or is not confirmed (FP-094). It goes to the step the message names, never
  back to the button that deletes, and stays put if the person has moved on. Client only.
- [0150](implementation/0150-all-day-events.md) keeps the date of an all-day Google Calendar
  event (FP-096). It reads "All day" with the same date in every time zone, and has no
  start-time reminder. Migration 0038 adds two nullable date columns; events imported
  earlier stay readable. Google Calendar is still switched off, and no live call was made.
- [0148](implementation/0148-browser-test-races.md) removes two timing faults from the browser
  tests: a new route that missed the next request (FP-097), and a second tab still loading
  at sign-out (FP-100). Tests only.
- [0139](implementation/0139-sign-in-pages.md) gives the pages before the workspace the 0135
  look: signed out, sign-in and its problem pages, and the Gmail, Calendar and Slack return
  pages. The problem pages' policy now allows the one fixed style by its hash; nothing else
  about sign-in changed. The invitation notice, the rail's end and full rows also fit small
  screens. Built on 0135.
- [0135](implementation/0135-strip-board.md) gives the workspace and Help their own look:
  rows are strips with a colored holder (red late, yellow today, blue event, orange waiting
  suggestion), one filled button per view, a new mark, and the Archivo font instead of
  Inter. All four palettes, light and dark. No API, migration or permission change.
- [0145](implementation/0145-ai-bad-answer.md) handles malformed HTTP 200 responses
  for AI suggestions and replies. Both return 502 and retain the reserved cost.
- [0146](implementation/0146-constraint-isolation.md) scopes the work deletion
  test to its own proposal table. Identically named constraints in other test
  schemas no longer cause a false failure (FP-099).
- [0131](implementation/0131-split-browser-ci.md) runs the browser suite in three CI jobs at
  once, because #143's 476 tests no longer fit in one 20-minute job. No test changed.
- [0132](implementation/0132-firefox-crash-in-ci.md) finds the cause of the
  intermittent Firefox crash in CI (FP-090): a Firefox bug that the browser tests' own
  wait triggered, not the redesigned page. The wait is fixed and a new smoke test covers
  the reload. No product code changed.
- [0141](implementation/0141-invitations-during-deletion.md) makes the Invitations panel wait
  while a workspace is being deleted or left, so accepting an invitation can no longer lose
  the outcome (FP-092). Client only. Built on 0133.
- [0133](implementation/0133-one-time-route-events.md) finds and fixes the cause of FP-065's
  timeout after **Accept invitation**. It was in the test, not the page: a one-time
  Playwright route can lose the events of the next request. Test-only change.
- [0138](implementation/0138-event-times.md) shows every event in the viewer's own time
  (FP-091). Today and an event's details used the event's own zone, so an imported meeting
  could read an hour off from the other views. The other zone's time now follows as a short
  note, such as "10:00 AM in London". Nothing stored or sent changed. The event, Today,
  Schedule, Week, Calendar and reminder browser tests pass locally; the PR's CI runs the
  whole suite.
- [0134](implementation/0134-dependency-updates.md) combines Dependabot #113 to #116: FastAPI
  0.167.0, httpx2 and httpcore2 2.18.1, SQLAlchemy 2.1.10 and `anthropic` 2.20.0. SQLAlchemy
  and httpx2 fix published advisories that FlowPilot's code does not reach. No code,
  migration, setting or new package. The `anthropic` bound stays at one minor version.
  No live provider was called.
- [0136](implementation/0136-reopen-precedence.md) fixes FP-078: when the profile fails to load, a
  view, filter, search, project or layout the person chooses before **Refresh workspaces** now
  stays instead of being replaced by the saved place. No API or migration change.
- [0128](implementation/0128-ai-quality-view.md) shows a person's own AI quality report at
  the end of **Your data**, for the last 7, 30 or 90 days. Missing numbers read "Unknown" or
  "Not enough data", never zero. No API, migration or permission change. Built on 0125.
- [0130](implementation/0130-gmail-deletion.md) makes the operator's `delete_gmail_data`
  also delete imported emails that no task uses, as the owner decided on 2026-12-21, and
  keeps the import record of any email that has to stay (FP-089). No migration.
- [0129](implementation/0129-drafts-startup-guards.md) makes startup enforce two promises
  about Gmail drafts: no two enabled Google features share a Google project (FP-087), and
  hosted mode refuses drafts until the owner approves the connection notice (FP-088). The
  notice is still not approved, and drafts stay off.
- 0126 adds the [live-test runbook](LIVE_TEST_RUNBOOK.md): how to test Gmail, Calendar, Slack,
  reply drafts and the AI features against the real providers, the owner's steps, and how to
  switch off safely. No live check was run and every switch is unchanged. It found
  FP-087 (startup does not check that Gmail drafts uses its own Google project) and FP-088
  (nor that the owner approved the drafts notice), both fixed in 0129. Reply checks wait
  for the page.
- [0124](implementation/0124-railway-measurement.md) adds `measure_railway`, which times
  public requests without process startup. On 2026-12-21 the first request after idle took
  9.3 s and later ones 0.2 s; App Sleeping is on in the Railway config. Usage was $0.42
  for Nov 30 to Dec 21 (about $0.59 a month), well within the Free plan's $5 a month.
  App memory peaked at 0.33 GB in 4-minute readings, but Railway's hourly and 4-hour
  summaries show up to 0.45 and 0.64 GB against the Free plan's 0.5 GB, so the memory fit
  is unresolved. FP-044 updated.
- [0123b](implementation/0123b-skipped-suggestion-counts.md) stores, with each settled note
  or email AI request, how many candidates were proposed or skipped as duplicate,
  ungrounded or not a task (migration 0035, decision 0067), and the AI quality report shows
  those rates. Billing is unchanged. Older requests show as unknown, not zero.
- [0123](implementation/0123-ai-quality-report.md) adds `GET /api/v2/ai/quality-report`:
  a person's own AI use as counts and money (requests by outcome, suggestions accepted,
  corrected or dismissed, AI replies saved, spend, latency), from existing records only
  (decision 0066). Its page is [0128](implementation/0128-ai-quality-view.md). Gaps:
  missed suggestions cannot be measured, synthetic data only.
- 0121c (see [0121b](implementation/0121b-ai-reply-drafts.md#follow-up-after-review-0121c))
  adds Anthropic's retention terms and a line about the sender to the AI reply notice, which
  the owner approved on 2026-12-19, and stops refusing ordinary replies such as "Date:
  Friday works for me". `FLOWPILOT_AI_REPLIES` stays off.
- [0125](implementation/0125-workspace-shell.md) brings the workspace
  redesign (0109a to 0110h and this note) onto main from Codex's local branch
  `0123-shell` (86200c6). It was numbered 0123 there; FP-085 and FP-086 were FP-082 and
  FP-083. The #138 audit and CI found lost focus after a fast project error, unreadable
  text on open rows in three dark palettes, a toggle that looked off while hovered,
  invitations closing on refresh, and a permission test that no longer tested anything;
  all are fixed with tests. An independent audit signed off 07c4e80, where every CI job
  passed (377 browser and 747 PostgreSQL tests). The signed-in workspace shares a
  responsive rail, quick search, compact rows, side inspector and Settings.
  Before that merge, on Codex's branch:
  Default pytest passed 1,146 with 1,089 skipped. The earlier PostgreSQL
  run passed 714 with two Help failures during edits. All five Help cases
  passed after the update. Chromium passed 341 of 371 on the first run.
  Of 30 retries, 27 passed. A sign-in timeout, a failed setup fetch and a
  task facts whitespace assertion passed on the next targeted run. These
  are incremental results across edits. An assistive technology review
  remains outstanding.
  WebKit passed two smoke cases. Firefox crashed opening a blank page
  before navigation. Retry on a working Firefox host. Pyright, Node and
  the package build passed. All 24 packaged web assets matched the source.

  - FP-0125-01. Opening Settings blocked reminder actions. Expanding the
    rail in flow leaves those actions usable. The reminders, snooze,
    multi-tab and persistence checks passed on retry. Closed.
  - FP-0125-02. Escape while renaming a checklist step also closed its
    parent. The rename handler now consumes Escape. The keyboard and
    rejected-write checks passed. Closed.
  - FP-0125-03. Reloading Events omitted projects and Calendar could
    reopen on a previous list. Request the catalog for event-only views
    and remember the schedule layout. Independent reload, project and
    workspace switch checks passed. Closed.
  - FP-0125-04. In Mint, the muted deadline label on overdue tasks was
    below 4.5 to 1. Inheriting the chip foreground restores contrast.
    The rendered label color check passed. Closed.

- [0110h](implementation/0110h-workspace-calendar.md) combines the local frontend
  with 0118 and 0119. Calendar uses scoped week reads. Desktop navigation is
  vertical and Settings contains Your data. All 38 focused calendar, preview,
  theme and Help tests passed. The independent default run passed 1,036
  checks with 988 service cases skipped. The separate PostgreSQL run passed
  633 and Chromium passed 365. A checklist token expired and one browser
  launch timed out across a host clock jump. Both passed on isolated retry.
  The 23 synthetic provider and 42 workspace checks passed. WebKit passed
  both smoke cases. Firefox crashed even on a blank page. Docker, hosted CI
  and live providers are unverified. The tested application is 4a58e19.
  Ruff, Pyright, Node and the build passed. All 22 wheel assets matched.
  FP-0110H-01 affected the accessible name of a date with a count. Select a
  busy date on a phone and run axe to reproduce the mismatch. Rendering the
  count as a decorative badge while announcing the total in the button label
  passed the three phone checks. Closed.
  FP-0110H-02 affected the mobile provider test after OAuth. Returning before
  the workspace list was restored could leave Menu closed. Wait for the list
  before opening the inbox. Eight mobile variants passed on retry. Closed.
  FP-0110H-03 covered a failed weekly read masking lost access in another
  week. A 503 followed by 401 or 403 must clear the session or workspace
  view. Prioritize access failures across all settled reads. Both Chromium
  regressions passed. Closed.

- [0121b](implementation/0121b-ai-reply-drafts.md) lets the AI write the first text of an
  empty reply, which the person still edits and approves (decision 0065, migration 0034).
  Off unless `FLOWPILOT_AI_REPLIES=1`; hosted mode refuses it unless the owner approved its
  notice (version 2 was, on 2026-12-19, in 0121c). Tested with a fake model only; no page yet.
- [0122](implementation/0122-reply-draft-safety.md) fixes FP-083 and FP-084: Check Gmail
  also looks outside the email's thread, and the 90-day cleanup keeps an email while its
  reply is saving or uncertain.
- [0121a](implementation/0121a-gmail-reply-drafts.md) saves a reply the person approved
  as a draft in their Gmail, through a separate Gmail drafts connection (decision 0064,
  migration 0032). Nothing is sent. Off unless `FLOWPILOT_GMAIL_DRAFTS=1`; no page yet.
  Open verification gaps: never run against real Gmail, including whether Gmail keeps the
  draft's Message-ID; the owner has not approved the connection notice yet.
- [0120](implementation/0120-scheduled-cleanup.md) lets a weekly GitHub Actions job start
  the retention cleanup with a key that can do nothing else (decision 0063, no migration).
  The key and both secrets are set, and the first manual run finished.
- Follow-ups from the audits of #124 to #128: an email is not sent again after a change
  of view or a proxy timeout, a provider's long wait is not slept through, half-typed
  dates survive **Suggest task**, overlapping Calendar imports do not add a returned event
  twice, and the same encryption key under two IDs is refused at startup.
- [0118](implementation/0118-slack-import.md) connects one fixed Slack workspace and
  imports messages the person marked 📥 when they click **Import marked messages**
  (decisions 0061 and 0062, migration 0031). Ending the access deletes the imported
  messages. It is behind `FLOWPILOT_SLACK`. A live check on 2026-12-15 confirmed that
  Slack returns full message text with only `reactions:read`. Open gaps: the whole flow
  has not run against real Slack.
- [0114](implementation/0114-email-suggestions.md) suggests tasks from one imported
  email when the person chooses **Suggest tasks with AI** (decision 0060, migration
  0030). Up to five suggestions belong to the email's source and are reviewed one by
  one. Both disclosures have new versions, so everyone who uses AI suggestions must turn
  them on again. The owner approved the two disclosure texts on 2026-12-15. Open
  verification gap: the email prompt has not been run against the real model.
- [0115](implementation/0115-key-rotation.md) adds `reseal_tokens`, which moves stored
  provider tokens to a new encryption key so an old one can be removed (decision 0059,
  no migration). Open verification gap: it has not been run on the live deployment.
- [0117](implementation/0117-calendar-import.md) connects Google Calendar and imports
  the next 14 days as private events when the person clicks **Import next 14 days**.
  Importing again follows Google, but never overwrites an event the person changed,
  shared or deleted (decision 0058, migration 0029). It is behind `FLOWPILOT_CALENDAR`
  and tested only with a fake Google. The Google Cloud projects, clients and Railway
  variables for Gmail and Calendar were set up on 2026-12-14; both switches are still
  off. Open verification gap: one check of each with a real test account. Fixes FP-082.
- [0116](implementation/0116-shared-connections.md) moves Gmail's connection rules into
  code every provider can share (decision 0057, migration 0028). Behaviour is
  unchanged. It prepares Google Calendar (0117) and Slack (0118).
- [0113](implementation/0113-gmail-import.md) imports emails labelled
  **FlowPilot** into the Private inbox when the person clicks **Import labelled
  emails**: up to 20 per click as private plain-text sources, never the same email
  twice (decision 0055, migration 0027), with expiry handling and 90-day retention
  for unused imports (decision 0056). It is still behind `FLOWPILOT_GMAIL` and
  tested only with a fake Google. Open verification gap: one check with a real
  test Gmail account before it is offered (see the note's Limitations).
- [0111](implementation/0111-gmail-connect.md) connects one Gmail account per
  person, read-only, behind `FLOWPILOT_GMAIL` (off by default). It covers
  connect through a confirmed, session-bound OAuth return; reconnect;
  disconnect with best-effort revocation; export; `delete_gmail_data`; and
  retention. Refresh tokens are sealed with AES-256-GCM bound to their row
  (decisions 0053 and 0054, migration 0026).
- AI task suggestions ([0068](implementation/0068-ai-task-suggestions.md)) are
  **on in the Railway pilot** since 2026-12-14: Claude Haiku 5.5, priced at
  $0.10/$0.50 per million tokens, with a $2 monthly budget and 20 requests per
  person per day. A smoke call from inside the container returned two
  candidates.
- [0110g](implementation/0110g-workspace-palettes.md) restores a more
  visible rose cloud and adds four color schemes in Settings. Each
  follows the device theme and is saved in the browser. All 29 focused
  contrast and browser checks passed. FP-0110G-01 covered release overlap
  where a previous workspace page has no palette selector. The new script
  skips chooser setup in that case. Verify workspace startup with the
  older markup. This passed in Chromium. The broad run passed 1,394
  cases and reported three failures. All three passed on the final
  retry. The original run used an earlier test callback and had two
  loading timeouts. WebKit smoke and the package build passed. Firefox
  failed before navigation. Docker and hosted CI are unverified.

- [0110f](implementation/0110f-mint-workspace.md) moves navigation and
  invitations above the list, adds Due soon and High priority, and holds
  item metadata until the row opens. On phones, Menu contains workspace
  and account controls. FP-0110F-01 was found in the UX review. The open
  desktop invitation panel could cover controls after Tab. The panel now
  starts below navigation and closes when focus leaves the workspace bar.
  The desktop Escape and forward Tab check passed. FP-0110F-02 concerns
  dismissing a reminder with Menu closed at phone width. Focus now returns
  to Menu when the reminder settings control is hidden. The full PostgreSQL
  and Chromium suite passed all 1,380 collected cases. The new closed-menu
  reminder case passed separately. Both WebKit smoke cases passed. Firefox
  failed before navigation. Docker and hosted CI remain unverified.

- [0110e](implementation/0110e-compact-work-list.md) condenses Today and
  Work items, groups controls under More actions and moves reminders into
  sidebar Settings. The final local PostgreSQL and Chromium suite passed
  all 1,377 tests. The independent rerun passed 30 focused cases. Both
  WebKit smoke tests passed. Firefox crashed before page load, Docker
  was unavailable and the local revision has no hosted CI result.
  FP-0110E-01 surfaced in review. Collapsing a canceled item with a delete
  prompt could hide the Keep action and leave navigation locked. Closing a
  row now clears an unanswered prompt. Verify by reopening the row,
  checking that the prompt is gone and that a sent delete still settles.
  FP-0110E-02 extends that case to a pending request. Hold a deletion,
  collapse the row and return 429. The refused write used to leave its
  prompt hidden and block navigation. The refusal now clears that prompt
  if hidden. Verify keyboard focus and a fresh retry with a delayed 429.

- [0110d](implementation/0110d-sand-workspace.md) gives Today and Work items
  a sand and dark jade layout with expandable details. Browser review caught
  FP-0110D-01. Opening Task details moved the toggle away from the pointer.
  The overview now reserves space for it. Chromium checks its position before
  and after expansion. The sand run passed 1,370 cases. Three phone tests
  had collected the old project label before the prefix changed. All 14
  independently recollected card and recovery tests passed. The new row
  replaces the original Task details control.

- [0110c](implementation/0110c-task-editor.md) groups optional task fields
  behind Project, priority & repeat. Desktop and phone screenshots were
  captured with synthetic data. The independent run passed 1,372 tests.
  All five recurrence cases passed separately, including the added case.
  Firefox setup, container checks and hosted CI remain unverified.

- [0110b](implementation/0110b-jade-workspace.md) revises the initial color
  scheme and puts filtering, project creation, adding another workspace, and
  secondary card actions behind explicit controls. The independent PostgreSQL
  and Chromium suite passed 1,372 tests. Six setup tests passed after the
  final first-workspace refresh correction. Firefox startup, Docker image
  smoke and hosted CI are still verification gaps.

- The frontend first pass is in progress on `0110-mint-workspace`. The
  workspace palette and navigation have been revised, and Today uses two
  summary columns when there is space. The independent full run passed 1,370
  tests with real Chromium and PostgreSQL while final refinements were underway.
  The final candidate passed 33 focused checks, the package build, and two WebKit
  smoke cases. Firefox startup and Docker image smoke remain local verification
  gaps. See [0110](implementation/0110-workspace-visual-pass.md).

- Live pilot check on 2026-12-14 (two test accounts on Railway and Auth0, PILOT_CHECKLIST §3):
  sign-in, a 20-minute idle session, Sign out then a password prompt, privacy
  between accounts (a direct export request for the other account's workspace
  returned 403), invitation then notice then accept, download, leave, delete, and
  in-app feedback all passed; `railway ssh` now works from the owner's computer.
  Fixes: the guides say **Reset password**, as Auth0's page does, and leaving a
  workspace clears "Invitation accepted." (FP-080). FP-044 closed. Not changed:
  **Sign out** stays visible when signed out, because it also ends the Auth0
  session (0058), and Auth0's logout confirmation remains because FlowPilot
  requests no ID token ([0058](implementation/0058-provider-sign-out-and-account.md)).
- [0109b](implementation/0109b-work-cards.md) turns work rows into cards:
  a priority or event edge, colored chips for status, priority, due and
  visibility (the row's text is unchanged; separators are visually hidden),
  a hidden checklist progress bar, and button roles (one filled status
  action per card, outlined secondary, red danger) across all views.
- [0109a](implementation/0109a-design-foundation.md) starts the redesign:
  a violet and indigo "Flight Deck" palette in light and dark, one accent
  per view with a route stripe under the header, pill buttons with
  secondary and danger roles, and a sidebar for the workspace switcher and
  views on wide screens (one column on phones). Markup changes are wrappers
  and hidden icons; every ID, role and accessible name is unchanged.
- [0107b](implementation/0107b-first-run-guidance.md) shows a notice under
  **Choose a workspace** when an invitation is waiting, with **Go to
  invitations**; the first-run welcome points to **Help**; and a refused
  empty-list probe now says the list is unavailable next to **Retry work
  list** (#109 audit follow-up). At the 20-row limit the notice reports a lower
  bound. A fast checklist validation response now returns focus to the correction
  field before a keyboard user retries (FP-079).
- [0107a](implementation/0107a-help-and-welcome.md) adds a **Help** link that
  opens the friend guide at `/api/v2/help` (static, no script, decision 0051),
  with a bold no-backups warning under **Getting started**, and a welcome
  message for friends in the launch checklist.
- [0105b](implementation/0105b-remember-where-i-was.md) reopens FlowPilot on the
  last workspace, view and Work items choices, saved in this browser by user ID
  (decision 0049). Sign out forgets it. No API or migration change.
- [0105a](implementation/0105a-unfinished-by-default.md) starts Work items on
  **Unfinished** (open, active and blocked tasks plus scheduled events) through
  a new `task_status=unfinished_work` filter, and explains any finished or
  saved item that leaves the list on screen. **New task** on Today is due today.
  Resolves FP-075.
- [0103](implementation/0103-background-reminder-notifications.md) adds opt-in
  **Background notifications**: while a FlowPilot tab is open, a reminder that
  appears while the page is unfocused or hidden shows one OS notification with
  constant text ("You have a reminder"). A same-origin service worker with no
  fetch handler shows it; a hidden tab makes one timed request when a reminder
  can appear, never a periodic poll (decision 0047). No API, migration or
  third-party change. 14 Chromium tests and four mutation checks; the #107
  audit found that five events already under way stopped the hidden-tab wake
  (fixed, with regression tests). The second audit found that a device clock
  ahead of the server lost an event's notification, hidden tabs never woke for
  due tasks, and overlapping wakes leaked a timer; all fixed, each with a test
  that fails on the audited revision.
  Planned, not a defect: closed-app delivery needs Web Push and a scheduler,
  which Railway's Free plan cannot run (owner decision). Gaps: the real
  permission prompt, Firefox and WebKit, and devices (FP-009).
- [0108](implementation/0108-links-from-other-sites.md) lets a link from
  webmail or chat open the workspace page (decision 0050). Data routes keep the
  same-origin rule. Resolves FP-077.
- [0104](implementation/0104-sign-in-recovery-pages.md) turns the two sign-in
  conflicts from raw JSON into readable pages and gives every sign-in problem page
  a fixed same-origin link forward. Status codes are unchanged. Resolves FP-074.
- [0101](implementation/0101-cross-browser-editor-recovery.md) verifies stale
  task editor keyboard recovery in Firefox and WebKit as well as Chromium.
  FP-009 still tracks physical devices and screen-reader validation.

- 0100 adds the coverage the #103 audit asked for, with no product change:
  `tests/test_recovery_focus_browser.py` covers sharing and checklist writes
  whose result is uncertain (503 or a lost response) and two guards for focus
  a person moved elsewhere. The 4 uncertain-write cases fail on the JavaScript
  before 0099 (`83bb6a9`); the guards fail when their `focusLost()` check is
  removed. The FP-073 resolution now states exactly what is tested.

- [0099](implementation/0099-work-action-recovery.md) covers the remaining
  FP-073 paths. Failed sharing, checklist and project writes and failed
  event detail reads now restore focus to an actionable control.

- [0098](implementation/0098-editor-save-focus.md) restores keyboard focus
  after task and event editor save failures. A recoverable error returns
  focus to Save. A conflict or unconfirmed save leads to Cancel or Close,
  then Retry. The two stale-save Chromium cases reproduced the issue on
  `5906074`. Remaining FP-073 cases are listed below.

- [0097](implementation/0097-work-focus-restoration.md) restores keyboard
  focus after **Retry work list** and successful task status changes or
  event cancellation. Retry and event cancellation focus the current
  heading. Task updates focus the updated row or the heading if its filter
  removes it. **Undo completion** still takes focus after completing a task.
  A failed retry returns to the available recovery control. The remaining
  editor and write cases are tracked in FP-073.

- [0096](implementation/0096-status-change-failure-focus.md) keeps keyboard
  focus when a status change conflicts or is not confirmed (FP-072, found by
  the #98 audit). After a 409, a 5xx or a lost response from a task status
  button, **Undo completion** or a row's **Cancel event**, focus moves to
  **Retry work list** unless the person had moved it to a usable control. The
  shared check `focusLost()` now also treats a disabled control as lost.
  Browser only; no server change. Also: the `pg_proc` lookups in the note and
  work deletion tests filter on the current schema, and one 0095 note line is
  rewrapped. Builder: 10 Chromium cases (9 fail on `1c53476`; the guard
  passes), a mutation check on the event focus timing. Open follow-ups:
  FP-073. Gaps: a real-device and screen-reader pass (FP-009).

- [0095](implementation/0095-delete-inbox-sources.md) lets a source's owner
  permanently delete a Private inbox source that no task uses
  (**Delete permanently…** in its details). `POST /sources/{id}/delete` runs
  under a per-source erasure grant (migration `0025_source_deletion`) and
  deletes the source, its task suggestion, that suggestion's history and the
  source's creation audit row (decision 0046). `link_evidence` and `suggest`
  now wait for a concurrent deletion. The same migration closes FP-070 for
  notes. Builder: 16 PostgreSQL and 10 Chromium tests, eight mutation checks,
  314 related PostgreSQL and all 228 browser tests, and the hosted image
  rehearsal passed. Gaps: a real-device and screen-reader pass
  (FP-009).

- [0094](implementation/0094-denied-change-focus.md) keeps keyboard focus when
  a work change is denied (FP-071, found by the #96 audit). `clearDeniedWork`
  now ends with `focusAfterDenied()`, which focuses **Retry work list** (or
  **Refresh workspaces** when Today or Schedule is unavailable) only if the
  focused control was removed or hidden. Browser only; no server change. The
  0055 note no longer points to a finished Stage 2 item. Builder: 12 new or
  strengthened Chromium cases (11 fail on `11eadd7`, all pass with the fix).
  Gaps: a real-device and screen-reader pass (FP-009).

- [0092](implementation/0092-delete-canceled-work.md) lets the creator
  permanently delete a canceled private task or event (**Delete permanently…**
  with an in-row confirmation). `POST /work/{id}/delete` runs under a per-item
  `work` erasure grant (migration `0024_work_deletion`), deletes the item's
  checklist steps, evidence links and history, keeps linked sources, and keeps
  the creating suggestion accepted with its task link cleared. The inbox then
  reads "Accepted. Its task was deleted." (decision 0045). A catalog test fails
  if a new table references `work_items` without being handled, and the `work`
  guard re-checks the item when its history is deleted (the `note` guard gained
  the same in 0095: FP-070, from the #95 audit). Builder: 10 PostgreSQL and 8 Chromium
  tests, 337 related PostgreSQL and all 212 browser tests, and the hosted image
  rehearsal passed. Gaps: a real-device and screen-reader pass (FP-009).

- [0091](implementation/0091-delete-archived-notes.md) lets a note's author
  permanently delete it after archiving it (**Delete permanently…** with an
  in-card confirmation). `POST /notes/{id}/delete` runs under a per-note
  erasure grant (migration `0023_note_deletion`), detaches Private inbox copies
  with a random `deleted-note:` reference, and deletes the note's history and
  the note (decision 0044). A guard written as one `IF` failed with a
  "no field" error on other history tables instead of the append-only error.
  It was caught by a new test and fixed before review. Builder: 7 PostgreSQL
  and 6 Chromium tests, 221 related PostgreSQL and 41 browser regression tests,
  and the hosted image rehearsal passed. The 0090 note's midnight rationale and
  overflow text were corrected (#94 audit). Gaps: a real-device and
  screen-reader pass (FP-009).

- [0090](implementation/0090-advance-task-reminders.md) adds **Remind about due
  tasks** (on the due date, or from 1, 2 or 7 days before). `GET /reminders`
  takes an optional `task_lead_days` (0-7; 422 past 9999-12-31) and returns
  visible unfinished tasks in that date range in due order, with the response
  shape and limits unchanged. The browser labels heads-ups (**Due tomorrow**,
  **Due Friday, …**), keys them `task:<id>:<due>:before` so a dismissed heads-up
  keeps the due-day reminder, relabels at local midnight, and saves the choice
  with 0089's entry. No migration or index (decision 0043). Builder: 2 new
  PostgreSQL tests and 3 new Chromium cases (all fail on the 0089 code; the
  midnight and cross-tab cases also fail with their specific fix removed); the
  hostile-storage case now covers the new setting and a malformed key. Gaps: a
  real-device check and a manual screen-reader pass (FP-009).

- [0089](implementation/0089-persistent-reminder-choices.md) remembers
  reminder on/off, settings, snoozes and dismissals per user and workspace in
  this browser (`localStorage`: IDs, opaque keys, allowed values and times, no
  titles or tokens). Reloads and new tabs keep them, open tabs stay in step, and
  Sign out removes them. Stored data is validated as untrusted and can only
  hide server-authorized reminders. No API or schema change. No browser/OS
  notifications or closed-app delivery (decision 0042). Builder: 10 new Chromium
  cases (all fail on the earlier code); 16 reminder tests and 26 layout, axe,
  smoke and preview tests passed. Gaps: a real-device Safari storage-eviction
  check and a manual screen-reader pass (FP-009).

- [0088](implementation/0088-first-run-name-focus.md) fixes FP-065's name
  variant. The first-run default **My workspace** is no longer written into a
  name box that already has focus, so typing during a slow first load is never
  appended to it. The browser test helpers now wait for the workspace list to
  settle, signalled by **Refresh workspaces** being visible and enabled. The
  invitation lifecycle test asserts the Accept decision's status. FP-065 stays
  open for its timeout variant. Builder: a new `focused` case (fails on the
  earlier code); 185 browser tests passed; the FP-065 test passed 5 of 5.

- [0087](implementation/0087-hide-empty-blocked-shortcut.md) shows **View
  blocked tasks** on Today only when a task the viewer can see is blocked.
  Each Today load sends one `work-page?limit=1&task_status=blocked` check,
  with version guards against late answers. A 403 clears Today, and other
  failures show the button as before. Focus moves to the Today tab if the
  focused button hides. Client only. Builder: 5 new Chromium cases (all fail
  on the earlier code); 37 affected browser tests passed.

- FP-069 follow-up to [0079](implementation/0079-workspace-ux-polish.md):
  removing your own workspace access now reports "Access removed." in the
  workspace status line when the access panel hides because no workspace is
  left or the reload failed, and moves focus to the workspace name box. Found
  by the #83 independent audit. Two new browser cases fail on the earlier code.

- [0085](implementation/0085-private-evidence-history.md) closes FP-068: a
  private evidence link no longer changes a task's version or update time, and
  its `evidence_linked` event is shown only to the linker (migration 0022
  records each event's link visibility; older events fail closed). The export
  filters evidence and history before its caps. 26 new PostgreSQL cases.

- [0084](implementation/0084-evidence-indicator.md) closes FP-066: View source
  evidence appears only on tasks with evidence the viewer may see. Every work
  item response carries `has_evidence`, set per viewer by one batched query
  through `access.may_see_evidence`, so a private link never shows for anyone
  but its owner, including the workspace owner (decision 0040). Builder: 14
  new PostgreSQL cases and 1 Chromium case. 225 affected API tests and 10
  affected browser tests passed. Three browser tests changed to match.

- 0079 puts the work first on the
  [workspace page](implementation/0079-workspace-ux-polish.md). It follows a
  new-user walkthrough at 1280 and 390 px.
  - Invitations moves to the bottom of the page.
  - On first run (no workspace), only the welcome text, Create workspace and
    Invitations show; the view tabs and panels return once a workspace
    exists.
  - The four Work filters share a responsive grid (one row on desktop, two
    columns on a phone), and Create project follows the work list.
  - The In-app reminders toggle is outlined when off.
  - PILOT_GUIDE no longer says deleted data may remain in backups; like the
    pilot checklist, it says there are none and advises downloading (Codex
    review).
  - No ID, label, API or migration changed (decision 0039).
  - Deferred: View source evidence on manual tasks (new FP-066), and hiding
    View blocked tasks when nothing is blocked (planned).
  - New `tests/test_workspace_layout_browser.py` (14 cases). Three Codex audits
    found transition bugs: a flash before the first list, a failed reload
    hiding the setup and invitation controls, a masked reload error after the
    final delete or leave, a stale view after losing the last workspace, and
    a decided invitation that stayed actionable when the reload after it
    failed.
    All are fixed, each with a route-controlled regression that fails on the
    earlier code. Builder: the new file plus the 10 affected browser suites,
    the 0075 smoke and the preview passed (142 at `e436730`; reruns after the
    final fix are recorded in the PR). Ruff, format, pyright 1.1.407 and
    `node --check` are clean.

- [0083](implementation/0083-merge-friendly-docs.md) gives STATUS, LEARNING
  and DECISIONS git's built-in `union` merge driver, so parallel PRs that each
  add an entry no longer stop a rebase. Whoever rebases reviews those diffs for
  duplicates and order. Feature PRs no longer recount PORTFOLIO. Process and
  configuration only; no app, test or CI change. Checked with a scratch rebase
  and `git check-attr`.

- [0082](implementation/0082-browser-ci-time-budget.md) raises both browser
  job limits from 10 to 20 minutes after three runs lost their test window
  during Playwright setup. The Chromium suite runs before the headless
  preview. Firefox and WebKit run in their own smoke job. See FP-067.

- [0081](implementation/0081-mobile-sign-in-targets.md) gives FlowPilot's
  sign-in, callback and provider-return form buttons 44 px tap targets. The
  sign-in policy authorizes one exact style hash and preserves its form and
  frame restrictions. Mobile Chromium checks all three screens at 360 px,
  414 px and 360 px with a dark preference. Builder verification passed 79
  login HTTP, mobile and sign-out tests, Ruff and Pyright. FP-009 remains
  partial.

- [0080](implementation/0080-pilot-measurements.md) gives the operator a
  repeatable procedure for paired public checks after idle, time from
  **Continue sign-in** to a selectable workspace, and seven-day usage based
  on same-cycle deltas for the app and PostgreSQL. The launch checklist links
  to it. Builder verification passed seven mocked and synthetic workflow
  tests, the PowerShell timing check and the usage calculation. Live signed-in
  and usage measurements remain open under FP-044.

- [0075](implementation/0075-browser-engine-smoke.md) exercises synthetic
  sign-in, creating a task, persistence after reload, and light/dark CSS in
  a focused Firefox and WebKit CI job. The existing Chromium job runs the
  same smoke alongside its full suite. The sign-in fixture defaults to
  Chromium. Builder: the Chromium smoke and existing cross-site sign-in
  regression passed together. The WebKit smoke passed independently. Ruff,
  formatting, and the locked dependency check passed. A local headless
  Firefox startup timed out in the builder's managed Windows session.
  The independent audit of `ae1a263` passed 1,081 tests with no skips, plus
  both alternate-engine smoke cases on Windows. CI run `47076531289`
  passed all eight jobs, including 157 Chromium tests and the Firefox and
  WebKit cases on Linux. FP-009 remains partial.

- 0078 keeps the [workspace preview](implementation/0040-local-workspace-preview.md)
  working. It follows up on FP-064 and the 0076 audit's two lows. The CI
  browser job now runs `tests/workspace_preview.py` headless after the browser
  suite, so a fixture change that breaks the preview fails CI. The preview also
  keeps a `*_test` database already named in `FLOWPILOT_TEST_DATABASE_URL`,
  falling back to `flowpilot_test`, so parallel local runners (FP-063) and CI's
  service database work. An empty setting is an error rather than a silent
  fallback. The shared `pg` fixture now also checks, on the live connection
  and before creating or migrating any schema, that the database PostgreSQL
  actually selected ends in `_test`. A URL naming a `*_test` database with a
  `dbname` query option pointing elsewhere is refused
  (`tests/test_test_database_guard.py`). These three points come from the Codex
  audit of `be59a73`. Its re-audit asked for a schema-qualified
  `pg_catalog.current_database()`, the same check before the teardown
  `DropSchema`, and a note that the negative test only reads the disposable
  server's maintenance database. All three are done. No app behavior changes. Builder: the preview passed
  headless against a separate `flowpilot_preview_test` database and with the
  default; the guard tests and `test_postgres.py` passed (37). A fresh-context
  audit of `8445a6b` found no high or medium issues and passed every check, but
  host memory pressure killed its full suite. Its one low is fixed: the root
  engine is now always disposed at teardown. The builder's full run of
  `d096a2d` passed 1,122 with one unrelated, unreproduced browser timeout
  (FP-065).

- [0077](implementation/0077-write-rate-limits.md) limits how fast each
  account can make changes (decision 0038) and resolves FP-061. Every request
  admitted by `write_identity`, and every `POST /api/v2/session`, counts one
  write for the verified issuer and subject against a one-minute and a one-day
  window (defaults 120 and 2,000; optional `FLOWPILOT_WRITE_LIMIT_PER_MINUTE`
  10 to 10,000 and `FLOWPILOT_WRITE_LIMIT_PER_DAY` 100 to 1,000,000, checked at
  startup). Migration `0021_write_limits` adds `write_rate_limits` (counts and
  window starts only, no foreign key, not exported); one
  `INSERT … ON CONFLICT DO UPDATE` in its own committed transaction admits or
  refuses each write, so parallel requests cannot pass the limit. A refusal is
  429 with `Retry-After` before the route runs and consumes no quota; a
  limiter failure is 503 (fail closed). Reads, searches, sign-out and sign-in
  are not counted. `purge_expired` deletes counters 2 days after their day
  window started. The browser shows a general "You're making changes faster
  than FlowPilot allows" line; feedback and AI keep their own cap messages and
  the task editor re-enables Save after a 429. The only existing test edit is
  the schema head literal in `test_feedback.py`. Builder: the new
  `test_write_limits.py` (34 passed, 36 after the audit fix below) and `test_write_limits_browser.py`
  (3 passed), Ruff, the format check, Pyright 1.1.407, `node --check` and a
  link check passed locally. The wider affected-suite run and the hosted image
  rehearsal were stopped by host memory pressure and are left to CI and the
  independent audit. The Codex audit of `38ecbdd` withheld sign-off with a
  medium finding: refusals stored limit + 1, which could overwrite admitted
  counts if limits were lowered mid-window, and `interval '1 day'` changes
  length across DST in a non-UTC session. Fixed: a conditional upsert (`WHERE`
  skips the update on refusal, and a same-transaction read computes
  `Retry-After`), fixed 60 s and 86,400 s windows, and UTC-normalized
  timestamps, with two new tests. The DST test fails against the old SQL.
  The re-audit of `564fcf3` signed off (1,119 passed, 0 skipped, CI green)
  with one low: the browser notice cleared on the read-only title search but
  not after a successful feedback send or AI request. It now clears only on a
  successful counted change; two new browser tests cover both. After rebasing
  onto SQLAlchemy 2.1.9, the limit suites (41) and the feedback and AI browser
  suites (18) passed.

- [0074](implementation/0074-sqlalchemy-upgrade.md) upgrades the locked
  SQLAlchemy dependency from 2.0.57 to 2.1.9, following Dependabot #40.
  A targeted lock refresh preserves the other package versions. The
  PostgreSQL workspace continues to select psycopg 3 explicitly and
  Alembic's single head remains `0020_ai_usage`. The locked install,
  package compatibility check, Ruff, formatting, and Pyright 1.1.407
  passed. The storage, PostgreSQL, login transactions, and retention
  suites passed 64 tests with real PostgreSQL and zero skips.
  The independent audit of `7f57880` passed 1,080 tests with real PostgreSQL
  and Chromium, with zero failures or skips. It verified all 72 SQLAlchemy
  archive hashes against PyPI and checked the connection URL and pool modes.
  [Candidate CI](https://github.com/marcusdeo68/FlowPilot/actions/runs/47060906988)
  passed all seven jobs. The rebase kept the dependency files identical.

- 0076 refreshes the [demo screenshots](implementation/0049-workspace-demo.md)
  from the current UI and adds dark-mode captures. With
  `FLOWPILOT_CAPTURE_PREVIEW=1`, `tests/workspace_preview.py` now captures each
  panel twice through `page.emulate_media(color_scheme=...)`, writing
  `today`, `review`, and `task` PNGs plus `-dark` copies; the light captures are
  now explicitly light. The test's steps and assertions are unchanged. The six
  synthetic captures from 2026-12-02 (16 to 35 KB each) replace the
  three in `docs/demo/`; the README shows Today as a light/dark pair, and the
  0049 note shows each step in both schemes. Running the capture exposed
  FP-064: the preview had not run since 0058, because it did not import the
  `login_browser_provider_logout` and `login_browser_context` fixtures that
  `login_browser` gained in 0058 and 0061. It now imports them as the other
  browser suites do. Builder: the preview passed with and without capture,
  Ruff, the format check, and Pyright 1.1.407; the link check over the README,
  portfolio, tracker, and 0049 note passed. The independent audit of
  `010c906` signed off: 1,080 passed, 0 skipped, CI green. FP-064 reproduced on
  the base. The capture regenerated byte-identical review and task images,
  while Today differs only in its displayed times. Its two lows predate this
  change: the preview hard-codes `flowpilot_test`, and CI does not run the
  preview. Both are fixed in 0078.

- 0073 rewrites the [README](../README.md) top section and the
  [portfolio summary](PORTFOLIO.md) for reviewers. Docs only; no note, because
  no behavior changes. The README now opens with the pitch, status, the 0049
  Today screenshot, features, architecture, security, testing, limitations,
  and a documentation map; the old list is relabelled "Legacy loopback
  dashboard (early prototype, local only)", because its "SQLite" and "No
  authentication" bullets read as describing the signed-in workspace. The
  portfolio no longer says model inference is future work (0068 shipped) and
  cites a note, decision, test, or workflow for each claim. Counts are taken
  from this revision: 20 migrations, 54 test modules, 73 numbered notes, 37
  decisions, and 63 tracked issues (57 resolved, 6 open); the test total is
  the 1,079 recorded at the `e0e6d50` (0072) audit. Limitations list no email, chat,
  or calendar integration, no live AI evaluation, undelivered invitations, no backups,
  the unstarted friend pilot, FP-009, FP-061, and FP-044. The README's
  **Verify changes** list gains `workspace-data.js`, which CI already checks;
  everything from **Run locally** down is otherwise unchanged. A one-off
  link and anchor check over both files passed.

- [0072](implementation/0072-dark-mode.md) makes the workspace follow the
  device's dark mode (decision 0037). Every color in `workspace.css` is now a
  `--fp-*` token: `:root` keeps the previous light values exactly, and one
  `@media (prefers-color-scheme: dark)` block overrides them. The CSS sets
  `color-scheme: light dark` and `workspace.html` adds the matching meta tag
  before the stylesheet, so native controls follow. No toggle, JavaScript,
  dependency, migration, API, setting, or CSP change. Contrast in both
  schemes meets 4.5:1 for text and 3:1 for focus rings and control borders
  (lowest dark text pair: button text 6.02:1; lowest dark non-text pair:
  control border on the reminder popup 4.29:1). Builder: the new
  `test_dark_mode.py` (9) and `test_dark_mode_browser.py` (1) suites, the
  phone and axe suites with new `360-dark` cases (all views, week, AI panel,
  checklist, feedback), the sign-in browser suite (unedited), Ruff, the
  format check, Pyright 1.1.407, and `node --check` passed locally.
  The independent audit (Codex) of `e0e6d50` signed off: 1,079 passed, 0
  skipped (545 ordinary, 378 PostgreSQL, 156 browser), CI green. Light
  captures at 360 and 1280 px were identical to the base. Its one low finding,
  that the literal check missed named colors such as `rebeccapurple`, was fixed
  in `14904bd` with a property-aware check and a regression test; the final
  rebased head `bd24bb2` passed CI (run 47052445822). Merged as
  `e8a5f14` (#76) and live. Sign-in interstitials and the legacy dashboard
  stay light; forced-colors mode is untested.

- 0071 refreshes dependencies, replacing open Dependabot PRs #2, #3, #18,
  #38, #39 and #41: FastAPI 0.165.0, httpx2 and httpcore2 2.16.2, Playwright
  1.65.2, Ruff 0.17.6, `actions/checkout` v7.0.1 and `actions/setup-python`
  v7.1.0 (pinned by commit SHA). FastAPI 0.164 adds its own optional body
  size limit (`max_body_size`), which FlowPilot leaves unset, so the 0069
  middleware remains the only active limit; its tests are unchanged. SQLAlchemy stays on 2.0.x (`<2.1`): #40 (2.1.9) is a
  minor-version upgrade with removed deprecations, deferred to its own
  deliverable. No code, migration, or setting changes. Builder: request-limit
  and AI suites (285 passed), Ruff, the format check, and Pyright 1.1.407
  passed locally. The independent audit of `f35a9a7` signed off (1,064
  passed, CI green; all 33 new lock hashes match PyPI; the action SHAs match
  their tags). Its one low finding, this entry's middleware-order wording, is
  corrected here.

- FP-063 documents how concurrent local runners use separate PostgreSQL test
  databases in the existing Compose project. A login migration test passed
  against `flowpilot_codex_test`. A live advisory-lock probe confirmed that a
  held lock blocks a second connection in the same database, while the other
  database can acquire the same lock key. See
  [parallel test setup](implementation/0013-local-postgres-tests.md#run-tests-in-parallel).

- [0070](implementation/0070-tidy-work-items.md) tidies Work items: an
  **Unfinished** task status (open, active, or blocked tasks) on every
  work-page route, and **Sort by** Due date or Priority (tasks only, undated
  last, ties newest first) through new `work-page/sorted` routes that page by
  value cursors bound to their workspace, sort, and filters (decision 0036).
  The default list's requests and `{items, next_after}` contract are
  unchanged. A repeated row or a refused cursor on **Load more** restarts the
  list. No migration, dependency, setting, or index. Builder: the new unit,
  PostgreSQL, and Chromium suites, the existing page, event, project,
  priority, sharing, reopen, recurrence, checklist, week, request-limit,
  sign-in, and phone suites (unedited), Ruff, the format check, Pyright
  1.1.407, and `node --check` passed locally. The independent audit of
  `d697ac2` signed off (1,064 passed, CI green; randomized traversal, filter
  and hidden-row cursor probes found no defect). Its one low finding, that
  pattern-failing cursors get the standard validation 422 rather than the
  fixed detail, is resolved by correcting API_CONTRACTS and the note.

- [0068](implementation/0068-ai-task-suggestions.md) adds optional AI task
  suggestions from pasted text, off by default (`FLOWPILOT_AI_SUGGESTIONS=0`).
  When the operator enables it with an Anthropic key, both prices, and a
  monthly budget, each person opts in under **Private inbox** and clicks
  **Suggest tasks** next to the disclosure for every request. The model
  (Claude Haiku 5.5 by default, official SDK `anthropic`, 2.20.x since 0134) answers
  through one forced tool; a pure `postprocess` keeps only grounded
  commitments and requests, each stored as a private source with the ordinary
  pending proposal, so nothing is a task until accepted. Caps: 20 calls per
  person per rolling day (429) and a UTC-month budget with worst-case
  reservations (503), checked under an advisory lock; a reused `request_id` is
  409. Migration `0020_ai_usage` adds `ai_consents` and `ai_usage` (metadata
  only, 90-day retention, exported under `ai`) and refuses to downgrade while
  rows exist. Decision 0035. Evaluation harness
  `python -m flowpilot_api.eval_suggestions` (fake run 33/33; live run not yet
  done). Builder: full suite in batches, Ruff, format check, Pyright 1.1.407,
  build, `node --check`, `uv lock --check`, and the fake evaluation passed
  locally. The route's body limit is 32 KiB in `request_limits.py`. The
  independent audit of PR #71 signed off conditionally; its follow-up fixes:
  scheme-less links and separated phone numbers in titles are now rejected
  (M1); `ANTHROPIC_CUSTOM_HEADERS` is refused and the SDK's HTTP client ignores
  proxy, CA, and base-URL variables (M2); a filter drops SDK debug records even
  from child loggers set to DEBUG (L2); `delete_ai_data` removes a person's AI
  rows on account removal (L4); the reservation covers 4 tokens per code
  point (L5); reservations are stamped with the checked clock (L6); numeric
  settings are ASCII-only and a budget below one reservation is refused (L7);
  due quotes are documented as presence-only (L1, accepted). The re-audit of
  `f62a81b` (904 tests, CI green) confirmed those and withheld sign-off on one
  medium finding: Unicode look-alikes, invisible characters, and other link
  and phone forms still slipped past grounding. Its fixes: title and text are
  compared in one canonical form (NFKC, IDNA dots, Cf removed, dashes unified,
  defanged separators restored) by one tokenizer that also covers punycode,
  `host:port`, IP addresses, and `local@domain` (F1); details match whole
  tokens, never substrings (F2); a test builds the real HTTP client and finds
  no proxy mounts (F3); the SDK retries at most once and the reservation
  covers both attempts (F4). The third audit (958 passed, CI green) found
  digit grounding cubic in the run count (about 3 s and 200 MB for 2,000
  single digits, inside the write transaction): it is now linear: a few
  milliseconds for digit-heavy text and under 50 ms in the worst case.
  A link written as an empty scheme (`evil.example://.`) is now dropped. The
  forms grounding still misses are listed in the 0068 Limitations. Pending:
  re-audit and CI on that commit, and an owner live check.

- FP-062 makes two catalog checks in `tests/test_login_transactions.py` look only at
  the test's own schema or blocker, so concurrent or interrupted runs no longer
  break the index migration test. FP-063 records the remaining shared
  advisory-lock gap for concurrent suites. Test-only; no product change.

- [0069](implementation/0069-request-body-limits.md) bounds every request body
  on the workspace API before it is read: 64 KiB for task and event writes,
  48 KiB for sources, 32 KiB for notes and feedback, and 16 KiB for everything
  else, each large enough for the route's longest valid body with every
  character JSON-escaped (decision 0034). Our own innermost ASGI middleware
  answers a declared `Content-Length` over the limit with 413 without reading
  the body or sending `100 Continue`, and cuts off chunked or understated
  bodies as they cross it. The 413 is `{"detail": "Request body is too
  large"}` with `Connection: close` and the security headers, never echoes
  input, and comes before authentication but after the ingress and host
  checks. No migration, dependency, setting, or Dockerfile change. This
  narrows FP-010; per-user write rate limits are the accepted gap FP-061
  (resolved later by [0077](implementation/0077-write-rate-limits.md)).
  Builder: `tests/test_request_limits.py` (56 passed, including real uvicorn
  h11 and httptools servers and PostgreSQL worst-case bodies), the login,
  hosted, feedback, notes, event, and task-detail suites, the sign-in Chromium
  suite, Ruff, Pyright, and `node --check` passed locally; no existing test
  changed. The independent audit of `e0165f4` signed off (724 passed, CI green,
  live h11/httptools probes clean); its lows (a lenient budget test and two doc
  details) are fixed. Known limits: the legacy loopback API is
  unchanged, header size and slow-body timeouts are left to uvicorn and
  Railway's edge, and sign-in completion above 16 KiB now gets the JSON 413
  instead of its 400 page. Live check on Railway (2026-12-01): a 70 KB POST
  with a declared `Content-Length` and a 70 KB chunked POST both returned 413,
  and a small POST returned 401 (no credentials). Railway's edge rewrites the
  client-facing `Connection` header to `keep-alive`, so clients do not see
  the app's `Connection: close` on the 413.

- [0067](implementation/0067-week-agenda.md) adds a week agenda to Schedule.
  **Show schedule as** offers **List** (the default, unchanged) and **Week**:
  seven local days from the language's first day of the week, each with its
  overlapping scheduled events (in the viewer's time zone, with "From …,
  continues", "Until …", or "All day (continues)") and its unfinished due
  tasks (Overdue, status, priority, repeat, and checklist cues). Titles open the
  item as **Saved task** or **Saved event**. The browser computes the week and
  sends the first local date plus the UTC instants of local midnight on day 1
  and day 8 to the new read-only `GET /work-week`; the server filters dates and
  a half-open instant window and never sees a time zone (decision 0033). No
  migration. Builder: the new API and Chromium suites, the affected existing
  PostgreSQL and Chromium suites (unedited), Ruff, Pyright, and `node --check`
  passed locally. The independent audit of `eaa6bc4` signed off (668 passed,
  CI green; API and date probes found no 500s). Its lows, accepted: a skipped
  calendar day (Apia 2011, Kiribati 1994) shows a duplicate day; pre-1900
  local-mean-time offsets over 15 h get 422; a midnight-to-midnight event
  shows times rather than an all-day label. Known limits: the first
  day follows the language tag, not the region; the view does not refresh by
  itself at midnight or on a zone change; rows are read-only; each list stops
  at 100 items (the page says which days may be incomplete); and tasks and
  events are read in separate snapshots.

- [0066](implementation/0066-reopen-finished-tasks.md) reopens finished tasks.
  A completed or canceled task moves back to open with **Reopen task**, and
  **Undo completion** reopens the task just completed, even after its row left
  Today, Due tasks, or a status filter. Reopening follows the status-change
  rule. Reopening a repeating task whose next occurrence exists clears its rule
  in the same version (`details_changed`), so the series stays on that
  occurrence and a second completion creates nothing; a new rule on such a task
  is 409. A new `UNFINISHED_TASK_STATUSES` keeps finished tasks out of Today,
  Due tasks, deadlines, and reminders, and keeps their checklists read-only.
  No migration, no export change. Builder: the affected PostgreSQL and Chromium
  suites, the new reopen suites, Ruff, Pyright, and `node --check` passed
  locally. The independent audit of `c96e574` signed off (655 passed, CI green,
  race probes clean). Its lows: stale 0064b note lines (fixed); Undo hidden
  after a failed list reload, so the user reopens from the Completed filter;
  browser tests do not cover Undo on sign-out or workspace switch (the code
  clears it there); a member's reopen can clear a creator's rule (documented
  in SECURITY). Known limits: completing still
  needs **Start task** first, and Undo covers only the latest completion on the
  page.

- [0065](implementation/0065-pilot-feedback.md) adds in-app pilot feedback. A
  **Feedback** button in the header (also on first run, with no workspace)
  opens a panel to send a bug, idea, or other message of up to 2,000
  characters, optionally with the current screen's name, and to list or delete
  your own messages. Feedback belongs to the account, not a workspace, and has
  no audit (decision 0031). Limits: 10 sends per rolling day (429 with
  `Retry-After`) and 50 stored (409), checked under a lock on the person's
  `users` row. The export carries your own feedback. The operator reads it with
  `python -m flowpilot_api.list_feedback` (ASCII JSON Lines) and removes an
  account's with `delete_feedback`; there is no operator web route and no
  alert. Migration `0019_pilot_feedback` refuses to downgrade while feedback
  exists. Builder: the affected PostgreSQL and Chromium suites, Ruff, Pyright,
  and `node --check` passed locally. The independent audit of `6bfab46` signed
  off (635 passed, CI green). Its lows: a stale list load could drop a just-sent
  or bring back a just-deleted message (fixed by reloading after each); the
  screen named in the checkbox is captured when the panel opens, so it can be
  out of date after switching view with the panel open; feedback is exported
  only through a workspace export; and `list_feedback` prints `No feedback.`
  when empty. Known limits: deleting and resending gets around the daily limit
  (churn only) and a draft is lost when the session ends. Request body size is
  now bounded by [0069](implementation/0069-request-body-limits.md).
- [0064b](implementation/0064b-recurring-tasks.md) adds recurring tasks: a task
  with a due date can repeat daily, weekly, or monthly (every 1–99). Completing
  it creates the next occurrence in the same transaction, with its checklist
  unchecked and the due date one step later (monthly keeps the anchor day).
  Canceling ends the series. The row lock, version check, and terminal status
  prevent duplicates; a partial unique index on the predecessor link is the
  database backstop, and its conflict rolls back the whole completion (409).
  Migration `0018_task_recurrence` refuses to downgrade while rules or links
  exist. Builder: the affected PostgreSQL and Chromium suites, Ruff, Pyright,
  and `node --check` passed locally. The independent audit of `368fb08` signed
  off (567 passed, CI green, race probes clean). Its low finding, a monthly
  anchor lost when only the interval changed, is fixed with a test. Known
  limits: a departed creator's shared series continues under them, and a
  finished task given a rule while its due date is cleared gets 422, not 409.
- [0064a](implementation/0064a-task-checklists.md) adds task checklists: up to
  50 ordered steps per task, with **Checklist done/total** progress in every
  task list. The creator adds, renames, and deletes steps; any owner or member
  who can see the task checks them. Each change bumps the task version and
  appends a metadata-only `checklist_changed` event. Migration
  `0017_task_checklists` adds the step table and counts; its downgrade is
  refused while steps or their history exist. Export includes steps, leave
  removes them from private tasks only, and workspace delete removes them all.
  Builder: the plan's affected PostgreSQL and Chromium suites passed, with
  Ruff, Pyright, and `node --check` clean. The first audit withheld sign-off:
  a checklist tick during a pending status change could lock the work list
  until reload (FP-060, medium), plus three lows (controls enabled while the editor or
  a status change was pending, the panel not refreshing the row's version, and
  a missing history-only downgrade test). All four are fixed with regression
  tests. A fresh re-audit of `35aefc2` signed off (515 passed locally, CI
  green). Of its two lows, an older panel load replacing a newer write's steps
  is fixed; a draft rename is still discarded if another step is ticked or the
  task status changes first.

- Launch operations, 2026-11-30 ([checklist](PILOT_CHECKLIST.md)):
  - `FLOWPILOT_SESSION_HOURS=12` is set and deployed. PostgreSQL is 13 or
    later, because migrations 0014–0016 applied.
  - There are no database backups. The privacy notice now says so.
  - App Sleeping is on. Three cold checks took 4.8–5.5 s, against 2.4–2.9 s
    warm (FP-044, partial).
  - The teardown rehearsal passed. Deleting an environment leaves an empty
    volume record, which must be deleted separately.
  - Auth0 brute-force protection and suspicious IP throttling are on.
    Sessions are 72 h idle and 168 h absolute. Password reset email works.
  - Remaining: signed-in latency, a week of usage, and inviting friends.

- [0063](implementation/0063-sign-in-retention.md) deletes sign-in records 7 days after expiry
  and sessions 30 days after they end, enforced by migration
  `0016_auth_retention`. Cleanup runs in 25-row batches during sign-in starts,
  and with `python -m flowpilot_api.purge_expired`. It also fixes the 0056 lows:
  `lock_timeout` and an accurate `Retry-After`. Builder: 88 retention, login,
  and transaction tests plus the busy-page Chromium test passed, with Ruff
  clean. The first audit found the unavailable page missing on a lock
  timeout, and a flaky CI test (FP-059); both were fixed. Re-audit of `54c6c44`:
  483 passed, zero skips, all 7 CI jobs green, the flaky test green in 15 of 15
  repeats, and no medium or high findings. Its lows were fixed or documented.

- [0062b](implementation/0062b-delete-workspace.md) lets the only active owner delete a workspace
  after typing its name. Migration `0015_workspace_erasure` adds the workspace
  grant scope and the erasure record. Builder: 16 PostgreSQL and 5 Chromium
  tests in the Your data suites passed, with Ruff clean. Independent audit of
  `75f0266`: 464 passed, zero skips, with every check clean, CI and the hosted
  migration rehearsal green, and no medium or high findings. Low documentation,
  message, and test-gap findings were fixed.

- [0062a](implementation/0062a-export-and-leave.md) adds **Your data**: a per-workspace JSON
  export and a permanent leave that erases private notes, items, and sources
  while shared work stays. Migration `0014_member_erasure` adds the guarded
  erasure grant; apply it with `alembic upgrade head` (the Railway pre-deploy
  step does this). Needs PostgreSQL 13 or later. Builder: 12 PostgreSQL and
  3 Chromium tests passed, with Ruff and Pyright clean. Independent audit of
  `6223ea9`: 458 passed, zero skips, CI green, with no medium or high findings
  plus 10 extra adversarial tests. Its lows were fixed: kept sources now get a
  random label and lose unshared excerpts, a clear message when reactivating
  someone who left, ISO timestamps, a later blob revoke, and narrower SECURITY
  wording. Planned gaps:
  rejoining after leaving, purging removed members' private data, account
  deletion, and a fresh sign-in before destructive actions.

- [0061](implementation/0061-mobile-layout-and-accessibility-baseline.md) fits the workspace to 360–414 px phones,
  sizes tap targets to 44 px, makes the header focus outline visible, adds the
  viewport meta to sign-in pages, and adds a test-only axe-core scan. No server
  or data change. Re-audit of `62ce255`: 443 passed, zero skips, CI green. Builder: the new tests and all browser tests passed, with
  Ruff clean. The first independent audit of `ad50174` found one blocking
  issue: a viewport test matched `login.py` source text, which formatting
  changed. It now checks the rendered sign-in and signed-out pages and their
  exact CSP. The phone-width input stretch is also limited to narrow screens.

- [0060](implementation/0060-first-run-onboarding-and-joining.md) sends sign-in straight to the workspace,
  guides first run with a one-click private workspace, adds **Copy user ID**,
  and adds the [pilot guide](PILOT_GUIDE.md). No migration. Builder: affected
  login, hosted, session, and Chromium suites passed (138), with Ruff
  clean. Independent audit of `04139d5`: 438 passed, zero skips, with every
  check clean and no medium or high findings. Two lows were fixed: a contract
  citation and a bounded test wait. A third, the leftover prefill, is already
  cleared by `form.reset()` on sign-out.

- [0059](implementation/0059-all-day-sign-in.md) lets one sign-in last `FLOWPILOT_SESSION_HOURS`
  (pilot: 12) instead of the 15-minute token (FP-058). It adds
  `python -m flowpilot_api.revoke_sessions` to end one person's sessions. No
  migration. Builder: affected suites passed (session, login, and Chromium
  session tests), with Ruff, formatting, and Pyright clean. Independent audit
  of `c9eba27`: 429 passed, zero skips, with every check clean and no medium or
  high findings. Its four low findings were fixed: a login-completion lifetime
  test, revoking only unexpired sessions, exact `Max-Age` and write
  assertions, and documented one-second cookie rounding.

- [0058](implementation/0058-provider-sign-out-and-account.md) makes **Sign out** also end the identity
  provider session when `FLOWPILOT_LOGIN_END_SESSION_URL` is set, and shows
  the verified subject in the workspace header (FP-056, FP-057). No
  migration. Builder: 401 passed after removing schemas left by an
  interrupted local run. Independent audit of `4ec174d`: 401 passed, zero
  skips, plus Ruff, formatting, Pyright, build, JavaScript, and Worker
  checks. Its two low findings were fixed: the account label test now
  sends a real U+202E override and checks the `bdi` element, and a
  SECURITY sentence was repaired. CI passed on `62e4285` before merge.
  Live on Railway (2026-11-30): Auth0 `/oidc/logout` accepted the fixed
  return address. The owner confirmed that the header showed each test
  user's ID, that **Sign out** reached the signed-out page, and that the
  next **Sign in** asked for a password.

- [0057](implementation/0057-auth0-pilot-identity.md) configures Auth0 as the
  pilot identity provider (decision 0021). There are no code changes. On
  2026-11-29, with Railway serving `main` at `ff87550`, two synthetic Auth0
  users signed in, one in a private window. Each created a uniquely titled
  task, and neither could see the other's task. Railway application and HTTP
  logs were searched for `code=`, `state=`, `eyJ`, `access_token`, and
  `code_verifier`, with no match. HTTP logs record only method, path, status,
  and duration. The smoke check passed all 5 public HTTPS checks. The first
  attempt returned `invalid_request` ("client not authorized to access resource
  server") and showed **Sign-in cancelled** without a session. Authorizing the
  app for user access on the Auth0 API fixed it. The owner performed the
  sign-in and isolation checks; the builder ran the log search and smoke check.
  Independent audits of this docs change passed Ruff, formatting, Pyright,
  build, JavaScript, and Worker checks, and CI passed on `f1c0179` and `bcaef2d`. FP-056 and FP-057 were later fixed in 0058.

- [0056](implementation/0056-bounded-sign-in-starts.md) caps anonymous
  sign-in starts at 60 per hour per deployment (FP-055). Apply migration
  `0013_login_start_index`; the Railway pre-deploy step does this.
  Builder run on the working tree based on `9b63672`: 392 tests passed with
  zero failures or skips (PostgreSQL and Chromium), plus Ruff, formatting,
  Pyright, package build, JavaScript, and Worker checks. The independent audit
  of `00466d1` repeated every check (392 passed, zero skips) and the Linux image
  rehearsal through `0013_login_start_index`, with no blocking findings. Low:
  `Retry-After: 300` can understate a full-hour lockout, and the start lock
  wait has no `lock_timeout`.
- Railway synthetic staging is deployed in a dedicated FlowPilot project
  (one web service and private PostgreSQL, no public TCP proxy) from `main`
  at `2384ada`. On 2026-11-29 the deployment passed its `/readyz` health check
  after the `alembic upgrade head` pre-deploy step, and
  `python -m flowpilot_api.check_railway` passed all 5 public HTTPS checks.
  `/readyz`, `/livez`, and `/healthz` return 404 publicly, and HTTP redirects
  to HTTPS. Sleep, cold-start, and usage remain open (FP-044). Live sign-in,
  callback log privacy, and two-account isolation passed later in 0057.
- [0055](implementation/0055-review-private-note-as-task.md) lets an author
  review an active private note version as a task suggestion in Private inbox.
  Apply migration `0012_note_task_proposals` before starting the workspace.
  Builder run on the working tree based on `be7c6ac`: 387 tests passed with
  zero failures, errors, or skips (PostgreSQL and Chromium enabled). Ruff,
  formatting, Pyright, package build, JavaScript checks, and Worker tests
  passed. During building, one new Chromium assertion matched both the
  evidence summary and excerpt of a short note; it now checks each field and
  the exact evidence response. The independent audit of `f4db338` repeated
  every check (387 passed, zero skips) and the Linux image rehearsal before
  and after migration, with no blocking findings. Low-severity notes: a
  concurrent note edit during a suggestion relies on the shared row lock
  without its own test, and a manual source may reuse a `note:` reference
  label privately. Exact-revision CI is recorded in the PR.
- [0054](implementation/0054-open-saved-task.md) connects an accepted inbox
  suggestion to its current task by ID. The workspace preview follows this
  shortcut from acceptance through reading the task's source evidence. Five
  focused Chromium cases passed with PostgreSQL, including the existing
  work-list shortcut, duplicate titles, retry, and delayed workspace reads.
- Increment 0053 merged in [PR #48](https://github.com/marcusdeo68/FlowPilot/pull/48).
  All seven [main checks](https://github.com/marcusdeo68/FlowPilot/actions/runs/46222681144)
  passed on `9e60ef4`.

- [0053](implementation/0053-task-source-evidence.md) lets users open
  authorized source evidence from a task and extends the synthetic preview
  from inbox acceptance through inspection of the saved task's evidence.

- [0052](implementation/0052-priority-reminders.md) connects task priorities
  to reminder settings. The open-tab popup can show only High due tasks while
  continuing to surface upcoming events.

- [0051](implementation/0051-individual-reminders.md) combines individual
  reminder actions, the configured snooze duration, group controls for the
  remaining items, and keyboard focus recovery within the open workspace.

- [0050](implementation/0050-today-blocked-tasks.md) adds a Today shortcut
  to blocked tasks across accessible projects and due dates. Chromium
  covers clearing stale filters, keyboard navigation, and the empty list.

- [0049](implementation/0049-workspace-demo.md) adds a pending suggestion to
  the interactive preview and publishes a three-screen portfolio walkthrough.
  Headless Chromium exercised Today, evidence review, acceptance, and the
  saved private task against the disposable PostgreSQL schema.

- [0048](implementation/0048-open-review-from-today.md) opens a selected
  pending review from Today in the private inbox, including sources outside
  its first page. The general inbox shortcut remains available. Independent
  local verification recorded 371 passing tests with zero failures, errors,
  or skips. See [PR #43](https://github.com/marcusdeo68/FlowPilot/pull/43).
- Increments 0031–0047 merged in [PR #42](https://github.com/marcusdeo68/FlowPilot/pull/42)
  after all seven PR checks passed. The squash commit is `feedb07`.

- The [outsider audit](implementation/0047-schedule-page-consistency.md)
  reproduced duplicate Schedule rows when an already displayed event or
  deadline moved to a later page. The local synthetic preview also ran
  headlessly and displayed the seeded task and event. Final local verification
  of FP-052 through FP-054 on the working tree based on `2db7e43` passed
  368 tests with zero failures, errors, or skips, including 124 PostgreSQL-only
  and 60 Chromium cases. Lint, formatting, types, JavaScript checks, package
  builds, documentation links, and both Linux container rehearsal phases
  passed. The candidate awaits exact-revision GitHub CI and live pilot checks.

- Increment 0046 adds a [hosted image rehearsal](implementation/0046-hosted-image-rehearsal.md)
  to the workspace image job with disposable PostgreSQL. On the working tree
  based on `2db7e43`, the independent local regression report recorded 363 tests,
  zero failures, zero errors, and zero skips. The Linux container rehearsal
  passed before and after migration. Exact-revision CI and live Railway
  verification remain pending.
- Increment 0045 adds [pagination in Due tasks](implementation/0045-due-task-pagination.md)
  with or without a date filter. Independent verification passed all 363 tests
  with zero skips, including 124 PostgreSQL-only and 55 Chromium tests.
  Lint, type checks, package and Linux image builds, JavaScript checks, and
  documentation links passed. GitHub CI for this revision is pending.
- Increment 0044 adds [date filtering in Due tasks](implementation/0044-due-task-date-filter.md)
  and carries the applied date over from Schedule. Independent PostgreSQL and
  Chromium verification passed all 363 tests with zero skips, including 124
  PostgreSQL-only and 55 Chromium tests. Lint, type checks, documentation,
  package and Linux image builds, and the container migration check passed.
  GitHub CI for this revision is pending.
- Increment 0043 adds [date selection and deadline paging](implementation/0043-schedule-deadline-browsing.md)
  in Schedule. The independent run passed all 362 tests with zero skips,
  including 124 PostgreSQL-only and 54 Chromium tests. A separate browser
  check verified recovery after the cursor task was canceled. Lint, type
  checks, package and Linux image builds, JavaScript checks, and documentation
  links passed. GitHub CI for this revision is pending.
- Increment 0042 adds [upcoming task deadlines](implementation/0042-schedule-deadlines.md)
  to Schedule. The preview uses the viewer's local calendar date and the
  existing workspace read permissions. Independent verification passed all 362
  tests with zero skips, including 124 PostgreSQL-only and 54 Chromium tests.
  The preview smoke test, lint, type checks, package and Linux image builds,
  JavaScript checks, and documentation links passed. GitHub CI for this revision
  is pending.
- Increment 0041 adds [workspace Schedule](implementation/0041-workspace-schedule.md)
  for ongoing and upcoming events, sorted by start time. Independent verification
  passed all 361 tests with zero skips, including 124 PostgreSQL-only and 53
  Chromium tests. Lint, type checks, package and Linux image builds, JavaScript
  checks, and documentation links passed. GitHub CI for this revision is pending.
- Increment 0040 adds a [local workspace preview](implementation/0040-local-workspace-preview.md)
  with synthetic sign-in, a sample project, a high-priority task, a private
  note, and an upcoming event. The preview passed in headless and desktop
  Chromium with PostgreSQL. The Docker Compose test database reached healthy
  status with the documented startup command. After a Compose container
  restart interrupted the first full run, the independent rerun passed all
  359 tests with zero skips. Ruff, Pyright, package builds, JavaScript checks,
  Worker tests, and documentation links passed. Exact-revision CI is pending.

- Increment 0039 adds [manual task priorities](implementation/0039-task-priority.md).
  Apply Alembic migration `0011_task_priorities` before starting the updated
  workspace. Independent verification passed 359 tests with zero skips,
  including 123 PostgreSQL-only and 52 Chromium tests. Lint, type checks,
  Python package and Linux image builds, and documentation checks passed.
  Container runtime verification and exact-revision GitHub CI remain pending.
- Increment 0038 adds [workspace project grouping](implementation/0038-workspace-projects.md).
  Apply Alembic migration `0010_workspace_projects` before running the updated
  workspace. Independent verification passed 356 tests with zero skips,
  including 121 PostgreSQL-only and 51 Chromium tests. Lint, type checks,
  Python package and Linux image builds, and documentation checks passed.
  The image's runtime migration check and exact-revision GitHub CI remain pending.
- Increment 0037 adds [task status filtering](implementation/0037-task-status-filter.md)
  in the paginated Work views. The filter works with title search and uses the
  existing task lifecycle and visibility rules. Independent verification passed
  353 tests with zero skips, including 119 PostgreSQL-only and 50 Chromium tests.
  Lint, type checks, package builds, and documentation checks passed. The
  container image check and GitHub CI remain pending.
- Increment 0036 adds [work title search](implementation/0036-work-title-search.md).
  The workspace searches authorized titles before pagination, with the term
  in the request body. No schema migration is needed. Independent verification
  passed all 351 tests, including 118 PostgreSQL-only and 49 Chromium tests,
  with zero skips. An earlier Chromium startup timeout passed on retry and in
  the clean full run. Lint, type checks, package builds, and docs checks passed.
- Increment 0035 adds [Railway-only pilot ingress and public verification](implementation/0035-railway-direct-pilot.md).
  Independent verification passed 349 Python tests with zero skips, including
  117 PostgreSQL-only tests and 48 Chromium tests, plus two Node Worker tests.
  Lint, type checks, package builds, and documentation links passed. The
  reviewer also booted the app with the documented anonymous staging settings
  and confirmed all five expected responses locally.
  Real topology, HTTPS, callback log privacy, and identity remain unverified.
- Increment 0034 adds [authenticated pilot ingress](implementation/0034-authenticated-pilot-ingress.md).
  Independent verification passed 338 Python tests with no skips, two Worker
  tests, lint, formatting, type checks, and the package build. Live provider
  traffic, callback log privacy, and sign-in verification remain pending.
- Increment 0033 adds [idle database connection cleanup](implementation/0033-idle-database-connections.md).
  The optional `FLOWPILOT_DATABASE_POOL=disabled` setting closes PostgreSQL
  connections after each use. Independent verification passed 331 tests with
  zero skips, including 113 PostgreSQL-only and 48 Chromium tests. Lint,
  formatting, typecheck, package build, JavaScript syntax, and documentation
  checks passed. The rebuilt container migrated a disposable schema and left
  zero PostgreSQL sessions open after repeated readiness checks. Live Railway
  sleep and usage measurements are pending.
- Increment 0032 adds [Railway deployment preparation](implementation/0032-railway-pilot.md),
  including a scoped readiness probe and support for Railway's PostgreSQL URL.
  The local container reported readiness after migrating a disposable schema.
  Independent local verification passed 325 tests with zero skips, including
  112 PostgreSQL-only and 48 Chromium tests. Lint, formatting, typecheck,
  package build, JavaScript syntax, and documentation links passed.
  GitHub CI for this working tree, staging, and sign-in verification are pending.
  [Portfolio evidence](PORTFOLIO.md) records implemented skills and unused services.
- Increment 0031 adds [hosted workspace configuration and packaging](implementation/0031-hosted-workspace.md).
  Hosted requests require the configured HTTPS host, and the container includes
  migrations. The image smoke check verified the non-root runtime, timezone
  data, health and readiness behavior, proxy trust defaults, and Alembic head
  `0009_workspace_invitations`. Independent local verification passed all 319
  tests with no skips, including 111 PostgreSQL-only and 48 Chromium tests.
  Live sign-in and deployment infrastructure are pending.
- Increment 0030 adds [workspace sharing](implementation/0030-workspace-sharing.md).
  Authors can review and share tasks and events, and work now supports visibility filters.
- Increment 0029 adds [recipient-consented invitations](implementation/0029-workspace-invitations.md).
  Upgrade the workspace database to `0009_workspace_invitations` before use.
  Merged as `abb2f3f` in [PR #36](https://github.com/marcusdeo68/FlowPilot/pull/36).
  Independent verification passed 303 tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44890351123) passed.
- Increment 0028 adds the signed-in [workspace access view](implementation/0028-workspace-access.md).
  Merged as `48e0d31` in [PR #35](https://github.com/marcusdeo68/FlowPilot/pull/35).
  Independent verification passed 298 tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44888015611) passed.
- Increment 0027 adds [reminder settings](implementation/0027-reminder-settings.md)
  for category, event lead time and future snooze duration in the signed-in tab.
  Independent verification passed 294 tests with no skips, including 103
  PostgreSQL-only and 43 Chromium tests. All local quality checks passed.
  Merged as `7191f6b` in [PR #34](https://github.com/marcusdeo68/FlowPilot/pull/34).
  All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44788723027) passed.
- Increment 0026 adds [opt-in in-app reminders](implementation/0026-in-app-reminders.md)
  for due-today tasks and imminent events. It merged in [PR #33](https://github.com/marcusdeo68/FlowPilot/pull/33)
  as `65526b4` after all six [candidate checks](https://github.com/marcusdeo68/FlowPilot/actions/runs/44786936394) passed.
  All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44787343118) passed.
  Preferences, snooze and dismissals
  are scoped to the workspace and signed-in tab. Independent verification passed
  292 tests with no skips, including 103 PostgreSQL-only and 41 Chromium tests.
  Lint, formatting, build, pinned Pyright, JavaScript syntax and documentation links passed.
- Increment 0025 adds [manual workspace events](implementation/0025-manual-workspace-events.md).
  It merged in [PR #32](https://github.com/marcusdeo68/FlowPilot/pull/32) as `c7c0dcc`.
  Independent verification passed 287 tests, including 101 PostgreSQL-only and
  38 Chromium tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44725777822) passed.
- Increment 0024 adds [private sticky notes](implementation/0024-private-sticky-notes.md).
  Apply migration `0008_private_notes` before using the updated workspace API.
  Merged in [PR #31](https://github.com/marcusdeo68/FlowPilot/pull/31) as `f37cc67`.
  Independent verification passed 281 tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44703461529) passed.
- Increment 0023 adds [upcoming events in Today](implementation/0023-today-upcoming-events.md)
  and merged in [PR #30](https://github.com/marcusdeo68/FlowPilot/pull/30) as `ede9df1`.
  Independent verification passed 275 tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44696407800) passed.
- Increment 0022 adds [recent pending reviews in Today](implementation/0022-today-pending-reviews.md)
  and merged in [PR #29](https://github.com/marcusdeo68/FlowPilot/pull/29) as `1a8f5f5`.
  Independent verification passed 273 tests. All six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44687589352) passed.
- Increment 0021 adds [due work in Today](implementation/0021-today-due-work.md) and
  merged as `8926287` in [PR #28](https://github.com/marcusdeo68/FlowPilot/pull/28).
  All 271 local tests and all six [post-merge jobs](https://github.com/marcusdeo68/FlowPilot/actions/runs/44665476923) passed.
- Increment 0020 merged as `14c3826` in [PR #27](https://github.com/marcusdeo68/FlowPilot/pull/27).
  Both local runs passed 270 tests. All six post-merge checks passed in
  [run 44662271014](https://github.com/marcusdeo68/FlowPilot/actions/runs/44662271014).

- Increment 0020 adds the [signed-in private inbox](implementation/0020-signed-in-private-inbox.md).
  It connects manual source intake, paginated browsing, evidence display, and
  versioned suggestion review to the existing workspace API.
- Increment 0019 merged as `a0900bf` in [PR #26](https://github.com/marcusdeo68/FlowPilot/pull/26).
  All six post-merge checks passed in [run 44658310282](https://github.com/marcusdeo68/FlowPilot/actions/runs/44658310282).

- Increment 0019 adds the [task lifecycle and due view](implementation/0019-task-lifecycle-and-due-view.md)
  in the signed-in workspace, using the existing audit and authorization rules.
  The builder and independent runs passed 265 tests without skips. The pull
  request records the separate recheck of the refresh-feedback fix and CI.

- Increment 0018 merged as `513b438` in [PR #25](https://github.com/marcusdeo68/FlowPilot/pull/25).
  All six post-merge checks passed in [run 44652349255](https://github.com/marcusdeo68/FlowPilot/actions/runs/44652349255).

- Increment 0018 adds [manual task creation and editing](implementation/0018-manual-task-editing.md)
  in the signed-in workspace. Apply audit migration `0007_task_details_audit`
  before starting the updated verified API. Independent local verification on
  the task editor changes based on `02d1c1a` passed 261 tests with zero skips
  (148 ordinary, 91 PostgreSQL, 22 Chromium). Lint, format, typecheck, package
  builds, JavaScript syntax, migration revision and documentation links passed.

- Increment 0017 adds the [signed-in workspace screen](implementation/0017-workspace-screen.md)
  to the verified browser app. It supports selection, creation, paginated work,
  and sign-out with the existing session.

- Increment 0016: [browser login adapter](implementation/0016-browser-login.md)
  adds opt-in provider-neutral redirects, same-origin completion, bounded code
  exchange and strict token/client verification before session issuance. Builder
  and independent full runs passed 251 tests without skips (147 ordinary, 87
  PostgreSQL, 17 Chromium). Ruff, Pyright, package builds, JavaScript syntax and
  documentation link checks passed. Live identity provider setup remains open.
- Increment 0015 merged in PR #17 as `a7dc846`; all six post-merge jobs passed in
  [run 44026104641](https://github.com/marcusdeo68/FlowPilot/actions/runs/44026104641).

- Increment 0015: [login transactions](implementation/0015-login-transactions.md)
  is implemented internally; eight targeted tests passed. Builder and independent
  full suites passed 189 tests with no skips (113 ordinary, 61 PostgreSQL,
  15 Chromium). Independent lint, format, pinned Pyright, sdist/wheel build,
  JavaScript syntax and doc links passed. Exact-candidate CI remains required before merge. No login routes, provider, or new authenticated UI exists.
- Increment 0014 merged in PR #16 as `46cb903`; all six post-merge checks passed
  in [run 44016668450](https://github.com/marcusdeo68/FlowPilot/actions/runs/44016668450).

- Increment 0014: [authorized work pagination](implementation/0014-work-pagination.md)
  is implemented. Additive `work-page` browsing preserves private visibility and
  the existing list contract. Builder and independent full suites passed 181 tests
  with zero skips: 111 ordinary, 55 PostgreSQL, 15 Chromium. Independent lint,
  format, pinned Pyright, sdist/wheel build, JavaScript syntax and doc links passed.
  Exact-candidate CI is required before merge.
- Increment 0013 merged in PR #15 as `6209526`; all six post-merge jobs passed in
  [run 43975170827](https://github.com/marcusdeo68/FlowPilot/actions/runs/43975170827).

- Increment 0013: [local PostgreSQL verification](implementation/0013-local-postgres-tests.md)
  adds a separate synthetic test Compose project on loopback port 5433. Docker
  reports PostgreSQL 17.12 and database `flowpilot_test`. First local full run:
  177 passed, one browser teardown error (FP-013). After the diagnosed fixture fix,
  builder and independent full suites passed all 177 tests without skips. Independent
  lint, format, typecheck, package build and JavaScript syntax passed; dedicated
  PostgreSQL suite passed 51 tests. See the implementation note for commands.

- Development resource recommendations and compact agent handoffs are saved in
  [DEVELOPMENT_RESOURCES.md](DEVELOPMENT_RESOURCES.md), recorded 2026-11-15.
  Docker installation and isolated test database startup are now verified;
  local full-suite verification passed; remaining workflow improvements are planned.

- Increment 0012: [bounded browser sessions](implementation/0012-browser-sessions.md)
  merged as `7ac632b` in [PR #14](https://github.com/marcusdeo68/FlowPilot/pull/14).
  Optional exact loopback origin, opaque hashed
  credentials, token-bounded expiry, CSRF, atomic logout and lifecycle audit are
  implemented. Independent audit signed off source `2e31179` after fixing FP-012.
  Local checks: 124 passed (13 Chromium), 53 real-database checks skipped locally;
  lint, format, build and typecheck passed. All six jobs in
  [run 43495939794](https://github.com/marcusdeo68/FlowPilot/actions/runs/43495939794)
  passed: 111 ordinary tests per platform/Python combination, 51 PostgreSQL checks
  and 15 Chromium workflows. Final candidate `05ee451` passed all six jobs in
  [run 43500166899](https://github.com/marcusdeo68/FlowPilot/actions/runs/43500166899)
  before merge. No sign-in UI, real provider or live account is connected.

- Earlier product planning named Gmail, Google Calendar, Slack, and Google Keep.
  Increment 0024 established native Notes. Configurable popup reminders, task
  organization, and approved email and Slack composition remain product goals.
  [Product intent](PRODUCT.md#intended-integrations-and-capabilities),
  [roadmap](ROADMAP.md) and [security boundaries](SECURITY.md) capture the scope;
  notification delivery remains open.

- Engineering workflow: [PR #11](https://github.com/marcusdeo68/FlowPilot/pull/11)
  makes `AGENTS.md` load the [engineering guardrails](ENGINEERING_GUARDRAILS.md)
  at startup. Each deliverable requires a read-only planner, independent audit
  and live verification; a debugger investigates repeated unexplained failures.
  Merged as `8ca01e7` after independent review.
  [Run 43378096613](https://github.com/marcusdeo68/FlowPilot/actions/runs/43378096613)
  verified final candidate `2cd4d56`: all six jobs passed, including 88 ordinary tests,
  43 PostgreSQL checks, six Chromium workflows, and zero Pyright diagnostics.
  Local lint, formatting, typecheck, build and six Chromium workflows also passed.
  [Post-merge run 43378664219](https://github.com/marcusdeo68/FlowPilot/actions/runs/43378664219)
  passed all six jobs for merged `8ca01e7`.

- The [application typecheck](implementation/application-typecheck.md) runs the
  pinned Pyright command alongside lint and tests. The initial audit found nine
  diagnostics in identity configuration, route annotations and stored work parsing.

- Increment 0010: [manual-source inbox](implementation/0010-private-source-inbox.md)
  merged in [PR #9](https://github.com/marcusdeo68/FlowPilot/pull/9).
  [All six jobs passed](https://github.com/marcusdeo68/FlowPilot/actions/runs/43308565337),
  including the PostgreSQL source privacy, pagination and signed HTTP tests.
- Increment 0011: [dashboard focus](implementation/0011-dashboard-focus.md)
  fixes FP-011 in [PR #10](https://github.com/marcusdeo68/FlowPilot/pull/10).
  Reconciled with current main; loading, retry, overlapping responses and browser
  calendar dates have focused Chromium regressions (13 Chromium workflows passed
  locally). The PR records independent verification, exact-candidate CI and merge
  history; those checks are required before sign-off.
- Increment 0009: [private task review](implementation/0009-private-task-review.md)
  merged in [PR #8](https://github.com/marcusdeo68/FlowPilot/pull/8).
  [Run 43307757893](https://github.com/marcusdeo68/FlowPilot/actions/runs/43307757893)
  passed all six jobs for fedca96, including the real PostgreSQL review tests.
  Local suite: 91 passed, 40 PostgreSQL checks skipped locally.

- Foundation and verification increment merged in [PR #1](https://github.com/marcusdeo68/FlowPilot/pull/1).
- 38 tests passed locally and in the Windows/Linux Python 3.11/3.12 CI matrix for
  the PR revision. Lint, formatting, package builds, and JavaScript syntax passed.
- SQLite dashboard is local-only with synthetic/manual data. Its HTTP endpoints
  are not yet wired to verified identity or the separate PostgreSQL service.
- PostgreSQL migration and internal authorized work/source services merged in
  [PR #4](https://github.com/marcusdeo68/FlowPilot/pull/4): 16 real PostgreSQL
  integration checks and 39 ordinary tests passed. The legacy HTTP API is separate.
- Browser maintenance increment merged in
  [PR #5](https://github.com/marcusdeo68/FlowPilot/pull/5). All six CI jobs passed:
  four platform/Python combinations, PostgreSQL, and Chromium. Local verification
  passed 45 tests including six browser workflows; PostgreSQL's 16 tests passed in CI.
- Increment 0007's separately configured bearer-verified workspace API merged in
  [PR #6](https://github.com/marcusdeo68/FlowPilot/pull/6). Run 43227745975 passed
  76 ordinary/backend/token tests, 20 PostgreSQL/API tests, and six Chromium tests,
  plus lint, formatting, package builds, and JavaScript syntax. Local full suite
  passed 82 tests; 20 real-database checks ran in CI. The demo remains separate.
- Run and verification commands: [README](../README.md). Design:
  [implementation 0004](implementation/0004-verification-and-access-policies.md).
- Increment 0008's verified-user workspace onboarding and versioned owner-only
  membership administration merged in [PR #7](https://github.com/marcusdeo68/FlowPilot/pull/7).
  Run 43285798866 passed all six jobs: 81 backend/contract tests, 35 real
  PostgreSQL/service/API tests, and six Chromium workflows, plus lint, formatting,
  package builds, and JavaScript syntax. Local full suite: 87 passed, 35 real-database
  checks explicitly skipped. Updated Python 3.12.16 environment verified unchanged.

## Open issues and verification gaps

| ID | Type / status | Evidence and impact | Next action / closure evidence |
| --- | --- | --- | --- |
| FP-067 | Browser CI setup timeout / mitigation in verification | In run `47167205128` Playwright setup took 9m26s. The 10-minute job canceled the browser suite and skipped the preview. It passed on retry. Run `47245090143` canceled during Chromium installation. Run `47252978691` canceled during Firefox and WebKit installation. Setup can consume the budget before pytest runs, delaying sign-off. | [0082](implementation/0082-browser-ci-time-budget.md) raises both browser job budgets to 20 minutes. Require green candidate CI for all browser tests and record the next run that completes after slow setup. If a job times out again, capture step timings and the setup output. On 2026-12-22 the browser job for 8d78f75 was canceled at 20 minutes for a different reason: setup took 38 s, and 19 min 35 s of tests reached about 60%. [0131](implementation/0131-split-browser-ci.md) splits the suite into three jobs. |
| FP-009 | Coverage expansion / partial | Chromium covers the workflows. [0061](implementation/0061-mobile-layout-and-accessibility-baseline.md) adds 360 px and 414 px mobile emulation (no overflow, 44 px tap targets), axe-core 4.14.1 with zero serious or critical violations per view, and a keyboard-only core path. [0075](implementation/0075-browser-engine-smoke.md) adds Firefox and WebKit smoke coverage for sign-in, task persistence, and dark mode. [0081](implementation/0081-mobile-sign-in-targets.md) checks the 44 px targets on FlowPilot's sign-in forms. Open areas include broader alternate-engine coverage, iOS Safari, real devices, visual comparison, manual screen-reader review, and moderate and minor axe items. | Expand browser coverage based on pilot issues and do a manual screen-reader check. |
| FP-010 | Deployment readiness / planned | The signed-in workspace has hosted transport and container coverage with synthetic identity, and the Railway pilot signs in through Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)). Sign-in starts are capped (0056), and request bodies are bounded per route before they are read ([0069](implementation/0069-request-body-limits.md): `tests/test_request_limits.py`, including real-server and hosted image checks). Invitation delivery and production database roles and operations remain incomplete. | Follow the [pilot guide](PILOT_GUIDE.md) and the remaining pilot increments before inviting friends. Keep provider data synthetic. |
| FP-043 | Railway staging verification gap / partial | Railway does not publish a stable edge peer range and private service requests bypass the HTTP edge. [0035](implementation/0035-railway-direct-pilot.md) limits the pilot to a trusted, dedicated environment. Public ingress passed the smoke check. Callback log privacy and two-account isolation passed in [0057](implementation/0057-auth0-pilot-identity.md). On 2026-11-30 the Railway CLI showed that the app's database URL uses `postgres.railway.internal` and that the Postgres service has no public TCP proxy. | Recheck after networking changes. Rehearse teardown per the [launch checklist](PILOT_CHECKLIST.md). |
| FP-063 | Concurrent runs sharing one test database / documented limitation | The sign-in timeout test holds `_START_LOCK` for about 5 s. A concurrent retention test can fail when it tries to acquire the same lock in another schema, and another suite's sign-in start can raise `LoginStorageUnavailable` if it exceeds the 5 s lock timeout. The AI reservation lock test also holds the database-wide `_RESERVE_LOCK`, which can cause a concurrent AI request in another schema to return 503. | Run one suite at a time per database. For parallel verification, follow the [separate database setup](implementation/0013-local-postgres-tests.md#run-tests-in-parallel). Test-only lock keys scoped to each schema are a possible future approach. |

Do not put secrets, message bodies, or private customer data in reproductions.
New confirmed defects get a stable FP identifier, reproduction steps or a failing
test, impact, next action, and a linked fix with passing regression evidence.
Keep resolved entries so the reason for a fix remains discoverable.

## Resolved setup and behavior issues

| ID | Resolution | Evidence |
| --- | --- | --- |
| FP-101 | On a phone or with the sidebar collapsed, "You left the workspace…", "The workspace was deleted." and "You no longer have access to that workspace." were written beside the hidden chooser, so nothing visible said what had happened. Found while building 0147; older than it. [0151](implementation/0151-visible-outcomes.md) shows them once at the top of the page until the person moves on. | `tests/test_visible_outcomes_browser.py`, at 390, 768 (collapsed) and 1440 px. The delete, leave and lost-access cases fail without the change. |
| FP-095 | After an accepted invitation, an empty workspace list and a failed read of the joined workspace showed "Create your first workspace to get started." beside "Invitation accepted." [0151](implementation/0151-visible-outcomes.md) says that the joined workspace could not be opened and to refresh. | `tests/test_visible_outcomes_browser.py::test_an_accepted_workspace_that_cannot_be_opened_is_not_a_first_run` (both cases) fails without the change. |
| FP-094 | When **Delete workspace** or **Leave** failed or was not confirmed, keyboard focus fell to the page body, because the pressed button is disabled while it waits. Recorded as a limitation of 0141. After a 403 on a phone or with the sidebar collapsed, it was sent to the hidden chooser and was lost too. [0147](implementation/0147-removal-focus.md) moves it to **Refresh workspaces**, the **Your data** heading (409) or the chooser (403), or to the button that opens them, and leaves focus the person has moved. | `tests/test_my_data_browser.py::test_unconfirmed_removal_keeps_keyboard_focus` and four more tests in that file: 17 cases, of which 11 fail without the fix. |
| FP-100 | `tests/test_daily_home_browser.py::test_sign_out_forgets_the_place_and_another_tab_stops_saving` failed once in CI (run 51487877770 attempt 1, 51c6666). Its second tab was still loading when the first signed out; a 401 then hid the workspace, which is correct, and the test's click timed out. [0148](implementation/0148-browser-test-races.md) holds that tab's answers until the choice is made, then checks the 401 too. Test defect; no product fault. | Holding the list answer until after the sign-out gave the CI symptom with the old steps. The new test fails if the other tab ignores the sign-out, and if sign-out does not clear the stored places. |
| FP-097 | A test's new Playwright route could miss the next request, so the real server answered it. `test_workspace_browser_preserves_an_event_draft_after_stale_save` failed once this way in CI (a559404). Interception starts with the first installed route, and a page with a backlog can send a request a few milliseconds after `page.route()` returns. [0148](implementation/0148-browser-test-races.md) keeps interception on from before the page opens. Test defect; no product fault. | FlowPilot page with the CPU slowed 6 times, Playwright 1.66.0: 5 of 41 requests missed before, 0 of 39 after. `tests/test_login_browser.py::test_a_new_route_catches_the_next_request_of_a_busy_page` fails without the helper. |
| FP-093 | An HTML body returned as HTTP 200 raised a JSON decoding exception and gave the person a generic error. [0145](implementation/0145-ai-bad-answer.md) maps unreadable responses to a provider failure. An answer that breaks off part way was also asked for twice; the SDK no longer retries after a 200. | Reproduced on 7eef3e4. The adapter tests and both PostgreSQL `bad_model_response` cases pass locally, including no new proposals or Gmail writes. Recheck in CI. |
| FP-099 | The work deletion test looked up a constraint by name across all schemas. A second copy caused `MultipleResultsFound` on 7eef3e4. [0146](implementation/0146-constraint-isolation.md) also matches the identity of the migrated table. | A temporary table reproduces the collision on a clean database. All ten work deletion tests passed after the fix. Separate probes confirmed that a missing or incorrect constraint still fails the test. |
| FP-090 | Firefox reported "Page crashed" in the `browser-engine-smoke` job twice on 2026-12-22 (857ea0c and 90a2db5). The tests' own list wait, not the redesigned page, triggered a Firefox bug ([Mozilla 2090055](https://bugzilla.mozilla.org/show_bug.cgi?id=2090055)). [0132](implementation/0132-firefox-crash-in-ci.md) changed the wait, and Playwright 1.66.0 (#112) ships a Firefox build that carries the fix. The two CI runs left no crash report, so their link to this bug is inferred. A person's own Firefox has the bug until 163, and only extensions that read the affected property could trigger it there. | On Linux, 108 of 108 runs crashed with the bad wait and 0 of 61 with the fixed one. The #112 audit confirmed that Playwright's Firefox has carried the fix since r1575; #112 ships r1586. Reopen if "Page crashed" appears again. |
| FP-092 | While **Delete workspace** or **Leave** waited for its answer, the Invitations panel still accepted clicks. Accepting reloaded the workspaces and dropped the pending answer, so the page kept offering the workspace that was gone and never said so. [0141](implementation/0141-invitations-during-deletion.md) makes the panel wait, as it already did for access changes. | `tests/test_invitation_notice_browser.py::test_invitations_wait_while_a_workspace_is_deleted_or_left` holds the request for both actions, with a confirmed and an unconfirmed answer. All four cases fail on the earlier code and pass with the fix. |
| FP-065 | Two causes of one intermittent browser test, `test_workspace_access_invitation_role_lifecycle_and_last_owner_conflict`. (1) The first-run name was written into a focused name box: fixed in [0088](implementation/0088-first-run-name-focus.md). (2) A timeout waiting for `GET /api/v2/workspaces/{id}` after **Accept invitation** (2026-12-03 locally, 2026-12-21 in CI at 5eb79d9): the test's one-time (`times=1`) list route turned Playwright's interception off just as the page sent that request, and Playwright lost its events. In the reproduction the page had opened the workspace, so nothing suggests people were affected. [0133](implementation/0133-one-time-route-events.md) keeps the route installed. The two recorded failures kept no page state, so their link to this race is inferred from the same symptom at the same line. | `test_accepting_reports_the_workspace_read_that_follows_an_empty_list` forces the order: it fails with the CI error on a one-time route and passes with the fix. On the real page a one-time route lost the event in 6 of 160 unforced refreshes, and the workspace opened every time. |
| FP-096 | Fixed in [0150](implementation/0150-all-day-events.md). An all-day event imported from Google was stored only as two midnights in its own zone, so a London event on Dec 23 read "Tue, Dec 22, 4:00 PM" in Los Angeles. It now keeps its calendar dates (migration 0038), reads "All day" with them in every view, and gets no start-time reminder. An event imported earlier and then edited or shared here keeps its midnight times. | `tests/test_all_day_events.py` on PostgreSQL and `tests/test_all_day_browser.py` in Chromium, with zones on both sides of UTC. |
| FP-091 | Fixed in [0138](implementation/0138-event-times.md). The same event showed different times in different places: Today and an event's details used the event's own time zone, while the Date column, Calendar, Week and reminders used the viewer's. An imported event read 10:00 AM GMT+1 on Today and 11:00 AM elsewhere, so someone could turn up at the wrong hour. Every view now shows the viewer's time first. | `tests/test_event_times_browser.py` (8 cases) and the updated Today test in `tests/test_login_browser.py` fail before the change and pass after. One case follows a real event through Today, the Date column, its details, the sharing review, Calendar, Week and reminders. |
| FP-078 | Fixed in [0136](implementation/0136-reopen-precedence.md). Found by the #117 audit (probe P2): if loading the person's profile failed, a view or filter chosen before **Refresh workspaces** was replaced by the saved place when the pending reopen ran ([0105b](implementation/0105b-remember-where-i-was.md)). Any explicit view, filter, search, project or layout choice now cancels the pending reopen; an untouched page still reopens. | `tests/test_daily_home_browser.py::test_an_explicit_choice_beats_the_place_still_waiting_to_reopen` makes 23 choices in Chromium. On a316e50 22 were replaced (only the workspace picker held); with the fix all stay. |
| FP-086 | When another tab created the first workspace, refreshing left the creation form open with the automatic suggestion. The chooser now distinguishes the untouched suggestion from user input. | The independent audit reproduced this on first run. `tests/test_login_browser.py::test_single_workspace_is_selected_on_load` now checks the collapsed form and blank name after refresh. |
| FP-085 | Closing a sharing review after collapsing More actions tried to focus the hidden Share button. [0110b](implementation/0110b-jade-workspace.md) returns focus to the visible summary in that case and retains the Retry path for uncertain writes. | The independent Chromium audit reproduced focus falling to the page body. `tests/test_recovery_focus_browser.py::test_close_sharing_returns_focus_to_collapsed_actions` and both uncertain-write cases passed with the fix. |
| FP-081 | On a tall desktop viewport during first run, scrolling to Invitations could leave the full-width workspace chooser pinned over invitation buttons. [0110](implementation/0110-workspace-visual-pass.md) applies sticky positioning once the navigation appears in the two-column layout. | The independent Chromium audit reproduced the overlap at 1280 × 900 using hit-testing. `tests/test_app_shell_browser.py::test_wide_screens_put_the_switcher_and_views_beside_the_workspace` passed with static positioning during first run and sticky positioning after creation. |
| FP-089 | Fixed in [0130](implementation/0130-gmail-deletion.md). Found by the #139 audit: `delete_gmail_data` deleted the import records but kept the emails, and the 90-day cleanup finds emails only through those records, so they stayed although the notice promises removal. The command now deletes emails no task uses, and an email that stays keeps its record. | `test_operator_deletion_removes_unused_emails_and_their_records`, `test_an_email_the_command_keeps_is_still_cleaned_up_later` |
| FP-088 | Fixed in [0129](implementation/0129-drafts-startup-guards.md). Hosted mode started with `FLOWPILOT_GMAIL_DRAFTS=1` although the owner has not approved the drafts connection notice. It now refuses until `NOTICE_APPROVED` is set in a reviewed change. | `test_hosted_mode_refuses_drafts_until_the_notice_is_approved` fails before the change and passes after. |
| FP-087 | Fixed in [0129](implementation/0129-drafts-startup-guards.md). Startup did not check that Gmail drafts uses its own Google project, which decision 0064 relies on, so disconnecting drafts could also have ended Gmail or Calendar access. Every pair of enabled Google features is now compared. | The drafts cases of `test_two_features_in_one_project_stop_startup` fail before the change and pass after. |
| FP-083 | Fixed for mailboxes with at most 30 drafts in [0122](implementation/0122-reply-draft-safety.md); with more, the reply stays uncertain and the person checks Gmail. Found by the #131 audit: Check Gmail looked only at drafts in the email's thread and recorded "failed" when none matched, so a draft Gmail filed elsewhere could be saved twice. Every listed draft can now be checked, the thread first, and only a search of Gmail's whole list in a single page reports absent. | `test_a_draft_gmail_filed_in_another_thread_is_still_found` |
| FP-084 | Fixed in [0122](implementation/0122-reply-draft-safety.md). Found by the #131 audit: the 90-day Gmail cleanup cascaded to replies that were saving or uncertain. The cleanup now skips those emails, re-checking under the source lock. | `test_the_cleanup_keeps_an_email_while_its_reply_is_unresolved`, `test_the_cleanup_waits_for_a_save_that_is_running` |
| FP-044 | Railway idle usage was unmeasured. A second reading at 2026-12-14 02:16 UTC (`railway usage --json`, same billing period start 2026-11-30T04:42:59Z as the 2026-12-03 baseline) shows the FlowPilot project at $0.2252 after 13.9 days: about $0.016 per day against $0.0185 at the baseline, nearly all memory, with egress at $0.0005. Railway estimates $0.24 for the period, so idle use with App Sleeping is small and steady. On 2026-12-21 ([0124](implementation/0124-railway-measurement.md)) the period stood at $0.42 after 21.6 days, app memory peaked at 0.33 GB in 4-minute readings (hourly summaries show up to 0.45 GB and 4-hour summaries 0.64 GB, unresolved against the Free plan's 0.5 GB), the volume held 118 MB, and a cold request took 9.3 s against 0.2 s warm. Remaining: a reading after the switch to the Free plan, including memory restarts. | Readings in `.tools/coordination/` (untracked): `FP-044-usage-baseline.json` and `FP-044-usage-reading-2026-12-13.json`. |
| FP-082 | Found while building 0117: an event with the time zone `America` (a folder in the time zone database, not a zone) caused a 500, because `ZoneInfo` raises `OSError` for it. `known_zone` now refuses it like any unknown zone. | The `America` case in `tests/test_manual_events.py::test_manual_event_auth_and_wall_time_validation` expects a 422. |
| FP-080 | Found by the 2026-12-14 live pilot check: after accepting an invitation and then leaving that workspace, "Invitation accepted." stayed next to "You left the workspace…". `workspaceRemoved` now clears the Invitations message. | `tests/test_invitation_notice_browser.py::test_leaving_an_accepted_workspace_clears_the_accepted_message` fails on 698b32c and passes after the change. |
| FP-079 | A fast 422 could leave keyboard focus on Add step after a rejected checklist write. The handler now checks focus while the submitter is disabled and restores it once the correction field is usable. | The Chromium regression `test_fast_checklist_validation_returns_focus_to_new_step` reproduces the failing CI behavior on `5fa0a65`. See [0107b](implementation/0107b-first-run-guidance.md). |
| FP-077 | Following the FlowPilot address from a link on another site (webmail, chat web apps) returned a JSON 403, because `/api/v2/workspace` refused any `Sec-Fetch-Site: cross-site` request and the `/` redirect kept that marking. Typed addresses and bookmarks worked. Found by the 2026-12-09 first-run planning review. [0108](implementation/0108-links-from-other-sites.md) accepts only single top-level `navigate`/`document` GETs to the static shell; data routes are unchanged. | `tests/test_hosted_workspace.py::test_shell_opens_from_a_link_on_another_site[cross-site, same-site]` fail before the change and pass after it, including the refused non-navigation, foreign-Origin, duplicate-header and data-route cases. |
| FP-076 | Pressing **Undo completion** on Today before the completion's reload settled let that reload move focus to the Today heading, because Undo had disabled itself; a denied undo then left focus on the heading and a successful one did not reach the reopened row. This made `test_denied_undo_in_today_focuses_refresh_workspaces` fail in about 5 of 25 CI runs. `focusWorkResult` now leaves focus alone while a task change is pending, because that change places focus when it settles. | `tests/test_task_reopen_browser.py::test_undo_during_today_reload_places_focus_when_it_settles[denied, reopened]` hold the reload and the undo deterministically; both fail without the fix and pass with it. |
| FP-075 | A task created from **Today** without a due date (the editor opened with an empty date) was saved but missing from Today, which lists only tasks due by today; the page said only "Task created." Tasks saved outside other filtered lists vanished the same way. Found by the 2026-12-09 pilot-readiness review. [0105a](implementation/0105a-unfinished-by-default.md) pre-fills today's local date on Today and says why a saved task is not listed and where to find it. | `tests/test_unfinished_default_browser.py::test_today_new_task_is_due_today_or_explained` and `::test_filtered_work_views_explain_a_hidden_new_task` fail before the change and pass after it. |
| FP-074 | Choosing **Sign in** while a sign-in was pending (for example after Back on the Auth0 page) or while already signed in returned raw JSON 409s, and the cancelled, failed, busy and unavailable sign-in pages offered no way forward. Found by the 2026-12-09 pilot-readiness review. [0104](implementation/0104-sign-in-recovery-pages.md) renders both conflicts as pages with the same status and adds a fixed same-origin link to each problem page. | `tests/test_login_flow.py::test_sign_in_conflicts_are_readable_pages` and `::test_failed_sign_in_pages_offer_a_way_forward_without_reflecting_input`, and `tests/test_signin_recovery_browser.py` (2 Chromium tests), fail before the change and pass after it. Existing 409 status assertions pass unchanged. |
| FP-073 | Keyboard focus after work writes, reads and retries. [0097](implementation/0097-work-focus-restoration.md) restored focus after Retry and successful changes. [0098](implementation/0098-editor-save-focus.md) covered failed task and event editor saves. [0099](implementation/0099-work-action-recovery.md) covers failed sharing, checklist and project writes and event detail loads. | On `83bb6a9` the 0099 Chromium tests fail on their focus assertions for all four final paths (7 cases). They cover conflicts for sharing, checklists and event details, an unconfirmed Create project, a failed Edit event load, and checklist validation failures. `tests/test_recovery_focus_browser.py` (0100, from the #103 audit) adds uncertain sharing and checklist writes (503 and lost response; 4 cases fail on `83bb6a9`) and two guards that focus a person moved stays put; removing the `focusLost()` check from either path fails its guard. Real-device and screen-reader coverage is tracked separately in FP-009. |
| FP-072 | After a work status change conflicted (409), failed (5xx) or lost its response (**Start task**, **Complete task**, **Cancel task** and the other row status buttons in Work items, Due tasks and Today, **Undo completion**, and a row's **Cancel event** in Schedule and Events), the page kept the row with its buttons disabled and offered **Retry work list**, but left keyboard focus on the body or the disabled button. Found by the independent audit of #98 (low severity, no data exposure). [0096](implementation/0096-status-change-failure-focus.md) focuses **Retry work list** in those paths, after `syncControls()` for events so Retry is no longer inert, and leaves focus alone if the person had moved it to a usable control. | `tests/test_status_failure_focus_browser.py`: `test_failed_status_change_focuses_retry` [Start task, Undo completion] × [409, 503, lost], `test_failed_status_change_in_today_focuses_retry` and `test_failed_cancel_event_focuses_retry[schedule-409, events-lost]` fail on `1c53476` and pass with the fix; `test_failed_status_change_leaves_focus_moved_elsewhere` guards the opposite case. Moving the event focus into the `catch` (before Retry stops being inert) fails both Cancel event cases. |
| FP-071 | After a work change was refused with 403 or 404 (delete, status change, Undo completion, task editor, Create project, and the event, sharing, checklist and evidence actions), the page cleared the list but left keyboard focus on the removed or hidden control, so it fell to the page body and keyboard and screen-reader users lost their place. Found by the independent audit of #96 (low severity, no data exposure). [0094](implementation/0094-denied-change-focus.md) adds `focusAfterDenied()` at the end of `clearDeniedWork`: it focuses **Retry work list**, or **Refresh workspaces** when Today or Schedule is unavailable, and leaves focus alone if the person had moved it to a visible control. | `tests/test_work_deletion_browser.py::test_denied_delete_explains_and_focuses_retry[403, 404]`, `tests/test_task_reopen_browser.py::test_denied_status_change_focuses_retry[start-404, undo-403, undo-404]` and `::test_denied_undo_in_today_focuses_refresh_workspaces`, plus focus assertions added to `test_today_clears_all_lists_on_denied_task_write` and `test_work_clears_cached_project_names_on_denied_write` in `tests/test_login_browser.py`: 11 fail on `11eadd7` and pass with the fix; `test_denied_delete_leaves_focus_moved_elsewhere` guards the opposite case. |
| FP-070 | Found by the #95 audit of [0091](implementation/0091-delete-archived-notes.md): the `note` erasure grant was checked only when inserted, and the delete branch neither re-checked that the note was still archived nor required a writing role. In an audit experiment, a grant inserted without a row lock survived a concurrent restore and then deleted that note's history. The shipped path was safe because `NotesService.delete` locks the note first and rejects observers. Migration `0025_source_deletion` ([0095](implementation/0095-delete-inbox-sources.md)) adds the role rule to the note check and an archived re-check to the note branch, matching the `work` branch. | `tests/test_source_deletion.py::test_note_grant_requires_writer_and_rechecks_archive` (an observer's note grant is refused; a note restored after its grant keeps its history). Removing either rule fails it. |
| FP-066 | **View source evidence** appeared on every task, including tasks typed in by hand, where it only opened "No source evidence available." Found in the 0079 walkthrough. [0084](implementation/0084-evidence-indicator.md) adds a per-viewer `has_evidence` flag to every work item response, set by one batched query through `access.may_see_evidence` (the evidence endpoint's own rule), so it never reveals someone else's private evidence (decision 0040); the page shows the button only when it is true. | `tests/test_evidence_indicator.py` (14 cases: policy parity, owner/member/observer, private vs shared links, every work response, a deleted link, one query per page) and `tests/test_evidence_indicator_browser.py` (button hidden on a typed task, shown on an accepted inbox task for owner and member, absent for a member on the owner's shared inbox task, shown and openable in a read-only session). |
| FP-068 | Linking a **private** source to a task others could read showed them an `evidence_linked` history event and moved the task's version and update time (re-sorting it, breaking their cursors, forcing a reload on their next edit); the My data export also showed the event and counted other people's private links and events toward its caps, so they could cause a 413. Metadata only, no evidence content. Found while planning 0084. [0085](implementation/0085-private-evidence-history.md) records each event's link visibility, shows private-link events only to their actor (older events fail closed), stops private links from bumping the version, and filters the export before its caps (decision 0041). | `tests/test_evidence_history_privacy.py`: five cases fail with the history and evidence filters disabled and two with the private-link version bump restored; all 26 pass. |
| FP-069 | After 0079, removing your own membership in **Workspace access** could hide the access panel. This happened when it was your last listed workspace, or when the reload failed. Its confirmation or conflict notice then went into the hidden panel, and focus stayed on a hidden button, so the person saw only the welcome text or "Could not load workspaces." Found by the independent audit of #83 (low severity, no data exposure). `refreshContext` now mirrors Your data: when the panel is hidden, the message goes to `#workspace-status` (with "Could not load workspaces." after a failed reload), and focus moves to the name box or the select. | `tests/test_workspace_layout_browser.py::test_removing_your_own_access_reports_it_when_the_panel_hides[last, failed]` fail on `4c6001e` and pass after the fix. |
| FP-064 | The explicitly selected preview `tests/workspace_preview.py` failed at setup with `fixture 'login_browser_provider_logout' not found`, because `login_browser` gained the `login_browser_provider_logout` (0058) and `login_browser_context` (0061) fixtures and the preview, outside normal test discovery and CI, never imported them. The interactive preview (0040) and demo capture (0049) could not run. It now imports both fixtures, as the other browser suites do. | Found by 0076: the capture run failed with that error on `824fc9a` and passes with the imports, both with and without `FLOWPILOT_CAPTURE_PREVIEW=1`. |
| FP-061 | Per-user write rate limits were an accepted gap: apart from sign-in starts (0056), feedback sends (0065) and AI requests (0068), a signed-in account could send writes as fast as the server answered, and an in-memory counter would have reset whenever the app woke (decision 0034). [0077](implementation/0077-write-rate-limits.md) adds a durable limit (decision 0038): each request admitted by `write_identity`, and each `POST /api/v2/session`, counts against a one-minute and a one-day window per verified principal (defaults 120 and 2,000, `FLOWPILOT_WRITE_LIMIT_PER_MINUTE` and `FLOWPILOT_WRITE_LIMIT_PER_DAY`), stored in `write_rate_limits` and decided by one atomic upsert in its own transaction. A refusal is 429 with `Retry-After` before the route runs; a limiter failure is 503. | `tests/test_write_limits.py`: the window, rollover and daily tests (exact `Retry-After` with an injected clock), 12-thread races at a limit of 5 with and without an existing row admitting exactly 5, per-account isolation, no rows for 401/403/413 and malformed JSON, the 503 path, purge and the migration round trip; `tests/test_write_limits_browser.py` for the browser messages. |
| FP-062 | The test-index migration check counted `pg_indexes` rows across every schema, so it failed with `assert 2 == 1` whenever another pytest run, or an `fp_test_` schema left by an interrupted run, held the same index. It now counts only `current_schema()`. The row-lock wait test also counted lock waiters across the whole cluster in `pg_stat_activity`, so another run's waiter could satisfy it; it now matches only sessions blocked by its own blocker (`pg_blocking_pids`). FP-099 covers a separate constraint lookup in the work deletion test. | A planted `fp_test_fp062_repro` schema holding `ix_login_transactions_created_at` makes `test_login_start_index_migration_roundtrip` fail on `ec77bc4` (`assert 2 == 1`) and pass after the fix. Leftover schemas no longer affect these two checks. |
| FP-060 | A checklist tick sent while a task status change was pending could leave the work list locked (New task, row buttons, and navigation disabled, no message) until reload, because a write whose row was replaced never released its pending state. Checklist controls are now disabled while a status change, the task editor, or a dialog is pending; status changes wait for checklist writes; and every write releases its state, asking for a refresh if its row was replaced. Found by the 0064a audit before merge. | [0064a](implementation/0064a-task-checklists.md): `test_status_change_disables_checklist_and_releases_the_list` and `test_checklist_write_for_a_replaced_row_still_releases_the_list` fail on the first 0064a revision and pass now. |
| FP-059 | The row-lock wait test polled `pg_stat_activity` inside one transaction, which returns a fixed snapshot, so CI could miss a waiter that arrived after the first poll. It now ends the transaction between polls. | Found when CI failed on `3171b98`. `test_expiry_is_rechecked_after_waiting_for_row_lock` now refreshes the snapshot. |
| FP-058 | Sessions last a configured 1 to 12 hours instead of ending with the 15-minute access token. Previously every friend was signed out every 15 minutes and lost open drafts. | [0059](implementation/0059-all-day-sign-in.md): Chromium reproduces the expiry with a 3-second token and shows that a configured session outlives it. HTTP and PostgreSQL tests cover the fixed expiry, live authorization, and revocation. |
| FP-057 | Show the verified subject as "Signed in as …" in the workspace header. Previously the owner could not tell which test user was active. | [0058](implementation/0058-provider-sign-out-and-account.md): HTTP and Chromium tests, including a hostile subject rendered literally; live check with two Auth0 users. |
| FP-056 | Sign-out also ends the Auth0 session through `client_id` RP-initiated logout. Previously the next sign-in on the same browser silently reused the previous user's Auth0 session. | [0058](implementation/0058-provider-sign-out-and-account.md): Chromium reproduces the silent sign-in and verifies that credentials are required after sign-out; confirmed live on Railway. |
| FP-055 | Cap anonymous sign-in starts per deployment; at the hourly limit `POST /api/v2/login` returns 429 without writing a transaction, audit row, or cookie. Previously each anonymous start wrote rows with no limit, so a script could exhaust the free Railway database once live sign-in was enabled. | [0056](implementation/0056-bounded-sign-in-starts.md): PostgreSQL, HTTP, and Chromium regression tests cover the cap, concurrent starts, and an earlier start completing. |
| FP-054 | Clear old Work filters when following an accepted inbox task. | The browser workflow sets project, Completed, and High filters before accepting an open task, follows **Go to work list**, and checks the filters and the resulting task row. |
| FP-053 | Clear stale workspace data and the cached write role after forbidden task, project, event, or sharing actions. | A denied task change in Today could leave review and event titles visible. A denied project creation in Work could leave project names and write controls visible. Regression cases cover stale responses and task and project write denials. |
| FP-052 | Restart the affected Schedule list if a later page repeats a visible ID. | Move a visible deadline or event across the page boundary in another session, then load more. Chromium checks the retry, preserved sibling panel, and current ordering. |
| FP-051 | Restart Due tasks if a task moves across the page boundary. | The audit found that rescheduling an already listed task could repeat it with an older version still on screen. Chromium reschedules a listed task before paging and verifies that retry shows it once in the new position. |
| FP-050 | Clear the Schedule deadline preview when an event or sharing request is denied. | The audit found that a 403 on an event change could leave task titles visible after workspace access ended. Chromium denies an event change and verifies that both lists clear until workspace refresh. |
| FP-049 | Keep the Schedule cursor event stable through the page query. | The audit found that a reschedule between the cursor check and page query could repeat the cursor event. PostgreSQL coverage verifies that a competing writer cannot lock that row until the page query finishes. |
| FP-048 | Clear cached project names when the active workspace rejects work access. | The project list is cached per workspace. A current 403 now clears the cache, and Chromium verifies the selector no longer shows project names. |
| FP-047 | Preserve a task's project when a tab has an older project list. | A task can reference a project created from another session. The editor retains its project ID when the catalog has yet to refresh. Chromium verifies that editing the title keeps the assignment. |
| FP-046 | Reload a status-filtered page after a task moves to a new status. | A Chromium regression found that starting a task left it displayed in the Open filter because the browser replaced only that row. It now checks that the task leaves Open and appears under Active. |
| FP-045 | Return a clean validation error for malformed Unicode. | The search audit found that a lone escaped surrogate led FastAPI's validation response to fail while encoding it. A PostgreSQL HTTP regression sends the same payload and verifies a 422 response. |
| FP-042 | Accept a standard PostgreSQL URL for the app and migrations. | The engine rejected hosting URLs beginning with `postgresql://`. Coverage verifies psycopg selection with both accepted schemes and preservation of connection options and escaped credentials. |
| FP-041 | Allow the hosted proxy test to dispose of its synthetic SQLite connection after the readiness request. | The audit reproduced a swallowed SQLite thread-affinity error at cleanup. The focused pytest run with error-level logging passes without the cleanup error. |
| FP-040 | Make the public listener's probe rules and the migration requirement explicit. | The audit confirmed that a trusted public route can reach the app's probe paths unless the listener blocks them. AWS also documents fail-open when all targets are unhealthy. [0031](implementation/0031-hosted-workspace.md) records both constraints and the staging checks. |
| FP-039 | Keep canceled events free of work actions. | The existing Chromium lifecycle caught a Share button after cancellation. The fix keeps browser sharing available for scheduled events and preserves the terminal action check. |
| FP-038 | Enable author edits from Shared work. | Audit found that hiding the create button also stopped the visible edit action. Chromium verifies editing both shared tasks and events and restoring edit focus on cancel. |
| FP-037 | Recover an accepted workspace outside the bounded list. | Audit found that accepting a workspace beyond the first 100 could leave it out of the selector. Chromium omits the workspace on acceptance and on refresh and verifies an active-membership read supplies its current role. |
| FP-036 | Observe live waiting locks in the invitation expiry test. | The first local run missed the worker under a transaction-cached activity snapshot. The regression checks live PostgreSQL locks, holds the unchanged row past expiry and verifies acceptance fails. |
| FP-035 | Clear expired reminders while a poll is pending. | Audit found that a network delay could leave an already-started event or previous-day task visible. Chromium holds a request across both cutoffs and checks that the popup clears each expired title. |
| FP-034 | Compare retained event instants in UTC. | With PostgreSQL set to America/New_York, an event crossing the fall clock change appeared to end before it started. The integration regression uses a non-UTC session, preserves the valid interval and checks that a repeated edit stays a no-op. |
| FP-033 | Preserve untouched event instants when rescheduling. | Audit reproduced a one-hour change to the start when the browser and server disagreed about Havana's offset and the user moved only the end. The Chromium regression simulates offset disagreement and checks the original start survives. |
| FP-032 | Publish the actual local timestamp format in OpenAPI. | The first event candidate advertised RFC 3339 date-time fields that commonly include an offset. The PostgreSQL-backed HTTP test checks the generated pattern accepts the local payload and rejects an offset. |
| FP-031 | Protect an open note draft during workspace operations. | Review found that changing or refreshing the workspace could clear an editor or a pending save. Chromium verifies the workspace controls unlock only after the Notes editor closes. |
| FP-030 | Clear both Today lists after a current workspace access denial. | The two reads can finish in either order during a permission change. Chromium returns a successful pending-review response after a 403 and verifies the private title stays hidden. |
| FP-029 | Pause suggestion review when the date field contains a partial entry. | Chromium can show part of a date while reporting an empty value. The browser regression verifies it blocks acceptance until the entry is completed or cleared. |
| FP-028 | Require a fresh workspace role before showing inbox write controls after a 403. | Review traced a member-to-observer downgrade followed by a successful inbox refresh using a stale role. Chromium verifies the user can reread their source while writes stay hidden. |
| FP-027 | Pause Work items navigation while an inbox write is pending. | Opening Work items before an acceptance committed could show a list without the new task. Chromium holds the review response and verifies the Work items button is paused until the request settles. |
| FP-026 | Preserve the confirmed save message when a work-list reload fails. | Audit traced the Due tasks refresh error clearing the confirmation after a successful status write. Chromium returns a 503 on the refresh and checks both the confirmation and the retry prompt. |
| FP-025 | Pause work-view switching during a pending status save. | Audit traced an old status appearing when the new view read before the write committed. Chromium checks that the selector pauses on save and permits view changes after a conflict. |
| FP-024 | Keep saved text when the corresponding editor field is unchanged. | Review found that loading a title or description into a browser field can normalize line endings. The Chromium test edits only the due date and checks that both original CRLF values are preserved. |
| FP-023 | Make editor fields read-only while a save is pending. | Review found that typing after submission could lose later edits when a successful save closed the form. The Chromium test pauses the PATCH and checks all fields before releasing it. |
| FP-022 | Compute elapsed time before subtracting it from the OAuth response budget. | Windows Python 3.11 post-merge run 44591896009 passed a timeout of `5.000000000000028` to the socket. A frozen-clock transport regression reproduced the same rounding error with the strict five-second assertion. |
| FP-020 | Ignore obsolete work responses before processing session errors. | Review found a delayed 401 from the previous selection could clear the current view. The new Chromium test holds an old 200 or 401 until the new list is visible. |
| FP-021 | Include a newly created workspace in the current selection even when the capped list omits it. | Review traced creation of a name sorted past the first 100 through the alphabetical API list. The UI now includes and selects the authorized creation response, then loads work through the membership-checked API. |
| FP-019 | Callback GET and rejected cross-origin completion leave login cookies untouched. | Independent review found unsolicited requests could cancel pending sign-in. HTTP regressions assert no cookie deletion and no exchange for those requests. |
| FP-018 | Browser form pages use `strict-origin` referrers. | Chromium first rejected a legitimate form POST with null Origin. Real HTTPS provider journeys now verify exact Origin, origin-only referrer, and incumbent Strict cookie preservation. |
| FP-017 | Login checks the expected client during strict token verification. | Existing session round-trip tests caught the extra identity field. Restoring the original result shape preserved their assertions and the new wrong-client check passed. |
| FP-016 | Deadline checks avoid adjusting sockets closed after response EOF. | An independent real-socket probe reproduced a valid JSON response rejected on Windows. The `Connection: close` success regression passes. |
| FP-015 | Code exchange applies a response deadline that interrupts the connection. | Real socket tests exercise slow headers and body while the connection remains active. Connection and DNS limits are documented in [0016](implementation/0016-browser-login.md). |
| FP-014 | Pending-login expiry is checked after acquiring the row lock. | Independent audit and failing regression reproduced consumption after expiry while waiting on an unchanged row lock. Lock-first fix passed eight focused tests and independent full suite of 189 without skips. |
| FP-013 | Windows session-test server uses a fixture-local Selector loop to avoid Proactor reset cleanup leaking server connections. No assertion removed. | Reproduced twice before fix; debugger confirmed leaked active counts. Independent focused suite passed twice and full PostgreSQL/Chromium run passed all 177 tests with no skips. |
| FP-012 | Cookie-name normalization now matches the framework; whitespace cannot hide duplicate or mixed credentials. | Independent audit reproduced five failing regressions before the fix. All five and signed HTTP regressions pass in `2e31179`; independent re-review and all six CI jobs in run 43495939794 passed. |
| FP-003 | GitHub CLI and repository connection verified | Initial push succeeded; PR #1 created and merged using CLI. Sandboxed credential access can still differ from normal host access. |
| FP-011 | An empty DB showed 1 due task; outages showed sample tasks. Due counts over recent rows also missed older records. | Chromium initially failed with expected 0, actual 1. The focus endpoint now counts persisted work; empty, outage/retry, and older-due-item regressions pass locally. |
| FP-004 | Python/PATH dependency addressed for this checkout | Managed `.venv`, committed dependency lock, and Cursor process tasks; fresh CI environments passed. |
| FP-005 | Completion no longer silently confirms a commitment | Dashboard exposes individual Confirm/Start/Complete actions; browser regression passed in PR #5. |
| FP-006 | Environment moved outside sync directory after locks recurred | Copy mode alone did not solve repeated update failures. Fresh environment now lives under local application data, linked by `.venv`; old/residual files are preserved and ignored. See implementation 0007. Exact lock origin remains unconfirmed. |
| FP-001 | Supported TestClient dependency, without warning suppression | httpx2 regression suite passed in PR #5 on Windows/Linux Python 3.11/3.12. |
| FP-002 | Real-browser workflow job implemented | Six Chromium checks passed locally and in CI in PR #5. See FP-009 for remaining coverage. |
| FP-007 | Empty dialog cancellation fixed | Required-title validation no longer blocks Cancel/Close; reproduced failing test now passes in Chromium. |
| FP-008 | Readable server validation errors and recovery | Structured error fields render as text; form remains open and Save re-enables. Chromium regression passed. |

## Next implementation milestones

These are planned capabilities, not reported bugs. Stage 1 is incomplete.

1. PostgreSQL storage/service slice implemented in
   [implementation 0005](implementation/0005-postgres-work-storage.md), merged and
   CI verified. Includes seven tables, workspace-qualified relationships,
   stored-membership authorization, private sources, evidence sharing, and audit
   transactions. Remaining Stage 1 tables are still planned. Pilot identity uses Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)).
2. Increment 0007's signed-access-token API and PostgreSQL HTTP checks are verified.
   Workspace creation/discovery and member administration are verified in 0008.
   Increment 0012 adds optional browser sessions and 0016 adds opt-in browser
   login with synthetic provider coverage. The signed-in workspace and invitation
   acceptance are implemented with synthetic coverage. Live Auth0 sign-in and
   workspace isolation passed on Railway in 0057. FP-056 and FP-057 are fixed in 0058.
3. Private task review (0009) and manual source discovery (0010) now have API
   implementations. Increment 0020 added interactive inbox review and
   authenticated Chromium coverage for capturing a source and accepting a task.
4. Verify an isolated Railway deployment with synthetic data and the free
   allowance. Review access controls before inviting friends or connecting any
   live provider.

## Check cadence and handoff

- During implementation: targeted tests after meaningful behavior changes; record
  discovered issues here and add regression tests for confirmed defects.
- Before merge: applicable lint/format/tests/build checks and successful CI for
  the exact revision. Record what was not tested.
- After merge: verify the PR merged and local main matches remote. Inspect any
  failed main-branch checks before building on that revision.
- Dependencies: weekly Dependabot update PRs are configured. GitHub vulnerability
  alerts and security-update PRs are enabled. Updates require normal validation.
- Between sessions: there is no scheduled development agent, uptime monitor, or
  continuous bug triage process. CI is configured for main pushes/PRs, manual runs,
  and a daily 10:17 UTC check; it does not watch a running application. The daily
  schedule has not yet been observed firing. Add deployment monitoring when there
  is a deployed environment.

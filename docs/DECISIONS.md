# Architecture decisions

## 0069 - Rows are strips, and color means state

The workspace looks like a strip board: each row is a strip with a colored holder, in a
recessed bay. Holder color means late, due today, event or waiting for a decision, always
with a word or icon as well. It never means a project, because project colors would compete
with state and nobody chose them. This replaces decision 0052's accent per view and stripe
under the header; its plain CSS, tokens and motion rules stay. Each view has one filled
button. Archivo replaces Inter because its width axis covers wide headings and narrow dates
in one same-origin file. Rejected: a card layout with a blue primary color (looks like
every other app); sliding strips with animation (the motion rules stand; position is
enough); a transform for the offset (it would capture the fixed details panel). See
[0135](implementation/0135-strip-board.md).

## 0068 - An open task can be completed directly; a blocked one is resumed first

**Decision:** The task moves gain open to completed (0142), with the same roles, version
check, history and repeat rules as completing an active task. Blocked to completed stays
refused. The circle in the lists completes open and active tasks and resumes blocked ones.
The owner approved this on 2026-12-22.

**Why:** For most small tasks "started" carries no information, and the circle means "done"
in other task lists. Blocked does carry information: something is in the way. Resuming first
keeps that meaning, and the history shows when the task was unblocked.

**Trade-off:** One press now finishes a task, so a slip costs more. Undo sits beside the
message, and a completed row keeps its place until the person pauses. Other things can still
move rows, so a mouse or finger press counts only on a circle that has been in that place for
half a second. The list is briefly behind the server, and some presses do nothing, in exchange. Undo
returns the task to open, not to active (0032).

## 0067 - Store how many AI candidates were skipped, as counts on the usage row

**Decision:** A settled note or email AI request records four counts on its `ai_usage`
row: candidates proposed, and skipped as duplicate, ungrounded or not a task (0123b). NULL
means not recorded. This refines 0066, which added no columns: the duplicate rate cannot be
derived from what was stored.

**Why:** The counts are integers about the person's own requests, like the token counts
beside them, and follow the row's export, deletion and 90-day purge. Writing them in the
same statement as the cost keeps one settlement per request.

## 0066 - The AI quality report counts only a person's own use, from existing records

**Decision:** The AI quality report (0123) reads only what the app already stores:
`ai_usage`, suggestion events and reply events. It returns counts and money for the
signed-in person, never text, titles, identifiers, other people's use or the deployment's
total spend.

**Why:** A quality measure should not create new personal data to protect. Limiting it to
the person's own use keeps it a tool for them, not a way to watch other members.

## 0065 - The AI may only fill an empty reply, under its own notice

**Decision:** The AI writes the first text of a reply to an imported email when the person
asks. It fills only an empty reply that is still being edited, never chooses recipients or
subject, and needs its own notice. Hosted mode needs the owner's approval of that notice;
version 2 was approved on 2026-12-19.

**Why:** The person approves the exact text before anything reaches Gmail (0064), so the AI
adds no new outside action. Filling only an empty reply means typed words are never lost.

**Trade-off:** The person must clear the text to ask again. The model can still write
something wrong in plain words, which only the person's review catches.

## 0064 - Approved replies are saved as Gmail drafts, through a separate grant

**Decision:** FlowPilot's first outside action saves a reply the person approved as a
draft in their Gmail, through its own Google project with only `gmail.compose`. It never
sends. An approval binds the version and a hash of the exact content and expires.

**Why:** A draft can be checked and sent, or thrown away, by the person in Gmail. A
separate project keeps reading and drafting independent: Google revokes per project.

**Trade-off:** `gmail.compose` is restricted and would also allow sending, so "never
sends" rests on FlowPilot's code. Gmail has no idempotency key for drafts, so a lost
answer is resolved by looking for a marker, which leaves a small chance of two drafts.

## 0063 - GitHub Actions starts the cleanup every week

**Decision:** A weekly GitHub Actions job sends one request to FlowPilot, with a key that
can only start the retention cleanup. This replaces "without a schedule" in 0056.

**Why:** Slack's deadline needs a schedule, and Railway's free plan has no cron jobs. A
narrow key keeps the database address and the token keys out of GitHub.

**Trade-off:** One more secret to keep. GitHub turns the schedule off after 60 days
without activity in the repository, and nothing reports that, so the operator checks the
job once a month.

## 0062 - Ending Slack access deletes what was imported

**Decision:** When a person disconnects Slack, or removes the app there, delete their
imported Slack messages. Where a task uses one as evidence, replace its text with
"(removed)". `purge_expired` asks Slack about every connection to notice removals.

**Why:** Slack's developer policy requires deleting an app's data within 14 business days
of its removal. Google has no such rule, so Gmail and Calendar imports stay.

**Trade-off:** A shared excerpt can disappear for other members, and the operator must run
`purge_expired` at least every two weeks while Slack is on. Tasks made from a message
stay, because they are the person's own work.

## 0061 - People choose Slack messages with a reaction

**Decision:** Import only messages the person marked 📥, on a click, with the single user
scope `reactions:read`, from one workspace named in the settings.

**Why:** Reading channels needs the history of every channel, most of it written by other
people. A reaction is a deliberate choice of one message, works in direct messages, and
needs no public endpoint for Slack's events, which a sleeping app would miss.

**Trade-off:** Other people can see the reaction, and nothing arrives until the person
clicks. The scope still lets FlowPilot see every message the person reacted to; only its
own code limits it to the marked ones.

## 0060 - AI suggestions from an email belong to the email's own source

**Decision:** The person asks for suggestions on one imported email at a time. Up to
five are stored as numbered proposals of that email's source, next to the single
suggestion any source can have. The email prompt is separate from the pasted-text one,
and a new disclosure version asks everyone for consent again.

**Why:** Pasted text has no source, so each of its suggestions gets its own copy. An
email already has one. Copies would multiply someone else's words, and deleting the
email or its 90-day expiry would miss them. The prompt differs because pasted text is
usually the person's own, while an email was written to them: "I'll send the report" is
the sender's task.

**Trade-off:** A source can now have several proposals, so deletion, the inbox list and
the export had to change. Once suggestions arrive, the
person cannot ask for a fresh set.

## 0059 - Replace the token key in three deployments, re-sealing in between

**Decision:** Deploy the new key second in `FLOWPILOT_TOKEN_KEYS`, then first, then run
`reseal_tokens`, then deploy without the old key. The command names the keys that can
go. Rotate after a suspected exposure or when someone with access leaves, not on a
schedule.

**Why:** Railway briefly runs the old and new containers together, so every running
release must be able to open a token before any of them seals with the new key.

**Trade-off:** Three deployments instead of one. Re-sealing protects future copies of
the database; tokens that already leaked must be revoked by disconnecting.

## 0058 - An imported event belongs to the person once they change it

**Decision:** Import Google Calendar events as private FlowPilot events. A later import
updates or cancels one only if it is still private, scheduled and at the version
FlowPilot last wrote. A deleted event never returns, and "not found" never cancels. An
event that an import canceled is added again if Google brings it back; one the person
canceled is not.

**Why:** Imports run only when the person clicks, so a silent overwrite would be
noticed late. The version already changes with every edit, share and cancellation, so
one comparison protects them all without tracking separate fields.

**Trade-off:** After one small edit in FlowPilot, the event stops following Google, and
the import only reports how many events it left alone. To follow Google again the
person would need a way to take Google's version, which does not exist yet.

## 0057 - Providers share one connection service; each Google service has its own project

**Decision:** Keep the OAuth connection rules in one `ConnectionService`, with each
provider supplying fixed facts and two methods. Connect Google Calendar through a
separate Google Cloud project from Gmail.

**Why:** A second and third copy of security-critical code would drift apart. Google
revokes access per project: revoking one token removes every scope the person gave
that project, for all its clients. With one project, disconnecting Calendar would also
break Gmail, or FlowPilot would have to keep access it said it removed.

**Trade-off:** The operator keeps two consent screens and two test-user lists, and a
person sees two separate consents. A public launch may need one verified project, and
people would then have to reconnect.

## 0056 - Unused imported emails are deleted after 90 days, without a schedule

**Decision:** Delete a source imported from Gmail 90 days after its import unless
a task uses it as evidence, and delete the record that a deleted email was
imported after 365 days. Run this after each import (for that person) and in the
operator's `purge_expired` command.

**Why:** Copies of other people's emails should not pile up because someone
forgot them, but evidence a task relies on must not disappear. Railway App
Sleeping leaves no process to run a timer, and the pilot pays for no scheduler.

**Trade-off:** An inactive person's imports stay until the operator runs the
command, so the notice before connecting says when removal happens instead of
promising a date. After 365 days, an email that still has the label can be imported again.

## 0055 - Gmail import is label-scoped, click-only, and remembers deletions

**Decision:** Import only messages carrying the user label named exactly
`FlowPilot`, at most 20 per click and once a minute, as private plain-text
sources. A per-account ledger of message IDs prevents a second import, even after
the source is deleted or in another workspace. Disconnecting keeps imported
sources and the ledger.

**Why:** The label is the person's explicit choice of each email. A click keeps
reading Gmail visible and needs no worker or webhook. Without the ledger, a
deleted email would return on the next click while it still has the label.
Imported sources may already be task evidence, so deleting them on disconnect
could only be partial.

**Trade-off:** Deleting a source by mistake blocks that email from being imported
for up to a year; the person can paste it as a manual source instead. The ledger
keeps Gmail message IDs, which reveal nothing without access to the mailbox.

## 0054 - Seal provider refresh tokens with AES-256-GCM bound to their row; keys live in a deployment variable

**Decision:** Store a provider refresh token only as AES-256-GCM ciphertext. The
associated data names the connection row, the user and the provider, so a
ciphertext copied to another row does not open. Keys come from
`FLOWPILOT_TOKEN_KEYS` (`id:key` pairs, the first seals, all open) and never
enter the database, logs, errors or exports.

**Why:** A database leak or backup alone must not hand over mailbox access.
Row binding stops a database writer from swapping one person's token into
another's connection. The key list allows rotation without a migration.

**Trade-off:** Anyone who can read both the Railway variables and the database
can open the tokens; an HSM or KMS would separate those, at a cost the pilot does
not justify. Replacing a key follows decision 0059.

## 0053 - Gmail connects read-only through a confirmed, session-bound OAuth return

**Decision:** Request only `gmail.readonly` with PKCE, `access_type=offline` and
`prompt=consent`. The start is bound to the browser session's digest and stored
only as hashes for ten minutes. Google's redirect shows a static page with a
**Finish connecting Gmail** button; only that same-origin POST exchanges the
code. A grant with any other scope, no refresh token or a non-bearer type is
discarded without being stored or revoked. Reconnecting replaces the stored token and
never revokes the old one, even when the Gmail address changed; disconnecting deletes the row first and then
revokes at Google as a best effort.

**Why:** The confirmation step follows the sign-in callback's model (0019): a
cross-site page cannot make someone attach an attacker's mailbox, because the
GET changes nothing and the POST needs FlowPilot's origin and the Strict session
cookie. Google keeps one grant per account and project, so revoking an old or
refused token would also revoke the new one, and an address is not a stable
account identity (Google accounts can be renamed), so FlowPilot cannot safely
tell a switched account from a renamed one.

**Trade-off:** While the Google project is in Testing, refresh tokens expire
after seven days and people must reconnect. `gmail.readonly` exposes the whole
mailbox to Google's grant even though FlowPilot only imports labelled email
(0113), and a public launch would need Google's restricted-scope verification.

## 0052 - The workspace page uses a plain-CSS design system with custom properties

FlowPilot's look comes from one stylesheet of `--fp-` color tokens (light and
dark) and `--ds-` size and font tokens, applied to the existing markup. Panels
stay flat; one accent per view marks the active view, and a stripe of those
accents runs under the header. The two-column shell uses `:has()` and falls
back to one column. Only `box-shadow` and `opacity` animate, and
`prefers-reduced-motion` turns them off. Rejected: a CSS framework or
component library (a build step and a larger CSP surface for a small app); a
web font now (needs `font-src` and a hosted file; system fonts look native);
color transitions (tests read computed colors right after a state change). See
[0109a](implementation/0109a-design-foundation.md).

[0110](implementation/0110-workspace-visual-pass.md) updates the palette and uses a
single evergreen header. The shell continues to use the same token approach.
The [jade revision](implementation/0110b-jade-workspace.md) uses native
disclosures to reveal filters and secondary actions while keeping the
current selection readable in the closed summary.
[0125](implementation/0125-workspace-shell.md) amends two points: Inter Latin is now
bundled and served from the same origin (`font-src 'self'`, no third-party request), and
`border-color` may animate as well. Text stays on surfaces tested for contrast in every
palette; the selection color holds only button text.

## 0051 - In-app Help is a static copy of the friend guide, kept in step by a test

`/api/v2/help` serves `web/help.html`, the friend half of `PILOT_GUIDE.md`, as a
public static page with no script and a policy allowing only same-origin
styles. A test compares its headings and bold labels with the guide's in both
directions. Rejected: rendering the Markdown at runtime (the docs are not
packaged, and a parser adds an escaping risk); linking to the GitHub copy
(leaves the app, and shows owner material); an in-app panel (more script for a
page that should work signed out). See
[0107a](implementation/0107a-help-and-welcome.md).

## 0050 - The workspace page accepts top-level navigations from other sites

`/api/v2/workspace` accepts a `GET` marked `Sec-Fetch-Site: cross-site` or
`same-site` only when it is a single `navigate`-mode `document` request to the
configured host with no foreign `Origin`. The page is static and the session
cookie is `SameSite=Strict`, so the browser sends no cookie with such a
navigation; every data route keeps the same-origin rule. Rejected: keeping the
strict rule (every friend clicking an emailed link got a 403); a `Lax` session
cookie (would send the credential on cross-site navigations); an interstitial
page (another click for no security gain). See
[0108](implementation/0108-links-from-other-sites.md).

## 0049 - Remember the last workspace, view and Work choices in browser storage

FlowPilot reopens where a person left off using one `localStorage` entry keyed
by their user ID, holding only a workspace ID and option values. It follows the
reminder-choice rules of 0042 and 0089: validated as untrusted, used only for
a workspace in the list just returned, removed by Sign out and Reset session,
kept when a session expires. Rejected: a server-side preference (a migration,
export and erasure work for a convenience); restoring the project filter (an
extra request before the first list); restoring Workspace access or Your data
(reopening on the delete screen every day). See
[0105b](implementation/0105b-remember-where-i-was.md).

## 0048 - Work items defaults to unfinished work through a new server filter value

The browser's **Task status** filter starts on `unfinished_work`, a new
`task_status` value that excludes completed and canceled items of every kind
and keeps scheduled events and unfinished commitments. The owner chose "default to Unfinished" on
2026-12-09. `unfinished` keeps its documented tasks-only meaning and is offered
as **Unfinished tasks only**. Rejected: redefining `unfinished` (breaks the API
contract and its tests); filtering in the browser (breaks keyset pages and
**Load more**); a separate "Hide finished" toggle (one more control); keeping
canceled events in the default (they are finished). See
[0105a](implementation/0105a-unfinished-by-default.md).

## 0047 - Background notifications come from an open tab, with constant text; no push until a scheduler exists

After opt-in, a FlowPilot tab shows one OS notification, "You have a reminder.
Open FlowPilot to see it.", when a reminder first appears while the page is
unfocused or hidden. The text never includes a title, count, workspace or ID,
because lock screens and notification history outlive sign-out. Notifications
are shown through a same-origin service worker that has no fetch handler and
stores nothing; it only focuses FlowPilot when a notification is clicked. A
hidden tab still never polls (0042): it sets one timer for the next moment a
reminder can appear (an event entering its lead time, a snooze ending, or
local midnight for tasks) and makes one reminder request then; a tab opened
while hidden checks once. This refines 0042's "no browser or OS
notifications" line: notifications are opt-in and constant-text. The choice is stored with the other reminder
choices in this browser, so nothing is added to the server, export or erasure.
Rejected for now: Web Push with VAPID keys (Railway's Free plan has no cron and
sleeps idle apps, so nothing could send at reminder time; Hobby costs $5 a
month); an external scheduler (a new provider and a public trigger endpoint);
Notification Triggers and periodic background sync (not shipped, or
Chromium-only with browser-chosen hours); polling hidden tabs (keeps the app
awake); titles in notifications (privacy). See
[0103](implementation/0103-background-reminder-notifications.md).

## 0046 - Delete only an unused source, with its suggestion, under a per-source erasure grant

`POST /sources/{id}/delete` deletes the owner's source, its task suggestion,
that suggestion's `proposal_events` and the source's `source_created` audit row
in one transaction, under an `erasure_grants` row with scope `source`. The
database accepts the grant only for a source with no evidence link whose owner
is an active owner or member, lets it delete only that source's history, re-checks
the source at delete time, and requires its release before commit. The service
locks the suggestion before the source, the same order as accepting a
suggestion, and `link_evidence` and `suggest` take `FOR KEY SHARE` on the source
so a concurrent deletion is a clean 404. No body or version is needed because
sources are immutable. The same migration gives the `note` grant the work
grant's role rule and delete-time re-check (FP-070). Rejected: removing evidence
links (rewrites shared work and its history); a tombstone or redaction (an extra
state; leaving already redacts); requiring a dismissed suggestion first (no
state to change for most sources); keeping the suggestion without its source;
deleting all AI candidates from one paste together (some may be evidence). See
[0095](implementation/0095-delete-inbox-sources.md).

## 0045 - Delete only a canceled private task or event, under a per-item erasure grant; keep its sources and suggestion

`POST /work/{id}/delete` deletes the creator's canceled private task or event
with its checklist steps, evidence links and `audit_events` in one transaction,
under an `erasure_grants` row with scope `work` and the item's ID. The database
accepts the grant only for a canceled private task or event whose creator is an
active member, lets it delete only that item's history, and requires its
release before commit. Linked sources stay. The suggestion that created the
task stays accepted with `work_id` cleared, so `task_proposals` now allows an
accepted row without a task. No tombstone is kept. Rejected: deleting shared
items (other members rely on them and their history); deleting unfinished
items (one tap from loss); commitments (no browser path yet); deleting the
suggestion (the source could be suggested again as new); a soft-delete flag
(keeps the text). See [0092](implementation/0092-delete-canceled-work.md).

## 0044 - Delete a note only after archiving, under a per-note erasure grant; detach its inbox copies

`POST /notes/{id}/delete` deletes the author's archived note and its
`note_events` in one transaction under an `erasure_grants` row with scope
`note` and the note's ID. The database accepts the grant only for the archived
note's active author, lets it delete only that note's history, and requires its
release before commit. Private inbox copies made from the note are kept with
their note link cleared and a random `deleted-note:` reference. No tombstone is
kept. Rejected: deleting active notes (one tap from loss); a soft-delete flag
(keeps the text); a member-scope grant (could delete all of the author's note
history); deleting or blocking on the copies (they can be shared task evidence);
HTTP DELETE with a body (inconsistent with the other delete routes). See
[0091](implementation/0091-delete-archived-notes.md).

## 0043 - Advance task reminders: the server filters a bounded date range; the browser labels and keys heads-ups

`GET /reminders` accepts `task_lead_days` (0-7) and returns unfinished tasks due
from the viewer's `local_date` through that many days later, in due-date order,
in the unchanged `{id, title, due_date}` shape and five-task limit. The browser
labels each task against the date it sent and gives a task due later the key
`task:<id>:<due>:before`, which expires at the start of its due date, so a
dismissed heads-up never silences the due-day reminder. This refines 0042's
stored-key rule. Rejected: a server label or `days_until` (needs a time zone and
a new shape); a separate upcoming list with its own limit; a key per day (asks
again every day for a week); reusing the due-day key; an index (0036's
threshold is not met). See
[0090](implementation/0090-advance-task-reminders.md).

## 0042 - Reminder choices live in this browser and can only hide server-authorized reminders

In-app reminder on/off, settings, snoozes and dismissals are saved in
`localStorage`, keyed by FlowPilot user ID and workspace, holding only IDs,
occurrence keys, allowed setting values and times. The stored entry is treated
as untrusted, validated on every read, and removed by Sign out. It can only hide
reminders that the server authorized on that poll. FlowPilot shows no browser or
OS notifications, and delivers nothing while closed, until a service worker and
push design passes provider and privacy review. Rejected: server tables (a
migration and a write path for read-only sessions, plus export, erasure,
retention and audit, for state that matters for a day); `sessionStorage` (one
tab); cookies (sent to the server); storing titles to draw sooner (privacy);
clearing storage on every session end (re-enabling daily); polling hidden tabs
(keeps the free Railway app awake). See
[0089](implementation/0089-persistent-reminder-choices.md).

## 0041 - An evidence link's audience is recorded on its audit event; only shared links change a work item's version

`audit_events.evidence_visibility` records each new `evidence_linked` event's
link visibility. History and the export show the event to its actor (the
source owner) and, for shared links, to every reader; NULL (rows from before
0085) counts as private. Linking a private source leaves the work item's
`version` and `updated_at` unchanged, because share review publishes only
shared projections, so a private link cannot change what a review approved.
The export filters evidence and history before its caps. Rejected: joining
`evidence_links` when reading history (events carry no source, and leaving or
purging deletes links); hiding every link event from non-actors (loses shared
history and leaves gaps); bumping for private links on private tasks (the gap
shows after sharing); backfilling old rows (append-only, ambiguous). See
[0085](implementation/0085-private-evidence-history.md).

## 0040 - A work item's evidence indicator counts only evidence its viewer may see

Every work item response carries `has_evidence`, true only when the evidence
endpoint would show the requesting member at least one entry: they own the
source, or the link is `summary_shared` or `excerpt_shared`. The rule is
`access.may_see_evidence`, which a parity test ties to `visible_evidence`,
and it depends on the viewer's user ID rather than their role, so a workspace
owner never learns that a member's private evidence exists. `WorkService`
sets it with one batched query per response inside the same transaction.
Rejected: an `EXISTS` subquery in each of about fifteen `SELECT *` and
`RETURNING *` statements (the rule copied into SQL many times); a per-task
request from the page (one request per row); a count (more than the button
needs). See [0084](implementation/0084-evidence-indicator.md).

## 0039 - The workspace page shows work before account setup; polish moves controls but never renames or collapses them

The Invitations card follows the active view instead of preceding it. Until a
workspace list arrives with at least one workspace, and again after a load that
finds none or fails, the view tabs and panels are hidden, so a new person sees
only the welcome text, Create workspace and Invitations. The flag changes only
when a load finishes, never while one is in flight, so refreshes do not
flicker. Invitations belong to the person, so a workspace reload keeps them. Work
filters share a responsive CSS grid, and Create project follows the work list.
Layout polish keeps every element ID, label and accessible name, and does not
fold controls into `<details>`. People and the browser suite find controls by
role and name, and a collapsed control is one more click for both. Rejected:
collapsing Invitations, Create workspace and Create project (hides usable
controls, and more than twenty tests and the mobile `details summary` check
depend on them); renaming the "Workspaces" heading (a page landmark that tests
wait on); an evidence indicator to hide View source evidence on manual tasks
(needs a privacy review of private evidence, so it is tracked as FP-066). See
[0079](implementation/0079-workspace-ux-polish.md).

## 0038 - Limit each account's writes with one atomic PostgreSQL upsert over fixed minute and day windows

Every request admitted by `write_identity`, and every `POST /api/v2/session`,
counts one write for the verified principal (issuer and subject): by default
120 a minute and 2,000 a day, set by `FLOWPILOT_WRITE_LIMIT_PER_MINUTE` and
`FLOWPILOT_WRITE_LIMIT_PER_DAY`. The count lives in `write_rate_limits`, one
row of two window starts and two counts per principal, and one
`INSERT … ON CONFLICT DO UPDATE` in its own committed transaction admits or
refuses each request, so parallel requests never pass the limit and a route's
rollback cannot undo the count. Counting runs after authentication, CSRF and
scope checks, so anonymous and cross-site callers create no rows. A refusal
answers 429 with `Retry-After` and leaves the stored row unchanged (the
upsert's `WHERE` clause skips the update). Windows are fixed 60- and
86,400-second spans, independent of the session time zone. If the statement fails, the write is refused
with 503 (fail closed). Rows hold no content, are not exported, and are
purged two days after their day window started; the downgrade drops the
table because the rows are disposable. Rejected: an in-memory counter (resets
when the app sleeps, not shared between processes); counting each person's
rows in the content tables (per table, slow, blind to edits); a global
advisory lock (serializes every account's writes). Fixed windows allow a
burst of about twice the minute limit across a boundary. Supersedes the
deferral in 0034. See [0077](implementation/0077-write-rate-limits.md).

## 0037 - The workspace follows the device's light or dark setting

[0110g](implementation/0110g-workspace-palettes.md) updates the original
decision. The user can choose a palette in Settings. Every palette still
follows the device light or dark setting.

The workspace follows `prefers-color-scheme` with CSS only. Every color in
`workspace.css` is a `--fp-*` custom property set in `:root` (the previous
light values, unchanged) and overridden in one
`@media (prefers-color-scheme: dark)` block. The page declares
`color-scheme: light dark` in the CSS and a matching meta tag so native
controls follow. The original version had no color chooser. A unit
test forbids color literals outside the token blocks and checks WCAG AA
contrast for both schemes (4.5:1 text, 3:1 focus rings and control borders).
Sign-in interstitials and the legacy dashboard stay light. See
[0072](implementation/0072-dark-mode.md).

## 0036 - Sorted work pages use value cursors bound to their sort and filters; Unfinished is an explicit filter

Work items can be sorted by due date or priority on new routes
(`work-page/sorted` and `work-page/sorted/search`) that return
`{items, next_cursor}`, so the exact `{items, next_after}` contract of the
existing routes is unchanged. The cursor carries the last row's sort values
(priority rank, whether the due date is missing, the due date, creation time,
and ID), not a pivot ID: a sort key can change between pages, so a pivot lookup
would give a moved or missing position, and it would need a lock. A
fingerprint of the workspace, sort, and filters makes a cursor reused with
other filters fail with one 422 detail; it is a hash, not a MAC, because a
forged cursor can only reposition the reader within rows already authorized.
The sorts list tasks only. "Unfinished" is a value of the status filter mapped
to `UNFINISHED_TASK_STATUSES`, not a new task status. No index until a
workspace nears 5,000 items or a sorted page exceeds 200 ms at p95. See
[0070](implementation/0070-tidy-work-items.md).

## 0035 - AI suggestions reuse the private review pipeline, behind opt-in and cost caps

An optional Anthropic model suggests tasks from pasted text. It is off unless
the operator sets `FLOWPILOT_AI_SUGGESTIONS=1` with a key, both prices, and a
monthly budget; each person opts in against a disclosure version and clicks for
every request. The model answers through one forced tool with a strict schema;
deterministic code keeps only grounded commitments and requests, and each
becomes its own private source with the ordinary single proposal, so nothing is
a task until the person accepts that exact version. No transaction is held
during the call: a first transaction reserves the worst-case cost under an
advisory lock (20 calls per person per rolling day, a UTC-month budget), a
second stores the suggestions and settles the usage row. Usage rows hold no
text and are deleted after 90 days. A new table for AI candidates was rejected
as duplicating the review, export, and erasure paths. See
[0068](implementation/0068-ai-task-suggestions.md).

## 0034 - Bound request bodies per route in our own innermost ASGI middleware; defer per-user write rate limits

The rate-limit deferral below is superseded by 0038; the body limits stand.

Every request body to the workspace API has a per-route limit, set as code
constants: 64 KiB for task and event writes, 48 KiB for sources, 32 KiB for
notes and feedback, and 16 KiB for everything else. Each limit is at least 12
bytes per allowed character plus 4 KiB, so the longest valid body fits even
with every character JSON-escaped as a surrogate pair; a test checks this
against the OpenAPI schema. `RequestBodyLimit` is our own pure ASGI
middleware, added first so it is the innermost: ingress and host checks
still answer first, and the 413 gets the security headers. It answers a
declared `Content-Length` over the limit without reading the body or sending
`100 Continue`, and counts every other body as it arrives. Starlette's
`max_body_size` was rejected because it answers in plain text, sits outside
our middleware, is not passed through by FastAPI's routes, and Starlette is
only a transitive dependency. Per-user write rate limits are deferred as
FP-061: sign-up is closed, per-object caps already bound storage, and an
in-memory counter would reset whenever the app wakes. Revisit if sign-up
opens, a metered route appears, users go beyond the invited group, or abuse
is seen. See [0069](implementation/0069-request-body-limits.md).

## 0033 - Week agenda: the browser computes the local week; the server filters a date range and an instant window

The Schedule week agenda reads `GET /work-week` with the first local date and
the UTC instants of local midnight on day 1 and day 8, all computed in the
browser. The server returns unfinished tasks due in the seven dates and
scheduled events overlapping the half-open window
(`starts_at < window_end AND ends_at > window_start`); it never receives or
stores a time zone. It checks that the window lasts 6–8 days and starts within
15 hours of the date at 00:00 UTC. Rejected: sending an IANA zone and computing
the week on the server (a second calendar implementation and zone database to
keep in step with the browser's, for no added authority); combining
`/work-schedule` and `/work-due-page` (one hides ended events, neither has an
upper bound); and adding 7×24 hours to a start (wrong across daylight saving).
The layout is a per-tab choice with List as the default, and rows are
read-only links to the existing item view. See
[0067](implementation/0067-week-agenda.md).

## 0032 - Finished tasks reopen to open; reopening a continued occurrence detaches its rule

A completed or canceled task can move to open, under the same rule as other
status changes (any owner or member who can see it). It never returns to its
earlier status. If a repeating task's next occurrence already exists, reopening
it clears its rule in the same versioned UPDATE and records `details_changed`,
so the series continues only on that occurrence and completing the reopened
task again creates nothing. Keeping the rule was rejected: a second completion
would need a second successor, which the unique predecessor link refuses.
"Still needs doing" is now the explicit `UNFINISHED_TASK_STATUSES`, not the
statuses that have a move. See
[0066](implementation/0066-reopen-finished-tasks.md).

## 0031 - Pilot feedback belongs to the account; the operator reads it from the command line

Feedback rows are owned by the signed-in user, not a workspace, and store no
workspace, task content, URL, IP address, or user agent, so leaving or deleting
a workspace never touches them. They are kept until the author deletes them,
the operator removes the account with `delete_feedback`, or the pilot is wiped;
nothing expires automatically. The operator reads them only with
`python -m flowpilot_api.list_feedback` inside the container. A web view was
rejected because it would add the first privileged HTTP route and an
operator-role model for one person. Feedback has no append-only audit, a
deliberate exception to the audit rule: that rule protects shared workspace
state, and a deletion audit would keep metadata about a message the person
chose to delete. There is no email, webhook, or alert. See
[0065](implementation/0065-pilot-feedback.md).

## 0030 - Recurrence on completion, date-only arithmetic, unique predecessor link

A repeating task creates its next occurrence only when it is completed, in the
same transaction as the completion; canceling ends the series. The next due
date is one step from the stored due date using calendar dates only (no time
zone, no server clock, no catch-up to today); monthly rules keep an anchor day.
The successor stores its predecessor's ID, and a partial unique index on
`(workspace_id, recurrence_previous_id)` backs the row lock and version check
against duplicates. A unique (series, due date) key was rejected because due
dates are editable. See [0064b](implementation/0064b-recurring-tasks.md).

## 0029 - Checklists are versioned task data; checking follows status rules

Checklist steps belong to their task. Every step change locks the task row,
bumps its version, recomputes the progress counts from the step rows, and
appends a metadata-only `checklist_changed` event. Only the creator adds,
renames, and deletes steps; any owner or member who can see the task may check
them, as with status changes. Finished tasks keep their checklist unchanged.
See [0064a](implementation/0064a-task-checklists.md).

## 0028 - Retain sign-in records 7 days and sessions 30 days, enforced in the database

Sign-in transactions are deleted 7 days after expiry. Sessions and their audit
are deleted 30 days after they end. Workspace history stays while the
workspace exists (owner decision, 2026-11-30). A trigger allows deleting audit
only past retention. Cleanup runs in small batches during sign-in starts and
through an operator command; there is no scheduler. See [0063](implementation/0063-sign-in-retention.md).

## 0027 - Delete a sole-member workspace and keep a minimal record

Only an active owner who is the workspace's only active member can delete it,
after typing its exact name. Everything is purged under a workspace-scoped
erasure grant that the database itself checks. A record of the workspace ID,
who deleted it, and when remains. See [0062b](implementation/0062b-delete-workspace.md).

## 0026 - Self-service export and permanent leave with transaction-scoped erasure grants

Members can download a per-workspace export and leave permanently. Leaving
deletes their private notes, items, and sources. Shared work stays with the
workspace (owner decision, 2026-11-30). Append-only history is erased only
under a grant row keyed to the current transaction, valid only for a member
who has left, and removed before commit. A session setting was rejected
because it can outlive a pooled transaction. See [0062a](implementation/0062a-export-and-leave.md).

## 0025 - Vendor pinned axe-core for test-only accessibility scans

Accessibility scans use an unmodified, hash-pinned axe-core file in
`tests/vendor/`. Tests inject it with Playwright evaluation, so it is never
served and the production CSP is unchanged. A Python wrapper package was
rejected: it bundles an older axe-core and adds a locked dependency with a
single maintainer. See [0061](implementation/0061-mobile-layout-and-accessibility-baseline.md).

## 0024 - Private workspace first; join by user ID and consent; redirect after sign-in

Each friend starts with a private workspace. Joining a shared one needs the
owner to enter the person's user ID and the person to accept. There are no
bearer invite links. A successful sign-in completion returns a same-origin
303 to the workspace instead of a link page. See [0060](implementation/0060-first-run-onboarding-and-joining.md).

## 0023 - Give browser sessions a configured absolute lifetime

When `FLOWPILOT_SESSION_HOURS` is set (1 to 12), a browser session lasts that
long from issuance instead of ending with the access token. This replaces only
0017's "bound expiry to the original token". Sessions are still never renewed,
authorization is checked on every request, and an operator command revokes one
person's sessions. See [0059](implementation/0059-all-day-sign-in.md).

## 0022 - End the provider session on sign-out and show the verified subject

After FlowPilot revokes its session, the browser navigates to the provider's
configured end-session endpoint with `client_id` and a fixed same-origin
return page, because FlowPilot holds no ID token. The workspace shows the
verified token subject instead of requesting profile scopes. See
[0058](implementation/0058-provider-sign-out-and-account.md).

## 0021 - Use Auth0 as the pilot identity provider

Sign pilot users in through an owner-controlled Auth0 tenant. Accounts are
created by the owner, and public sign-up and social connections are off. Auth0
returns the RFC 9207 `iss` callback parameter and issues RFC 9068 access
tokens. The existing public-client PKCE login therefore works without code
changes. FlowPilot requests only its own API scopes and stores no passwords or
profile data. See [0057](implementation/0057-auth0-pilot-identity.md).

## 0020 - Target a free Railway portfolio pilot

Ship the signed-in workspace as one Railway application service with private
PostgreSQL in a dedicated environment, using Railway's supplied HTTPS origin.
Start with synthetic data and validate
real hosting and identity before inviting friends. This keeps the service count,
cost, and upkeep appropriate for a personal project. The prior AWS direction
in decision 0011 is historical. See [0032](implementation/0032-railway-pilot.md).

## 0019 - Complete login from a same-origin document

Present a script-free callback form and perform code exchange/session issuance on
an exact-Origin POST. This restores Strict session cookies omitted during provider
navigation, permitting rejection of credentials already present. Keep endpoint
configuration explicit, deny redirects/proxies during exchange, verify returned
tokens and exact client, and request only FlowPilot API capabilities. No provider
is selected. See [0016](implementation/0016-browser-login.md).

## 0018 - Claim pending logins before code exchange

Persist only digests of independent state and verifier secrets. Bind the attempt
to trusted issuer/audience/client/callback settings, expire it after five minutes,
and consume it atomically with append-only audit. Consumption never establishes
identity; returned access tokens still require strict verification. Keep provider
HTTP and cookie behavior in a future adapter. See [0015](implementation/0015-login-transactions.md).

## 0017 - Keep browser credentials opaque and server-revocable

Exchange only a verified, read-scoped access token on an explicit loopback origin.
Store a random credential's digest and verified identity/scopes rather than the
provider token. Bound expiry to the original token; do not add sliding renewal.
Origin and CSRF checks protect cookie writes while existing services keep checking
membership. This supports future browser login without choosing a provider or
weakening the current identity contract. Retention, full sign-in/callback and
deployment controls remain separate work; see [0012](implementation/0012-browser-sessions.md).

## 0016 - Review a source-derived task before creating canonical work

Keep one private proposal per manual source. A correction keeps the proposal
pending and invalidates its previous version. Accept only the exact version and
commit task, private evidence, and review history in a single transaction.
See [implementation 0009](implementation/0009-private-task-review.md).

## 0015 - Provision workspaces from verified identity and serialize owner changes

Create users/workspaces/initial owner/audit together using the verified principal,
not client-selected owner fields. Use a shared resolver for stored membership.
All role/active-state mutations lock the workspace before member rows, then check
the exact target version and last-active-owner rule. Keep departed memberships
and private ownership for history; reactivation is explicit. Initial manual grants
target registered same-issuer IDs; invitation delivery/consent is a later flow.
See implementation 0008 for the concurrency proof, privacy boundary, and limitations.

## 0014 - Separate the verified workspace API from the legacy demo

Introduce an explicit bearer-authenticated API factory with a strict RS256
access-token profile and scoped PostgreSQL services. Do not mount legacy
unauthenticated routes into it, accept caller-asserted identity headers, or use
token role claims as workspace membership. No live provider is chosen; a compatible
provider/session flow still needs configuration and review. See implementation 0007.

## 0013 - Introduce PostgreSQL behind an internal authorized service first

Use SQLAlchemy Core transactions, psycopg, and explicit Alembic migrations. Keep
SQL values bound, scope relationships with composite workspace foreign keys, and
resolve membership inside every service transaction. Freeze migration definitions
instead of importing live models. Keep the legacy local UI operational while
verified request identity and remaining Stage 1 records are implemented; do not
expose the new service through self-asserted identity headers. See implementation 0005.

## 0012 - Establish reproducible verification and pure policies first

Use uv with a committed dependency lock, pytest invariants, Ruff, and a Windows/Linux
CI matrix before replacing persistence. Keep authorization policies independent
of HTTP and storage so cross-workspace privacy rules can be reviewed and tested.
Wire them only to verified identities and stored membership; standalone policy
tests do not establish API authentication. See implementation 0004 for boundaries.

## 0001 — Use a Python modular monolith first

**Decision:** Build the first backend as a single FastAPI application with separate domain, API, and persistence modules.

**Why:** Python fits the project's AI/API learning goals; FastAPI and Pydantic make HTTP contracts and validation visible. One deployable process is easier to learn and operate while requirements change.

**Trade-off:** Module boundaries need care because the application is not physically split. We will add services only when operational needs justify their network and deployment complexity.

## 0002 — Keep lifecycle decisions deterministic

**Decision:** Model work item transitions as explicit rules in ordinary code.

**Why:** A model may misread context. It can propose a status change, but server-side rules and authorized users determine what becomes canonical state.

## 0003 — Use SQLite only for local development

**Decision:** The current scaffold uses Python's standard-library SQLite driver for synthetic local data; the next multi-user storage design uses PostgreSQL and Alembic migrations.

**Why:** The first lifecycle could be learned without cloud infrastructure. SQLite is not suitable as the team's shared product database.

## 0004 — Reject stale state updates

**Decision:** Require an expected record version for status transitions and increment the version after accepted changes.

**Why:** A stale client should be told to reload instead of silently overwriting newer work. This is optimistic concurrency control.

## 0005 — Record state history atomically

**Decision:** Write a canonical state change and its event history in one transaction.

**Why:** The audit trail should not diverge from the state after a partial write.

## 0006 — External actions require exact human approval

**Decision:** Future email, messaging, calendar, and other provider actions must be approved against the exact destination and payload version that will execute.

**Why:** A generated tool call is not user authorization. Any edit invalidates the approval; execution re-checks identity and permissions and uses idempotency protection.

## 0007 — Position FlowPilot as a unified work coordination hub

**Decision:** Expand the product statement from an email commitment assistant to a cross-app work coordination hub while preserving commitment-to-completion as the core workflow.

**Why:** Gmail, Slack, Teams, notes, calendars, and future sources all matter because they carry overlapping work signals. The product's value comes from linking those signals to trackable work, not duplicating each provider's full UI.

**Trade-off:** The integration surface, permissions, and privacy model are larger than the first concept. We will add one connector at a time and validate with a constrained pilot.

## 0008 — Add provider integrations through adapters

**Decision:** Normalize source references behind provider-specific connector modules; keep provider scopes, webhooks, and APIs out of the core work-item model.

**Why:** Provider capability and access rules differ and change. Adapters limit the impact of those differences and make unsupported use cases explicit.

## 0009 — Start with manual/synthetic workflow, then read-only integration

**Decision:** Build and evaluate the unified workflow with synthetic/manual data before connecting a live source. The first live provider will be selected only after a scope and policy review.

**Why:** Gmail, Slack, Teams, and Keep each have distinct permission and account constraints. Designing the domain and UI with fixtures lowers risk and avoids assuming every API is available to every user.

## 0010 — Serve the first UI as a same-origin local web shell

**Decision:** Start with a small static dashboard served by FastAPI and use the existing local API for manual commitment capture and lifecycle changes. The first shell has no frontend build dependency and uses synthetic display-only inbox/schedule examples.

**Why:** This makes the product's daily workflow tangible while preserving the current local-only, synthetic-data boundary. Same-origin requests avoid adding a separate development server and cross-origin policy before there is an authenticated frontend architecture.

**Trade-off:** This is a deliberately small UI foundation, not a scalable client architecture. Before production, choose an authenticated frontend/session model, implement authorization, threat-model browser request protections, and decide whether static hosting or a separately deployed frontend is justified.

## 0011 — Use AWS as the planned deployment learning target

**Decision:** After access controls and PostgreSQL migrations exist, deploy the modular monolith as a container on ECS Fargate, store images in ECR, use RDS PostgreSQL, Secrets Manager, CloudWatch, Terraform, and GitHub Actions OIDC.

**Why:** This exercises practical cloud delivery, IAM, containers, managed data, infrastructure as code, observability, and secure CI/CD without prematurely splitting a learning project into microservices.

**Trade-off:** AWS creates ongoing cost and operational responsibility, and the current local API is not safe for public deployment. Do not provision resources until security readiness and a spending limit are agreed; budget alerts are delayed rather than real-time.

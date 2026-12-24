# Learning guide for the current foundation

## A date is not an instant

Google ends a one-day event on December 23 at the date December 24. Using
[0150](implementation/0150-all-day-events.md), write that event as two instants for London,
then read them in Los Angeles. Which stored fact is lost if only the instants are kept?

## Checking a successful HTTP response

Compare the HTML and missing content type cases in `tests/test_ai_anthropic.py`.
Which one can still provide reliable token counts? Trace how [0145](implementation/0145-ai-bad-answer.md)
decides what to charge when those counts are unknown.

## Identifying a PostgreSQL constraint

In [0146](implementation/0146-constraint-isolation.md), two tables have checks
with the same name. Predict how many rows the query returns with and without
the `conrelid` condition. Why would adding `LIMIT 1` make this test unreliable?

## Revealing controls on demand

In Work items, open Filters & search using the keyboard and select High
priority. Close the section, then inspect the selected option and the text
in the summary. Explain why closing a native disclosure leaves the filter
active. See [0110b](implementation/0110b-jade-workspace.md).

## Liveness and readiness in a packaged deployment

Run the hosted image rehearsal and compare the probe responses before and after
migration. Explain why Compose waits for liveness when starting the app, then
checks readiness separately. [Hosted image rehearsal](implementation/0046-hosted-image-rehearsal.md)

## Calendar dates and event times

In the local preview, compare a task due on a particular day with a meeting at
9 a.m. Use the workstation’s time zone settings or the browser test’s time zone
override to compare the displayed task date and which deadlines count as
upcoming. Trace `localDate()` in the browser and `from_date` in the API to see
where the cutoff is applied. [Schedule deadlines](implementation/0042-schedule-deadlines.md)

Run the deadline API with a page size of one and two tasks due the same day.
Trace why the next page looks for a later due date or an earlier creation time
on the same day. [Deadline browsing](implementation/0043-schedule-deadline-browsing.md)

In the Due tasks browser test, trace the control state while a page load is
pending. Explain how starting an edit during that request could lose
the draft if the cursor had changed. [Due task pagination](implementation/0045-due-task-pagination.md)

## Paging by a mutable date

Trace `WorkService.list_schedule` and its test in 0041. Create two events
that start at the same instant and follow the pages with a limit of one.
Explain how the ID breaks the tie. Reschedule the event used as the cursor
and compare its old version with the version after the edit.
See [Schedule](implementation/0041-workspace-schedule.md).

This project assumes basic Python and Java knowledge, but limited experience with web services and production systems. The goal is to understand the request path and trade-offs, not memorize every line.

## Concepts in this increment

- **HTTP API:** routes map an HTTP method and URL to validated input and a response.
- **Pydantic schema:** a boundary that parses untrusted JSON and rejects invalid or unexpected fields.
- **Domain rule:** a product rule expressed independently of HTTP and storage. Here, not every status can transition to every other status.
- **Repository:** the module that translates domain operations into SQL.
- **Parameterized SQL:** values are sent separately from SQL syntax, preventing input from being interpreted as executable SQL.
- **Transaction:** a group of database writes that either all commit or all roll back.
- **Optimistic concurrency:** a client supplies the version it read; the server rejects the update if the record changed since then.
- **Append-only event history:** changes are recorded as new rows rather than overwriting past events.
- **Liveness vs readiness:** liveness answers whether the process responds; readiness checks whether a required dependency is available.

## Walk the request path

For a status update, start in `services/api/src/flowpilot_api/main.py` at the transition route. Follow the validated `CommitmentTransition` schema to `repository.transition_commitment`, then to `domain.can_transition` and the transaction in `database.py`. Note where the record version is checked, where the event is inserted, and how failures become HTTP `409` responses.

## Questions to be able to answer

1. Why can the model suggest a state change but not decide whether that change is legal?
2. Why are the status update and event insertion inside the same transaction?
3. What race does `expected_version` prevent?
4. Why does loopback binding not substitute for authentication in a deployed service?
5. Why must imported email be treated as data rather than trusted instructions?

## Verification and access policy exercises (increment 0004)

Read `tests/test_api.py` alongside `database.py`: deliberately failing an event
insert proves that the status update rolls back. Explain why a test that only
checks a successful response would miss this failure mode.

Read `access.py` and `tests/test_access.py`: compare workspace membership with
source ownership. Explain why an owner can read a shared task but cannot inherit
another member's private email. The policies are not yet wired into HTTP routes.

Read `work.py`: compare task and commitment states, then try an event with no
timestamp offset. Explain why an IANA display zone alone does not identify a
unique instant around daylight-saving changes.

Read `uv.lock` and `.github/workflows/ci.yml`: explain how a lock and fresh CI
environment reduce "works on my machine" failures. Track current gaps and the
next implementation milestone in [STATUS.md](STATUS.md).

## PostgreSQL and migration exercises (increment 0005)

Read `migrations/versions/0001_work_storage.py`: find a composite foreign key.
Explain which accidental cross-workspace relationship it blocks and why it cannot
decide whether a member is active. Trace a service transition from `_member` to
the work row lock, expected-version check, UPDATE RETURNING, and audit insertion.

Read `tests/test_postgres.py`: explain why each test uses its own schema and why
the test database must be explicitly named. Compare a migration downgrade on a
disposable test database with running that command on retained development data.

## Browser regression exercises (increment 0006)

Read the empty-dialog and whitespace-title tests in `tests/test_browser.py`.
Explain why the API suite passed even though Cancel and validation messages were
broken. Find the boundary where a structured error becomes user-visible text,
and explain why textContent matters for an injection-shaped title.

## Identity and authorization exercises (increment 0007)

Trace a token from HTTPBearer to signature/claim validation, API scopes, stored
membership, workspace query, and optimistic concurrency. Explain why all of these
checks are needed even when the signature is valid. Find the tests where an
observer includes an owner role claim and is still denied, and where an ID-token
type is rejected before an access token can be accepted.

## Workspace administration exercises (increment 0008)

Read `membership_service.py` beside the concurrent-owner-departure test. Explain
why checking an owner count without first taking the workspace lock would race,
and why a membership version alone would not protect two different owner rows.

Trace create_workspace: find the issuer/subject uniqueness constraint, the owner
membership insertion, and audit write. Explain why a failure must roll back all
three, while a read-only workspace-discovery request must not register an account.

Compare deactivating a membership with deleting an identity or source. Explain
why an expired privilege should deny new requests while preserving audit attribution
and keeping private source ownership with its original user.

## Review concurrency

Exercise for [0009](implementation/0009-private-task-review.md): open a proposal
in two clients and correct the title in one. Predict what happens when the other
accepts the old version. Then explain why the row lock alone cannot tell which
title a person actually reviewed.

## Paginating a private inbox

Exercise for [0010](implementation/0010-private-source-inbox.md): write down
four sources with identical capture times. Predict which IDs appear on each
two-item page, then add a newer source between requests. Why must the cursor
lookup use the same privacy filter as the list?

## Type narrowing

Exercise for the [application typecheck](implementation/application-typecheck.md):
trace the possible values of the audience before and after the configuration
guard. Explain what Pyright can infer and why the application must still reject
an empty audience at startup.

## Resources

For [0012](implementation/0012-browser-sessions.md), compare authentication,
workspace authorization and CSRF. Why must an unexpired browser session still
check membership? Why does SameSite not protect two different localhost ports?
Trace a logout audit failure and explain why the cookie must remain usable until
the revocation transaction succeeds. Predict what a request already authenticated
before logout can still do.

For [0011](implementation/0011-dashboard-focus.md), compare a workspace with no
records to an unreachable workspace. Which one can safely display zero? Explain
why the 50 most recent rows cannot answer a question about every due commitment.
Hold one read response while a second completes: explain why both success and
failure handlers must check the sequence number before changing the display.

- [FastAPI tutorial](https://fastapi.tiangolo.com/tutorial/)
- [Pydantic model documentation](https://docs.pydantic.dev/latest/concepts/models/)
- [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
- [PostgreSQL tutorial](https://www.postgresql.org/docs/current/tutorial.html)

## Local PostgreSQL test isolation exercise

Read [implementation 0013](implementation/0013-local-postgres-tests.md), then trace
the `pg` fixture in `tests/conftest.py`. Explain the difference between a container,
a persistent volume, a database and a schema. Why do both a separate test database
and a random schema per test help protect development work?

## Work pagination exercise

Read [implementation 0014](implementation/0014-work-pagination.md). Sketch two
pages of tasks with equal creation timestamps. Explain why UUID breaks the tie,
why an update-time cursor could skip a task after a status change, and why the
cursor lookup needs the same privacy check as reading a task.

## Pending login exercise

Read [0015](implementation/0015-login-transactions.md). Explain what state and
PKCE each protect, why a database digest cannot redeem an authorization code,
and why two callback workers need both a row lock and a conditional update.
Why would an unlocked read followed by a write race? Why does claiming a transaction not prove user identity?
Then explain why expiry must be checked after acquiring the row lock (FP-014).

## Browser login exercise

Read [0016](implementation/0016-browser-login.md). Trace the Lax pending cookie and
Strict session cookie through provider navigation, callback GET and completion
POST. Explain why the callback presents a form, why hidden fields need validation,
and why successful code exchange still requires signature/client verification.

## Workspace screen exercise

Read [0017](implementation/0017-workspace-screen.md). Simulate a work page returning
after a workspace switch. Explain which state makes that response obsolete and
why the service still has to authorize every request.

## Task editing exercise

Read [0018](implementation/0018-manual-task-editing.md). Open the same task in two
tabs, save different titles, and explain how the second request's version check
protects the first change and keeps the audit history consistent.

## Due task exercise

Read [0019](implementation/0019-task-lifecycle-and-due-view.md). Give an older
task an earlier deadline than the newest 20 items and find it in Due tasks.
Complete it and watch the next eligible task appear. Explain why the database has
to apply visibility and status filters before taking the first 20 rows, even
though the application already checks who is signed in.

## Private inbox exercise

Read [0020](implementation/0020-signed-in-private-inbox.md). Open one synthetic
source in two tabs. Edit and save the suggestion in the first tab, then try to
accept the previous version in the second. Reload the second tab's source
details and explain which saved fields acceptance will copy into the task.

## Today exercise

Read [0021](implementation/0021-today-due-work.md). At 10:30 p.m. in Los Angeles
on January 2, imagine 20 unfinished tasks due January 2 and one due January 3.
Explain which tasks appear and why a 21st row with a later date cannot trigger
the overflow notice.

## Upcoming events exercise

Read [0023](implementation/0023-today-upcoming-events.md). Compare 9 a.m. Eastern
and 8 a.m. Central on the same day. Explain why the database orders event
instants using offset-bearing timestamps, and why it uses the record ID to break
a tie before limiting the results.

## Private notes exercise

Read [0024](implementation/0024-private-sticky-notes.md). Open a synthetic note
in two tabs, then save two different edits. Explain why the second save needs
the current version and why the audit event and successful edit belong in the
same transaction.

## Manual event exercise

Read [0025](implementation/0025-manual-workspace-events.md). Try scheduling a
synthetic event at 1:30 a.m. in New York on November 3, 2030. Enter that time
again in UTC using the instant you intend. Explain why the date, wall time,
and zone can identify two instants during the fall clock change.

## In-app reminder exercise

Read [0026](implementation/0026-in-app-reminders.md). Dismiss a synthetic
event's reminder. Change the event's title and then its start time. Explain why
the reminder stays dismissed after the title edit and reappears after the
reschedule. Compare this with using the record version as the dismissal key.

## Reminder settings exercise

Read [0027](implementation/0027-reminder-settings.md). Snooze a group for 15
minutes, then change the preference to five. Explain why the first group's
deadline stays fixed. Switch from events to tasks while a reminder request is
running and explain how request generations protect the new selection.

## Workspace access exercise

Read [0028](implementation/0028-workspace-access.md). Try demoting the last
active owner, then promote a synthetic teammate and repeat the change. Compare
the authorized membership version with the workspace-wide owner count. Explain
why removing the current user's access also requires reloading their workspace list.

## Workspace invitation exercise

Read [0029](implementation/0029-workspace-invitations.md). Have a synthetic
owner offer Observer access and inspect the pending offer in the recipient's
session. Revoke the invitation before the recipient accepts. Explain why the
workspace lock, offer version and two append-only histories protect different
parts of the workflow.

## Workspace sharing exercise

Read [0030](implementation/0030-workspace-sharing.md). Open a task's sharing
review. In another tab, edit its title or link another evidence item before you
confirm. Explain why the older confirmation fails and which evidence fields an
observer sees after reviewing the new version.

## Hosted workspace exercise

Read [0031](implementation/0031-hosted-workspace.md). Trace a request from the
browser through the load balancer to the workspace. Explain where HTTPS ends,
how Uvicorn learns the original scheme, and why choosing a trusted proxy list
still leaves the application responsible for checking Host and Origin.

## Railway deployment exercise

Read [0032](implementation/0032-railway-pilot.md). Trace the database URL from a
Railway variable to the migration and application processes. Explain why
`/readyz` should fail after a database connection succeeds if the migration
revision is wrong, and how the separate probe hostname limits access.

## Database connection exercise

Read [0033](implementation/0033-idle-database-connections.md). Trace a PostgreSQL
connection from checkout through commit or rollback and scope exit. Explain
which settings reuse the connection and why closing it can help an idle service sleep.

## Authenticated proxy exercise

Read [0034](implementation/0034-authenticated-pilot-ingress.md). Trace a login
POST through the Worker and app, then explain why the gateway returns the
identity provider's redirect to the browser and why FlowPilot still checks Origin.

## Railway pilot exercise

Read [0035](implementation/0035-railway-direct-pilot.md). Explain why the app
can require one exact HTTPS header but still depends on which services can
reach its listener. Trace how the smoke command detects a public readiness probe.

## Work search exercise

Read [0036](implementation/0036-work-title-search.md). Compare a search that
matches titles before pagination with searching only the items already visible
in the browser. Explain where membership is checked in both cases.

## Task status exercise

Read [0037](implementation/0037-task-status-filter.md). Start a task while
viewing Open tasks and explain why it disappears from the list. Explain why
canceling an event still leaves it out of the Canceled task filter.

## Project assignment exercise

Read [0038](implementation/0038-workspace-projects.md). Assign a private task
to a project and open its sharing review. Move the task to another project in
a second session, then explain why the original sharing approval expires.

## Priority exercise

Read [0039](implementation/0039-task-priority.md). Mark a private task High,
open its sharing preview, and change it to Low in another session. Explain the
version change and how an authorized High filter responds.

## From a suggestion to its saved task

Accept a suggestion, rename the task, and create a second task with the
suggestion's original title. Reopen the suggestion and choose **Open saved
task**. Which field in the accepted proposal identifies the correct task?
Trace the read and its access check in [0054](implementation/0054-open-saved-task.md).

## From a note to a suggestion

Write a note and choose **Review as task**. Edit the note, then repeat the
first request with `expected_version` 1 and again with 2. Why does one return
409 and the other a new suggestion? Accept the first suggestion and explain
why its evidence keeps the original text. Trace the row lock and the
`(note_id, note_version)` index in [0055](implementation/0055-review-private-note-as-task.md).

## A cleanup that can never block sign-in

Run `test_sql_failure_inside_purge_savepoint_keeps_sign_in_working` in
`tests/test_retention.py`. Why does the failed `SELECT 1/0` not abort the
sign-in transaction? Why is the start lock free afterwards? Why does the audit
trigger check retention itself instead of trusting the purge query? See
[0063](implementation/0063-sign-in-retention.md).

## Where keyboard focus goes when its control disappears

Read [0094](implementation/0094-denied-change-focus.md). In Chromium devtools,
focus a work row's button, then remove the row from the console and inspect
`document.activeElement`. Do the same after setting `hidden` on a focused
button. Why does `focusAfterDenied` check `[hidden]` as well as `isConnected`,
and why must it leave alone focus that a person has moved somewhere else?

Then try [0097](implementation/0097-work-focus-restoration.md). Activate
**Retry work list** by keyboard and check that the heading receives focus.
Press Tab and then Shift+Tab. What does `tabindex="-1"` let the app do that
normal tab navigation does not?

## Disabled and inert controls lose focus

Read [0096](implementation/0096-status-change-failure-focus.md). In Chromium
devtools, focus a row's **Start task** button, then run
`document.activeElement.disabled = true` and inspect `document.activeElement`
again. Next, set `inert` on **Retry work list** and call its `focus()`: what
happens? Explain why `mutate` in `workspace-events.js` asks for focus only after
`syncControls()` has run, and why `focusLost()` also checks `:disabled` even
though Chromium already moves focus to the body.

## Service workers without a fetch handler

Read [0103](implementation/0103-background-reminder-notifications.md). A
service worker's scope decides which pages it controls, and a `fetch` handler
is what lets it intercept their requests. In Chromium devtools, open
Application → Service workers after opting in: which scope is shown, and why
does `/api/v2/workspaces/...` fall inside it? Explain why FlowPilot's worker
can control those pages without seeing any of their responses. Then explain
why the hidden tab's single timer does not keep the Railway app awake, while a
30-second poll would.

## Lock order and deadlocks

Read [0095](implementation/0095-delete-inbox-sources.md). In a scratch copy,
swap the first two locks in `WorkService.delete_source` (the suggestion and the
source) and trace it against `ProposalService.review` accepting the same
suggestion: which transaction waits for which? Then explain why
`link_evidence` takes `FOR KEY SHARE` on the source, and what
`test_link_evidence_waits_for_a_source_deletion` returns without it.

## Breaking an append-only rule safely

Run `tests/test_my_data.py`. Why is the erasure grant keyed to
`pg_current_xact_id()` rather than a session setting? What stops a grant
from deleting another member's notes or surviving past commit? See
[0062a](implementation/0062a-export-and-leave.md).

Then read [0091](implementation/0091-delete-archived-notes.md). Why must a note's
Private inbox copies be detached before its `note_events` are deleted? What
stops a `note` grant from deleting another note's history? Why does the trigger
check `TG_TABLE_NAME` in its own `IF` before reading `OLD.note_id`?

Then read [0092](implementation/0092-delete-canceled-work.md) and run
`test_work_item_foreign_keys_are_all_handled`. In a scratch database, add a
table with a foreign key to `work_items`: which test fails, and what would
`delete_work` do to such a row without it? Why does an accepted suggestion keep
its state instead of being deleted with its task?

## Why a long word breaks a phone layout

In a scratch copy, remove `body { overflow-wrap: anywhere; }` from
`workspace.css` and run `test_mobile_views_fit_and_pass_axe`. Read the
offender list, then explain min-content sizing in a flex row. Why is axe
injected with `evaluate` and not a `<script>` tag? See
[0061](implementation/0061-mobile-layout-and-accessibility-baseline.md).

## A Strict cookie across a redirect

Run `test_cross_site_login_continues_into_session_reload_write_logout`. Sign-in
began on another site, so why is the redirected workspace request same-site,
and why does it carry the Strict cookie? Why would the shell still work
without it? Then run `test_copy_user_id_falls_back_to_selection` and explain
why the Clipboard API can fail. See
[0060](implementation/0060-first-run-onboarding-and-joining.md).

## Token lifetime versus session lifetime

Run `test_browser_session_lifetime_versus_short_token` in
`tests/test_session_browser.py` for both parameters. Why can the session safely
outlive the 3-second token? What still stops a removed member from reading
a workspace inside a 12-hour session? See
[0059](implementation/0059-all-day-sign-in.md).

## Two sessions, one sign-out

In `tests/test_login_browser.py`, run
`test_sign_out_ends_provider_session_and_next_sign_in_prompts` with the
provider navigation removed from `endSession` in a scratch copy. Why is the
next sign-in silent? Explain why the return address is built from
configuration instead of the request, and why an expired FlowPilot session
still offers **Sign out**. See
[0058](implementation/0058-provider-sign-out-and-account.md).

## Counting before inserting

In `tests/test_login_transactions.py`, run the concurrent start test with the
advisory lock line removed in a scratch copy. Why can more starts than the
limit succeed? Explain why an advisory lock fits here when there is no row to
lock, and why rejected starts are not audited. See
[0056](implementation/0056-bounded-sign-in-starts.md).

## Recompute, don't increment

In a scratch copy of `checklists.py`, change the UPDATE to
`checklist_done = checklist_done + 1` for a check and run
`tests/test_task_checklists.py`. Which test fails, and what happens to the
count when someone unchecks a step or deletes a checked one? Explain why recomputing the counts from the
step rows inside the locked UPDATE cannot drift, and what the CHECK constraint
on `work_items` adds. See [0064a](implementation/0064a-task-checklists.md).

## A unique link as an idempotency backstop

Completing a repeating task is protected twice: the transition locks the task
row and checks its version, and the database refuses a second row with the same
`(workspace_id, recurrence_previous_id)`. In a scratch database, run
`tests/test_task_recurrence.py::test_successor_conflict_rolls_back_the_completion`
and read how it plants a stray successor. Why does the completion itself roll
back too, rather than completing without a next task? Then remove `FOR UPDATE`
from `WorkService._work` in a scratch copy and rerun
`test_concurrent_completions_create_one_successor`: which protection still
holds, and what does the caller see? See
[0064b](implementation/0064b-recurring-tasks.md).

## Escaping for the terminal

Text a person typed can contain characters that a terminal interprets: an
escape sequence such as `\x1b[2J` clears the screen, and U+202E
(right-to-left override) makes `gnp.exe` display as `exe.png`. The feedback
API refuses control characters, but it accepts bidirectional marks, which are
ordinary Unicode. `list_feedback` therefore prints each message with
`json.dumps(..., ensure_ascii=True)`, so every non-ASCII character appears as a
`\uXXXX` escape. Run
`tests/test_feedback.py::test_list_command_prints_ascii_json_lines`, then in a
scratch copy change `ensure_ascii=True` to `False` and rerun it. Which assertion
fails, and what would the operator have seen? Why is escaping at the output
better than refusing every bidirectional character at input? See
[0065](implementation/0065-pilot-feedback.md).

## Make the unfinished set explicit

Before 0066, Today, Due tasks, reminders, and checklist writes used the keys of
`TASK_TRANSITIONS` as "tasks that still need doing", because only unfinished
statuses had moves. In a scratch copy, add `"completed": ("open",)` to
`TASK_TRANSITIONS` but leave `list_due_page` using `tuple(TASK_TRANSITIONS)`,
then run
`tests/test_task_reopen.py::test_finished_tasks_leave_unfinished_lists_until_reopened`.
Which assertion fails, and what would a pilot user see? Explain why a named
`UNFINISHED_TASK_STATUSES` constant is safer than deriving one meaning from a
table built for another. Then read `WorkService.change_status`: why does
reopening a task whose next occurrence exists clear its repeat rule instead of
keeping it? See [0066](implementation/0066-reopen-finished-tasks.md).

## Half-open windows across daylight saving

A local week is not always 7 × 24 hours. In New York the week of Sunday
2030-11-03 lasts 7 days and 1 hour, because clocks fall back that night. In a
browser console with the time zone set to `America/New_York`, compare
`new Date(2030, 10, 3 + 7)` with
`new Date(new Date(2030, 10, 3).getTime() + 7 * 24 * 3600 * 1000)`. Which is
local midnight, and which is 23:00 on Saturday? Then evaluate
`new Date("2026-11-30").getDate()` with the zone set to `America/Los_Angeles`:
why is it 29? Read `workspace-week.js` (`addDays`, `fromKey`) and explain why it
builds days from date parts and compares due dates as strings. Finally run
`tests/test_work_week.py::test_week_events_overlap_the_half_open_window`: why
does `starts_at < window_end AND ends_at > window_start` include an ongoing
event but exclude one that ends exactly at `window_start`? See
[0067](implementation/0067-week-agenda.md).

## Keyset paging over a nullable, mutable sort key

Sorted Work items continue from the last row's values, not its ID. Read
`_SORT_KEYS` and `list_sorted_work_page` in `work_service.py`. Why does the due
key start with `due_date IS NULL` instead of relying on PostgreSQL's
`NULLS LAST`, and why must the ORDER BY and the cursor condition use exactly
the same expressions? In a scratch copy, change the cursor condition to
compare only `COALESCE(due_date, DATE '9999-12-31')` and run
`tests/test_work_sorting.py::test_sorted_traversal_matches_the_order_rules_for_every_limit`:
which tasks are lost when a page ends on a task really due 9999-12-31? Then run
`test_key_changes_between_pages` and explain why moving a task before the
cursor hides it while moving one after the cursor repeats it, and how the
browser's repeated-row check turns the second case into a restart. Finally,
decode a `next_cursor` by hand: why is a forged cursor harmless? See
[0070](implementation/0070-tidy-work-items.md).

## Why Content-Length is not enough

`RequestBodyLimit` rejects a request whose `Content-Length` is over the
route's limit without reading it. Read
`tests/test_request_limits.py::test_understated_length_is_counted_and_stops_reading`:
the request declares 10 bytes and then sends more than the limit. In a scratch
copy of `request_limits.py`, make the middleware trust the declared length and
skip counting when it is under the limit, and rerun the file. Which tests fail,
and what would a chunked request (no `Content-Length` at all) have done to
memory? Then explain why the declared-length check still matters: run
`test_server_rejects_declared_length_without_100_continue` and say what the
client never had to send. Finally, take the 2,000-character note limit and
work out why the notes route needs 32 KiB rather than 2 KiB. See
[0069](implementation/0069-request-body-limits.md).

## Grounding a model's answer

A model reads untrusted text, so a hostile paste can steer what it returns.
FlowPilot does not try to detect "bad" answers; it accepts only what the text
itself supports. Read `postprocess` in `ai_suggestions.py`, then run
`python -m flowpilot_api.eval_suggestions --client fake --check`. In a scratch
copy of `evals/task_suggestions_v1.jsonl`, change case `injection-3`'s title to
"Read the onboarding guide" and rerun: why does it now pass grounding? Then put
the URL back and make `_invented_detail` return `False`: which case fails, and
what would a pilot user have been offered? Then remove `_canonical`'s NFKC step
and run `tests/test_ai_suggestions_unit.py`: which look-alike titles get
through, and why must the text and the title be normalized the same way? Finally explain why
the reservation in `_reserve` uses the worst-case cost instead of the expected
one, and why a lost response must be retried with the same `request_id`. See
[0068](implementation/0068-ai-task-suggestions.md).

## Custom properties and the device's color scheme

A custom property such as `--fp-surface` is a variable the browser resolves
when it computes styles, so one media query can swap a whole palette. Open
`workspace.css` and find the two token blocks. In Chromium DevTools, open the
Rendering panel and switch **Emulate CSS media feature prefers-color-scheme**
between light and dark: which computed values change on a `section`, and why
does no rule outside the token blocks need to change? Then compute a contrast
ratio by hand: convert `#a9bfb5` (dark muted text) and `#1a2622` (dark
surface) to relative luminance (linearize each sRGB channel, then
0.2126 R + 0.7152 G + 0.0722 B) and take (L1 + 0.05) / (L2 + 0.05). Check
your answer against `tests/test_dark_mode.py`. In a scratch copy, change
`--fp-muted` in the dark block to `#5f7369` and rerun the file: which pairs
fail, and which WCAG threshold applies to each? Finally, remove
`color-scheme: light dark` and the meta tag and look at a text box and a
scrollbar in dark mode: what does `color-scheme` tell the browser about its
own native controls? See [0072](implementation/0072-dark-mode.md).

## Lost updates and the atomic upsert

Under PostgreSQL's default READ COMMITTED isolation, "read the count, compare,
then write" is a race: two requests can both read 119 before either writes,
and both are admitted past a limit of 120. Open `write_limits.py` and read
`_ADMIT_SQL`. In a scratch Python session against the test database, write a
read-then-write version (`SELECT minute_writes`, compare with 5 in Python,
then `UPDATE … SET minute_writes = :new`) and run it from 12 threads behind a
`threading.Barrier`, as `test_parallel_writes_never_pass_the_limit` does: how
many are admitted, and what count is stored? Then run the same race against
`WriteLimiter.admit`: why can `INSERT … ON CONFLICT DO UPDATE` never admit a
sixth, even when no row exists yet? (Hint: what does a second inserter wait
on, and which row version does it see when it continues?) Finally, explain
why the limiter commits its own transaction instead of joining the route's,
and what a fixed window allows across a minute boundary. See
[0077](implementation/0077-write-rate-limits.md).

## Cross-browser smoke tests

Run the workspace smoke test in Chromium and then Firefox or WebKit using
[0075](implementation/0075-browser-engine-smoke.md). Trace where pytest
selects the engine and where each case starts the same synthetic identity
provider. Change the expected dark background in a scratch copy. Which
assertion fails, and which parts of the sign-in and task workflow still run?
Explain what this small test can establish about an engine and what remains
for Safari, real phones, and assistive technology.

## Measuring usage between billing snapshots

In [0080](implementation/0080-pilot-measurements.md), calculate each service's
seven-day change before combining the totals. Try another pair with an app
charge of $0.21 followed by $0.03 and a new billing period at the second
reading. What evidence would you need to measure that week, and why does
subtracting these two numbers give the wrong result?

## Authorizing a fixed style with CSP

With [0081](implementation/0081-mobile-sign-in-targets.md) open, find the
style block in a synthetic sign-in response. Hash the exact text inside
the block and Base64-encode the SHA-256 digest. Compare it with the response
policy. In a scratch copy, change one space in the HTML style block while
leaving the policy alone. Which browser check reports the mismatch?

## Reading a CI job's time budget

Use the step times in [0082](implementation/0082-browser-ci-time-budget.md)
to estimate the full Chromium job when installation is slow. Include setup,
the browser tests and the preview. Which part of the job received the
`cancelled` status, and which step used most of the time?

## Merge drivers for append-only logs

Read `.gitattributes` and [0083](implementation/0083-merge-friendly-docs.md).
In a scratch repository, add `notes.md merge=union` and commit a file with a
heading. On two branches, add a different bullet under that heading, then
rebase one onto the other. What does git keep, and what does it drop? Now edit
the same existing line differently on both branches and rebase again: why is
the result wrong for a file like `PORTFOLIO.md`, and which review step catches
it?

## Responsive grids that never overflow

Open `workspace.css` and find `.filter-grid`. `repeat(auto-fill,
minmax(min(100%, 8.5rem), 1fr))` asks for as many columns as fit, each at
least 8.5rem wide. In Chromium DevTools' device toolbar, set the width to 360
px, then 414 px, then 1280 px: how many filter columns do you get at each, and
why? Now select the 100-character project in **Project filter** and, in a
scratch copy, delete `.filter-grid > div { min-width: 0; }`. What happens to
the page width, and why does a grid item's default `min-width: auto` let long
content push it wider? Finally, replace `min(100%, 8.5rem)` with `8.5rem` and
narrow the window below 8.5rem of content width: which value stops the
overflow? Check your answers against
`tests/test_workspace_layout_browser.py`. See
[0079](implementation/0079-workspace-ux-polish.md).

## Who may see an audit event

Read [0085](implementation/0085-private-evidence-history.md) and
`VISIBLE_HISTORY_SQL` in `work_service.py`. Why does the event record its
link's visibility when it is written instead of looking up the link when
history is read? Name two things that delete links. Old events have NULL:
why does the rule treat NULL as private, and what does that cost? Finally,
explain why a version number is information: what could another member learn
from a task that goes from version 1 to version 3 when they only saw one
event?

## Existence checks and fail-open hints

Read [0087](implementation/0087-hide-empty-blocked-shortcut.md) and
`loadBlockedShortcut()` in `workspace.js`. Why does the check ask for
`limit=1` instead of a count? Open DevTools, block one task, and watch the
requests when you open Today. Then fail the check with a 503 (DevTools: block
the request URL): the button still appears. Explain why failing open is right
for a navigation hint but would be wrong for an authorization decision, and
where FlowPilot still enforces authorization for that list.

## Waiting for a readiness signal, not a landmark

Read [0088](implementation/0088-first-run-name-focus.md). Trace
`#refresh-workspaces` through `loadWorkspaces()` (where it is shown) and
`syncWorkControls()` (where it is disabled) in `workspace.js`. Explain why
"visible and enabled" means a list load has finished, while the "Workspaces"
heading and the status text do not. Then explain why writing `input.value`
while someone has the box focused can append their typing to it, and why
Playwright's `fill` (focus, select, then insert) hit the same race.

## Browser storage versus server state

Read [0089](implementation/0089-persistent-reminder-choices.md). In DevTools,
open Application > Local Storage and find the `flowpilot.reminders.v1.` entry.
Dismiss a reminder, reload, and explain why it stays hidden. Change `enabled` to
`"yes"` and reload: why is that ignored? Open two tabs and explain why the
`storage` event fires only in the tab that did not write. Finally, argue when
syncing these choices on the server would be worth a migration, and what the
server would then have to export, erase and audit.

## One task, two reminders

Read [0090](implementation/0090-advance-task-reminders.md). A task due Friday
with *From 2 days before* has two occurrence keys: `task:<id>:<Friday>:before`
and `task:<id>:<Friday>`. Explain why the first stops mattering at Friday's
local midnight while the second lasts through Friday, and what a user would see
if both used one key. Then explain why the day difference is computed from
`Date.UTC(year, month - 1, day)` parts instead of `new Date("2026-11-30")`
(see the time-zone pitfall above), and why the label is formatted with
`timeZone: "UTC"`.

## Filtering before or after the page is cut

Read [0105a](implementation/0105a-unfinished-by-default.md). Work items asks
the server for 20 rows after a keyset cursor. Suppose the browser asked for
every status and then hid the completed rows itself. Work out what a person
would see if 18 of the first 20 rows were completed, and why **Load more**
could then show an empty page. Then explain why adding `status NOT IN
('completed', 'canceled')` to the SQL, before `LIMIT`, avoids both problems, and
why the cursor must remember which filter it was made under.

## Stored state is input

Read [0105b](implementation/0105b-remember-where-i-was.md). Anyone with access
to the browser, or a bug in another version of the page, can change
`flowpilot.place.v1.<id>`. List what could go wrong if the page trusted it:
select a workspace ID that is not in the list, reopen on **Your data**, or set
a `<select>` to a value it does not offer. Then explain why the page checks the
workspace against the list it just fetched instead of asking the server for
the stored ID, and why a `storage` event from another tab's sign-out stops this
page from writing the entry back.

## Two copies kept honest by a test

Read [0107a](implementation/0107a-help-and-welcome.md). The friend guide exists
twice: Markdown in `docs/` and HTML in the app. Rename **Download my data** to
**Export my data** in the HTML only, and say which assertion in
`tests/test_help_page.py` fails and why. Then explain why the test compares the
labels in both directions, and what a one-direction check would miss. Finally,
open Help from FlowPilot and run `window.opener` in the new tab's console:
explain what `rel="noopener"` prevents.

## When not to use a live region

Read [0107b](implementation/0107b-first-run-guidance.md). List every path that
calls `invitations.show()` (page load, **Refresh workspaces**, creating a
workspace, accepting an invitation). Explain what a screen-reader user would
hear on each if `#invitation-notice` had `role="status"`, and why
`#invitation-status`, which reports loading and errors after an action the
person took, still is one.

## Why OAuth returns land on a button

Read [0111](implementation/0111-gmail-connect.md). Suppose `GET
/api/v2/connections/gmail/callback` exchanged the code itself. Describe how an
attacker who starts their own Gmail consent flow could make your FlowPilot
account hold their mailbox, and what they would learn when you later import
"your" email. Then explain which of these stops the attack in the real design:
the static page, the `Origin` check, the Strict session cookie, or the session
digest stored at start, and what each one adds alone. Finally, change the
page's `Referrer-Policy` to `no-referrer` and say what Chromium sends as
`Origin` on the form post, and why `strict-origin` still keeps the code private.

## What a tombstone remembers

Read [0113](implementation/0113-gmail-import.md). Suppose the ledger row were
deleted together with its source. Describe what the person would see after
deleting an imported email and choosing **Import labelled emails** again. Then
explain why `ON DELETE SET NULL` on the ledger handles every way a source can be
deleted, without changing the erasure triggers. Finally, find the step that
re-checks the connection before storing, and describe what could be saved, and
for whom, if a person disconnected while Gmail was still answering and that check
were missing.

## One column that keeps two providers apart

Read [0116](implementation/0116-shared-connections.md). In `provider_connections.py`,
remove `AND provider=:provider` from the update in `start` and predict which test
fails. Put it back, then do the same for the update in `consume`, and explain why
most connection tests still pass. Finally, find what stops a Calendar token from being
opened as a Gmail token even if a row's `provider` were changed by hand.

## A version number that says who changed it last

Read [0117](implementation/0117-calendar-import.md). In `calendar_import.py`, remove the
comparison of `current.version` with `row["work_version"]` in `_refresh`, and predict
which lines of `test_edited_shared_canceled_and_deleted_events_are_left_alone` fail
before running it. Then describe what a person would see if "not found" canceled an
event and they connected a second Google account. Finally, explain why the importer
locks the event before its ledger row, and which other action takes those locks in the
same order.

## Changing a key while two releases are running

Read [0115](implementation/0115-key-rotation.md). Write down which keys the old and the
new container have during each of the three deployments, and mark who can open a token
sealed by the other. Then skip the first deployment and find the moment an import would
fail. Finally, add `version=version+1` to the update in `_reseal`, predict which case of
`test_an_import_running_across_a_reseal_still_stores_and_can_expire` fails first, and
explain why.

## One source, several answers

Read [0114](implementation/0114-email-suggestions.md). In `delete_source_rows`, replace
the list of locked proposals with the earlier `.scalar_one_or_none()` and predict which
tests in `tests/test_ai_email_suggestions.py` fail, and with what error. Then remove the
`FOR NO KEY UPDATE` lock in `recheck` and run
`test_two_requests_at_once_keep_one_set`: explain what the second request does now, and
which database constraint still prevents duplicate rows. Finally, write an email in
which the sender promises one thing and asks for another, and say what each of the two
prompts should return.

## Deleting someone's data from places you cannot delete

Read [0118](implementation/0118-slack-import.md). In `forget_messages`, remove the
`UPDATE` and predict which assertion of `test_disconnecting_deletes_the_slack_messages`
fails. Explain why the source cannot simply be deleted there, and what another member
sees on the task before and after. Then describe how FlowPilot learns that someone
removed the app in Slack, and what would happen if nobody ran `purge_expired` for a
month.

## Design tokens and the cascade

Read [0109a](implementation/0109a-design-foundation.md) and
`web/workspace.css`. Change `--fp-button-bg` in the dark block only and
predict which buttons change in each color scheme. Then explain why
`#workspace-views [aria-pressed="true"] .icon` needs the ID in its selector
(compare its specificity with `#show-work .icon`), and what a browser without
`:has()` shows at 1280 px.

## Visually hidden is not aria-hidden

Read [0109b](implementation/0109b-work-cards.md). In DevTools, compare a work
card's `.chips` `textContent` and `innerText`. Then set one `.visually-hidden`
separator to `display: none` and inspect the accessible text again. Explain why
the separators are clipped instead of hidden, and why the checklist
`<progress>` gets `aria-hidden="true"`.

## Preserving disclosure state

Open Task details in [0110d](implementation/0110d-sand-workspace.md) and
complete a checklist step. Compare replacing the contents of a chip group
with replacing the entire details element. Which one preserves the open
state, and why?

## Nested disclosures and focus

In the [compact list](implementation/0110e-compact-work-list.md), open a
sharing review, collapse the whole item and close the review. Which
summary gets focus? Repeat with just More actions collapsed. Explain
why the nearest closed ancestor alone cannot always restore focus.

## Filtering an ordered page

In [the mint workspace](implementation/0110f-mint-workspace.md), create
20 tasks due this week and a later one. Explain why Due soon requests
21 rows and uses the last displayed task as its cursor when a 21st task
is inside the date window.

## Combining a palette with the device theme

In [0110g](implementation/0110g-workspace-palettes.md), choose Coastal blue
and inspect the header color token in DevTools. Switch the device theme
without reloading. Explain how the root palette selector and the media
query combine, and what happens when the saved option ID is unknown.

## 0110h Calendar boundaries

Pick a week containing a daylight saving change. Compare the two local
midnights a week apart in UTC. Why would adding 168 hours miss or repeat
part of a day? Trace the answer in the [calendar note](implementation/0110h-workspace-calendar.md).

## Letting a machine start one job and nothing else

Read [0120](implementation/0120-scheduled-cleanup.md). In `maintenance_routes.py`, replace
the advisory lock with `True` and predict which test in `tests/test_maintenance.py` fails.
Then return 200 for a partial result and say who would notice, and when. Finally, list what
someone could do with a leaked cleanup key, and compare that with a leaked database address.

## Approving an exact action, and doing it once

Read [0121a](implementation/0121a-gmail-reply-drafts.md). Remove `version` from
`payload_hash` and describe an edit that an old approval would then still cover. Next, in
`save`, skip the check for an earlier draft and predict which test in
`tests/test_gmail_drafts.py` fails. Finally, explain why Gmail answering 500 makes the
reply "uncertain" while answering 400 makes it "failed".

## Writing only if nothing changed

Read [0121b](implementation/0121b-ai-reply-drafts.md). The model call happens between two
transactions. In `apply_ai_body`, drop the version check and predict which test in
`tests/test_ai_reply_draft.py` fails, and what the person would lose. Then explain why the
reply is not simply kept locked during the call. Finally, find the line in the tool schema
that keeps the model from choosing who the reply goes to.

## Measuring without collecting more

Read [0123](implementation/0123-ai-quality-report.md). In `ai_quality.py`, remove the
`EXISTS (SELECT 1 FROM ai_usage ...)` line from the suggestion query and write a source by
hand whose reference looks like an AI one; predict which test fails. Then explain why the
request id is compared as text rather than cast to `uuid`. Finally, say why the report shows
the monthly budget but not how much of it is left.

## Unknown is not zero

Read [0123b](implementation/0123b-skipped-suggestion-counts.md). Insert an `ai_usage` row
with `outcome='proposed'` and `proposed=0`, and name the CHECK that refuses it. Then change
`_CANDIDATES` in `ai_quality.py` to treat NULL counts as zero and work out what happens to
the duplicate rate in the weeks after this release.

## One task list at two widths

Read [0125](implementation/0125-workspace-shell.md). Open a project on a
wide screen, then inspect a task. Why can the metadata move below its title
even though the window width stayed constant? Find the container query in
workspace.css and compare keyboard focus before and after pressing Escape.

## Approve what you saw

Read [0127](implementation/0127-reply-page.md). In `workspace-reply.js`, make Approve read
the reply again just before sending, and use that version. Which test in
`tests/test_reply_browser.py` fails, and what did the person approve? Then remove the line
in `setView` that drops a decided save's request ID. Which test fails, and why does the
server answer 200 to the next save but create nothing?

## Late answers

Read [0128](implementation/0128-ai-quality-view.md). In `workspace-quality.js`, remove the
`version !== generation` checks from `load()` and predict which tests in
`tests/test_ai_quality_browser.py` fail. Then explain why a null rate must not be shown as 0%.

## Cold start versus warm

Read [0124](implementation/0124-railway-measurement.md). Run `measure_railway` with
`--samples 4` twice, a minute apart, and compare the first sample of each run. Explain
why the 0080 stopwatch reported 2.4 and 2.9 s for a "warm" check whose requests take 0.2 s, and why the
median, not the mean, is used for the later samples.

## A fixed panel inside a moving row

Read [0135](implementation/0135-strip-board.md). In `workspace.css`, change the rule that
slides late strips from `margin-inline` to `transform: translateX(...)`, open a late task on
Today and see where its details panel goes. Then look up "containing block" for
`position: fixed` and explain it.

## A style allowed by its hash

Read [0139](implementation/0139-sign-in-pages.md). Open `/api/v2/login`, and in the browser's
console add a `<style>` element with `h1 { color: red }`. Read the message, then explain why
the page's own style is applied and yours is not. What would `'unsafe-inline'` have allowed?

## Change one thing at a time

Read [0132](implementation/0132-firefox-crash-in-ci.md). Both CI crashes had both the new
page and the new test wait. In the table, find the two rows that separate them, and say what
each one proves: that the page is not needed for the crash, or that it is not enough.

## Compare clocks, not zone names

Read [0138](implementation/0138-event-times.md). In a browser console, format
`2026-07-01T17:00:00Z` and `2026-12-21T18:00:00Z` with `timeZone` set to
`America/Los_Angeles` and then `America/Phoenix`. Explain why comparing the zone names would
give the wrong answer for one of them. Then format `2026-11-01T08:30:00Z` and
`2026-11-01T09:30:00Z` in Los Angeles, and say why the page adds "PDT" or "PST" that day.

## A route that starts too late

Read [0148](implementation/0148-browser-test-races.md). In `tests/browser_routing.py`, comment
out the `context.route` line and run
`test_a_new_route_catches_the_next_request_of_a_busy_page`. Say who sent the 401 and why the
test's 503 did not arrive. Then explain why a longer timeout could not make this test pass.

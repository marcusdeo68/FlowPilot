# API contracts — foundation increment

Legacy local demo base path: `/api/v1`. All responses are JSON. IDs are UUIDs and timestamps are UTC ISO 8601 strings. This API remains unauthenticated and synthetic-only. The separate workspace API is described below.

## Operations

| Method and path | Purpose | Expected results |
|---|---|---|
| `GET /healthz` | Process liveness | `200 {"status":"ok"}` |
| `GET /api/v1/focus?day=YYYY-MM-DD` | Local dashboard snapshot: 50 recent rows plus the whole-database nonterminal due count for that day | 200; invalid/missing day 422 |
| `GET /readyz` | Database readiness | `200` when the local DB is reachable; otherwise `503` |
| `POST /api/v1/commitments` | Create a manually entered candidate | `201`, initial state `detected` |
| `GET /api/v1/commitments?status=&limit=` | List latest records, optionally by state | `200`, maximum 100 items |
| `GET /api/v1/commitments/{id}` | Read one record | `200` or `404` |
| `POST /api/v1/commitments/{id}/transitions` | Apply an allowed state transition | `200`, `404`, or `409` for invalid/stale change |
| `GET /api/v1/commitments/{id}/events` | Read the lifecycle event history | `200` or `404` |

## Create body

```json
{
  "title": "Confirm the event room",
  "details": "Check availability for the recruiting event",
  "owner_name": "Jordan Lee",
  "due_date": "2026-11-20",
  "evidence_excerpt": "I will confirm the room by Friday."
}
```

Only `title` is required. Unknown properties are rejected. Text fields have length limits and are trimmed. Data entered in this local foundation is user-provided and may still be sensitive; use synthetic examples.

## Transition body

```json
{
  "target_status": "confirmed",
  "expected_version": 1,
  "reason": "Organizer reviewed the evidence"
}
```

Allowed transitions are documented in `docs/ROADMAP.md` and enforced by server-side domain rules. A stale `expected_version` or an illegal transition returns `409 Conflict`; clients should fetch the current record before retrying. This API does not represent an external action approval.

## Separate workspace API (increment 0007)

Factory: `flowpilot_api.workspace_api:create_workspace_app`. This factory mounts
no legacy `/api/v1` endpoints or dashboard. Configuration and accepted token profile
are in [implementation 0007](implementation/0007-verified-workspace-api.md).
The optional browser sign-in adapter appears below. The Railway pilot uses
Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)). Increment 0008 adds API workspace onboarding and membership
administration using the same verified tokens.

All resource endpoints require a verified bearer access token or an enabled
browser session (0012), plus `flowpilot:read`;
writes additionally require `flowpilot:write`. Stored membership/role and object
visibility determine actual access. The path workspace UUID is a selector, not
authorization. Unknown JSON fields are rejected.

Every request body is limited by route, for every method, before
authentication ([0069](implementation/0069-request-body-limits.md)):

| Route | Body limit |
| --- | --- |
| `POST /api/v2/workspaces/{workspace_id}/work` | 65,536 bytes |
| `PATCH /api/v2/workspaces/{workspace_id}/work/{work_id}/task-details` | 65,536 bytes |
| `POST /api/v2/workspaces/{workspace_id}/work-events` | 65,536 bytes |
| `PATCH /api/v2/workspaces/{workspace_id}/work/{work_id}/event-details` | 65,536 bytes |
| `POST /api/v2/workspaces/{workspace_id}/sources` | 49,152 bytes |
| `POST /api/v2/workspaces/{workspace_id}/notes` | 32,768 bytes |
| `PATCH /api/v2/workspaces/{workspace_id}/notes/{note_id}` | 32,768 bytes |
| `POST /api/v2/feedback` | 32,768 bytes |
| `POST /api/v2/workspaces/{workspace_id}/ai/task-suggestions` | 32,768 bytes |
| Any other method and path | 16,384 bytes |

A larger body gets `413` with `{"detail": "Request body is too large"}` and
`Connection: close`. A declared `Content-Length` over the limit is answered
without reading the body or sending `100 Continue`; a chunked or understated
body is cut off when it crosses the limit. A wrong host or missing HTTPS
header is still answered first (404 or 400). Sign-in completion keeps its own
400 page from 8,193 to 16,384 bytes.

Every route that needs the write scope, and `POST /api/v2/session`, also
counts one change for the signed-in account
([0077](implementation/0077-write-rate-limits.md)): 120 a minute and 2,000 a
day by default. Over either limit, the request gets `429` with
`{"detail": "Too many changes in a short time. Wait a moment and try again."}`
and an integer `Retry-After` from 1 to 86400, before the route runs. If the
limit cannot be checked, it gets `503` with
`{"detail": "Changes are temporarily unavailable"}`. Reads, the read-only
searches, `GET` and `DELETE /api/v2/session`, and sign-in are not counted.

Base: `/api/v2/workspaces/{workspace_id}`.

| Method and suffix | Purpose |
| --- | --- |
| `GET /work?limit=50` | Authorized private/shared work, maximum 100 |
| `POST /work` | Create a typed item in its initial state; defaults private |
| `GET /work/{id}` | Authorized work record |
| `POST /work/{id}/transitions` | Explicit target and expected version |
| `POST /work/{id}/share` | Creator explicitly shares work at expected version |
| `POST /work/{id}/delete` | `{"expected_version":4}`. Permanently deletes the creator's canceled private task or event with its checklist, evidence links and history; returns 204. Another person's private item is 404, someone else's shared item 403; an unfinished, shared, stale or commitment item is 409. Sources stay, and an accepted suggestion keeps its state with `work_id` null. See [increment 0092](implementation/0092-delete-canceled-work.md). |
| `POST /sources` | Store an immutable bounded synthetic/manual source |
| `GET /sources/{id}` | Read source as its owner; shared evidence is separate |
| `POST /sources/{id}/delete` | No body. Permanently deletes the caller's own source with its task suggestion and that suggestion's history; returns 204. Another member's source is 404; a source any task uses as evidence, or one whose suggestion appeared meanwhile, is 409. See [increment 0095](implementation/0095-delete-inbox-sources.md). |
| `POST /work/{id}/evidence` | Source owner links evidence with explicit visibility/version |
| `GET /work/{id}/evidence` | Project only evidence authorized for this viewer |
| `GET /work/{id}/history` | Authorized append-only work audit history |

Example create body:

```json
{"item":{"kind":"task","title":"Review synthetic plan"},"visibility":"private"}
```

The task creator can replace task details with
`PATCH /api/v2/workspaces/{workspace_id}/work/{work_id}/task-details`. Send
`{"expected_version":1,"details":{"title":"Confirm venue","description":null,"due_date":"2026-12-04"}}`.
All three detail keys are required. Use null to clear description or due date.
The endpoint requires active write membership and the existing API write scopes.
It returns the updated stored work or 409 for a stale version. See
[increment 0018](implementation/0018-manual-task-editing.md).

A transition body is `{"target":"active","expected_version":1}`. Task moves:
open to active or canceled; active to completed, blocked, or canceled; blocked
to active or canceled; and completed or canceled to open (reopen, from
[0066](implementation/0066-reopen-finished-tasks.md)). Any other task move,
including open to completed, returns 409. A scheduled event can only be
canceled; commitments keep their own state rules. Sharing uses
`{"expected_version":1}`. Linking evidence uses `source_id`, `visibility`
(`private`, `summary_shared`, or `excerpt_shared`), and `expected_version`.
Writes return the resulting record and incremented version, except that a
private evidence link leaves the version unchanged, and history shows its
`evidence_linked` event only to the linker
([0085](implementation/0085-private-evidence-history.md)). Source creation returns
its ID. Creates return 201; successful reads/changes return 200. Authentication
failure returns 401, denied capabilities 403, absent/inaccessible objects 404,
conflicting/stale/illegal changes 409, invalid input 422, and identity/readiness
dependency failure 503. Error responses do not return SQL values or token contents.

Public `/healthz` checks process liveness; `/readyz` checks the PostgreSQL revision.
Neither grants access to resources. These operations do not approve or execute any
email, calendar, or provider side effect.

### Task checklists

Stored work includes `checklist_total` and `checklist_done`. Steps live under
`/api/v2/workspaces/{workspace_id}/work/{work_id}/checklist`:

| Operation | Body | Who |
| --- | --- | --- |
| `GET` | none | anyone who can read the task |
| `POST` (201) | `{"expected_version":1,"text":"Book train"}` | the task creator |
| `PATCH /{step_id}` | `{"expected_version":2,"text":"Book the train"}` | the task creator |
| `POST /{step_id}/check` | `{"expected_version":3,"done":true}` | an owner or member who can see the task |
| `POST /{step_id}/delete` | `{"expected_version":4}` | the task creator |

Every response is `{"task": <stored work>, "steps": [{"id","text","done"}]}`
with steps in order. Text is trimmed and must be 1–200 characters on one line,
with no control characters. A write that changes nothing returns the current
version. Errors: 403 for a missing capability, 404 for an absent or
inaccessible task or a step not on this task, 409 for a stale version, a
completed or canceled task, or a 51st step, and 422 for an invalid body. The
share preview adds `checklist`, the step texts in order. See
[0064a](implementation/0064a-task-checklists.md).

### Recurring tasks

Stored work includes `repeat`: null, or `{"unit":"daily"|"weekly"|"monthly","interval":1}`
with `interval` an integer from 1 to 99 (default 1). Set it with `"repeat"` on
`POST /work` or in the `task-details` `details`. Omitting `repeat` in an edit
keeps the rule; `null` stops it. A rule needs a task with a due date: setting
one without a due date, or clearing the due date while a rule is set, returns
422 `A repeating task needs a due date`. Only the creator can change it. Setting
or changing a rule on a completed or canceled task returns 409; stopping it is
always allowed.

The transition response adds `next_occurrence`. It is null unless the change
completed a repeating task and the next date is on or before 9999-12-31; then it
is the new open task, created in the same transaction. The next due date is one
step from the completed task's due date (monthly keeps the original day of the
month, clamped to the month's end). It copies the title, description, priority,
project, visibility, creator, owner, rule, and checklist steps (unchecked), but
not evidence. A repeated or racing completion returns 409 and never creates a
second occurrence. The share preview's `item.repeat` shows the rule. See
[0064b](implementation/0064b-recurring-tasks.md).

Reopening (`"target":"open"`) a completed task whose next occurrence already
exists also clears its `repeat` in the same version and appends
`details_changed`; the next occurrence keeps the rule, so completing the
reopened task again returns `next_occurrence: null`. A reopened canceled task
has no next occurrence and keeps its rule. On a task whose next occurrence
exists, setting a new or changed rule returns 409 `This task already created
its next occurrence. Change the repeat rule on that task.`; `repeat: null` and
other edits still work. See [0066](implementation/0066-reopen-finished-tasks.md).

## Workspace onboarding and administration (increment 0008)

| Method and path | Contract |
| --- | --- |
| `GET /api/v2/me` | Own internal user ID and `display_name` (`null` until set); 404 before onboarding |
| `PUT /api/v2/me/name` (0140) | `{ "name": "Ana" }`, or `null` to clear it. Write scope; Origin and CSRF for cookies. Changes only the caller's own name and returns the profile. 404 before onboarding; 422 with fixed text that never repeats the input |
| `GET /api/v2/workspaces?limit=50` | Caller's active workspaces only; empty for a new identity |
| `POST /api/v2/workspaces` | `{ "name": "Synthetic team" }`; atomically registers verified identity if needed, creates workspace/owner and audit; 201 |
| `GET /api/v2/workspaces/{id}/people?limit=100` (0140) | Any active member, observers included. `user_id` and `display_name` of active members only; no roles. The only read of other people's names |
| `GET /api/v2/workspaces/{id}/members?limit=50` | Owner-only active/inactive members with versions |
| `POST /api/v2/workspaces/{id}/members` | `{ "user_id": "UUID", "role": "member" }`; owner grants already registered same-issuer user membership; 201 |
| `PATCH /api/v2/workspaces/{id}/members/{user_id}` | Explicit `role`, strict boolean `active`, and positive integer `expected_version`; owner-only |
| `GET /api/v2/workspaces/{id}/membership-history?limit=50` | Owner-only attributed permission history |

Read/write scopes follow the rules above. The create-workspace caller cannot choose
an owner identity or self-assert a role in JSON. A role change, removal, or reactivation
requires the current membership version. Stale/duplicate/no-op changes and last-owner
removal/demotion return 409; unknown targets return 404 and denied administration
returns 403. Lists cap at 100; full pagination remains future work.

An inactive member is denied subsequent work/source requests even if their bearer
token has not expired. Their private source ownership is not transferred. An owner
must explicitly grant another active owner before leaving. This is manual membership
granting, not a delivered email invitation or an invitation acceptance workflow.
Workspace creation is not idempotent: do not retry automatically after an ambiguous
timeout. See [implementation 0008](implementation/0008-workspace-onboarding.md).

## Your data (increment 0062a)

| Endpoint | Contract |
| --- | --- |
| `GET /api/v2/workspaces/{id}/my-data` | Read scope, active member. Role, `membership_version`, `can_leave`, and `will_delete`/`will_keep` counts |
| `GET /api/v2/workspaces/{id}/export` | Read scope. A cookie request needs `X-CSRF-Token` (401 otherwise). JSON attachment, `no-store`; 413 over the row caps; 409 if the snapshot conflicts |
| `POST /api/v2/workspaces/{id}/leave` | Write scope plus Origin and CSRF for cookies. Body `{expected_version}`. 409 if stale or last owner; 403 if not an active member. Returns deleted counts |
| `POST /api/v2/workspaces/{id}/delete` (0062b) | Write scope plus Origin and CSRF for cookies; active owner, no other active member. 422 for an invalid body. Body `{expected_version, confirm_name}`. 204 on success; 409 if stale, the name does not match, or others are active; 403 if not an active owner |

`my-data` also returns `can_delete`. Owners cannot reactivate a member who left (409). See [0062a](implementation/0062a-export-and-leave.md).

The export's `account` includes the caller's own `display_name`, never anyone else's (0140).

The export also has `feedback`: the caller's own pilot feedback (`id`,
`category`, `screen`, `message`, `created_at`), oldest first, in every
workspace's export. `format_version` stays 1.

## Pilot feedback (0065)

Feedback belongs to the signed-in account, not a workspace. There is no
operator route: the operator reads it with `python -m flowpilot_api.list_feedback`.

| Endpoint | Contract |
| --- | --- |
| `GET /api/v2/feedback` | Read scope. A cookie request needs `X-CSRF-Token` (401 otherwise). `{items}`: own messages, newest first, at most 50; `[]` before any profile exists |
| `POST /api/v2/feedback` | Write scope plus Origin and CSRF for cookies. Body `{category, message, screen?}`: `category` is `bug`, `idea`, or `other` (default); `message` is 1–2,000 code points with text after trimming, and no control characters other than tab, line feed, and carriage return; `screen` is `start`, `today`, `work`, `inbox`, `notes`, `access`, or `data`. Unknown fields are refused. Creates the caller's profile if needed. 201 with `{id, category, screen, message, created_at}` |
| `POST /api/v2/feedback/{id}/delete` | Write scope plus Origin and CSRF for cookies. Hard delete of the caller's own message; 204. 404 `Feedback not found` for a missing ID or another person's |

Errors: every invalid body or ID returns 422 `Invalid feedback request` without
echoing the input. More than 10 sends in a rolling 24 hours returns 429 `You can
send 10 messages a day; try again later.` with `Retry-After` in seconds (1 to
86400). Fifty stored messages return 409 `You have 50 saved messages; delete some
first.` A lock wait over 5 seconds returns 503 `Feedback is temporarily
unavailable`. See [0065](implementation/0065-pilot-feedback.md).

### AI task suggestions (increment 0068)

Off unless `FLOWPILOT_AI_SUGGESTIONS=1`. Consent belongs to the account;
suggestions are private sources with pending proposals in the caller's inbox.

| Endpoint | Contract |
| --- | --- |
| `GET /api/v2/ai/quality-report?days=30` | Read scope; a cookie request needs `X-CSRF-Token`. `days` 1 to 90 (else generic 422). The signed-in person's own counts and money only (0123): `window`, `requests.{notes,email,replies}` by outcome (plus `unsettled`), `candidates.{from_notes,from_email}` (0123b: `requests_counted`, `requests_unknown` for requests made before counts were stored, `candidates`, `proposed`, `duplicate`, `ungrounded`, `not_task`, and `duplicate_rate`, `ungrounded_rate`, `not_task_rate`, each `null` with no candidates), `suggestions.{from_notes,from_email}` (`created`, `accepted`, `dismissed`, `pending`, `edited_before_decision`, `median_seconds_to_decision`), `reply_drafts` (`ai_filled`, `edited_after_fill`, `approved_after_fill`, `saved_after_fill`), `cost` (micro-USD, `budget_is_shared: true`), `latency_ms` (`count`, `p50`, `p95`). Works with AI off. |
| `GET /api/v2/ai/settings` | Read scope. A cookie request needs `X-CSRF-Token` (401 otherwise). Off: `{"available": false}`. On: `{available: true, consented, disclosure_version, daily_limit, used_today, provider: "Anthropic", model}` |
| `PUT /api/v2/ai/consent` | Write scope plus Origin and CSRF for cookies. Body `{disclosure_version}` (strict integer). 204. A version other than the current one is 409. Off: 404 |
| `POST /api/v2/ai/consent/withdraw` | Write scope plus Origin and CSRF for cookies. 204, also when there was no consent. Off: 404 |
| `POST /api/v2/workspaces/{workspace_id}/ai/task-suggestions` | Owner or member, write scope plus Origin and CSRF for cookies. Body `{text, local_date, request_id}`: `text` 1–2,000 code points, not blank, no NUL or lone surrogates (stored trimmed); `local_date` `YYYY-MM-DD` within one day of the server's UTC date; `request_id` a client UUID. 200 `{proposed, skipped_duplicate, skipped_ungrounded, skipped_not_task, abstained}` |
| `POST /api/v2/workspaces/{workspace_id}/sources/{source_id}/ai/task-suggestions` | The same access, but for one email the caller imported (0114). Body `{local_date, request_id}`; the server reads the text itself. Same 200 body; the suggestions belong to that source |
| `GET /api/v2/workspaces/{workspace_id}/sources/{source_id}/task-proposals` | Read scope. Every suggestion of one of the caller's own sources, ordered by `candidate`: 0 is the single manual suggestion, 1–5 come from AI. Works while AI is off |

| Status | Meaning |
| --- | --- |
| 401 | No or invalid credentials, or a cookie settings read without CSRF |
| 403 | Observer, read-only session, non-member, or membership revoked during the call (nothing saved) |
| 404 | The feature is off, or the source is not an email the caller imported (also when it was deleted during the call; nothing saved) |
| 409 | Consent missing or for an older disclosure (`Turn on AI suggestions first`), the email already has AI suggestions (`This email already has AI suggestions`), or the `request_id` was already used (`This request was already sent`; no second model call). While the first call with that ID is still running, the detail is `This request is still running` with `Retry-After`: keep the ID and ask again |
| 422 | `Invalid AI suggestion request` for every invalid body, path ID, or local date; never echoes the text |
| 429 | 20 requests per person in the rolling 24 hours; `Retry-After` in seconds (1–86400) |
| 502 | The model's reply was unusable (truncated, refused, not exactly one tool call, schema failure) or the provider refused the request; nothing saved |
| 503 | With `Retry-After`: the monthly budget is used up, until the next UTC month. Without: provider timeout, rate limit, overload, server error or configuration error, or the reservation lock waited over 5 seconds |

### Gmail connection and import (increments 0111 and 0113)

Off unless `FLOWPILOT_GMAIL=1`; every route is then 404. A connection belongs to
the account. All routes except the read need a browser session; a bearer token
alone gets 401.

| Endpoint | Contract |
| --- | --- |
| `GET /api/v2/connections/gmail` | Read scope. A cookie request needs `X-CSRF-Token` (401 otherwise). `{available, connected, disclosure, disclosure_version}` plus, when connected, `{account_email, status, connected_at, last_import_at}`. `status` is `active` or `expired`; `last_import_at` is the last attempt |
| `POST …/start` | Write scope, Origin and CSRF. Body `{disclosure_version}` (strict integer). `{authorization_url}` and a short-lived cookie. A version other than the current one is 409 |
| `GET …/callback`, `POST …/complete` | The browser's return from Google: HTML pages, then a redirect to the workspace |
| `POST …/import` | Write scope, Origin and CSRF, owner or member of the workspace. Body `{workspace_id}`. 200 `{imported, skipped, more, label_found, stopped}`; `stopped` is null, `busy`, `unavailable` or `deadline`, and what was read before stopping is stored |
| `POST …/disconnect` | Write scope, Origin and CSRF. `{disconnected, revoked}`; imported sources stay |

Import answers 409 with a fixed `detail` when Gmail is not connected, its access
expired, the last attempt was less than 60 seconds ago, or the connection changed
during the import; 403 without write access to the workspace; and 503 when Gmail
or the database was unavailable before anything was stored.

### Google Calendar connection and import (increment 0117)

Off unless `FLOWPILOT_CALENDAR=1`. The routes under `/api/v2/connections/calendar` have
the same rules and errors as Gmail's, except:

- The read returns the calendar's title as `account_name`; `account_email` is null.
  (Gmail returns both fields too, with `account_name` null.)
- `POST …/import` returns `{added, updated, canceled, kept, elsewhere, deleted,
  skipped, more, stopped}`. `kept` counts events changed or shared in FlowPilot that
  differ from Google, `elsewhere` events already imported into another workspace,
  `deleted` events deleted from FlowPilot (they never return), and `skipped` kinds of
  entry FlowPilot does not import. `more` means another import would continue, except
  with over 1,000 events in the window, where the rest are never reached.

The [download](implementation/0062a-export-and-leave.md) has a `calendar` object with
`connections` and `imported_events`.

### Slack connection and import (increment 0118)

Off unless `FLOWPILOT_SLACK=1`. The routes under `/api/v2/connections/slack` have the same
rules and errors as Gmail's, except:

- `POST …/start` answers 409 while a connection is active: disconnect first.
- The read returns the Slack workspace's name as `account_name`; `account_email` is null.
- `POST …/import` returns `{imported, more, stopped}`. `more` means older reactions were
  not looked at yet.
- `POST …/disconnect`, and an import that finds the app removed in Slack (409, access
  expired), delete the imported messages. Sources used as evidence stay with their text
  replaced by `(removed)`.

The download has a `slack` object with `connections`, `events` and `imported_messages`.

### Reply drafts (increment 0121a)

Off unless Gmail and Gmail drafts are both on. `GET /api/v2/connections/gmaildraft` and
its start, callback, complete and disconnect routes work like Gmail's; it has no import.
Under `/api/v2/workspaces/{workspace_id}/sources/{source_id}/reply`, for the owner of an
imported email with write access (anyone else gets 404):

| Request | Body | Answer |
| --- | --- | --- |
| `GET` | | The reply |
| `POST` | | 201 with the reply; 409 if one exists, a connection is missing, the accounts differ or the email is gone; 422 without one reply address; 503 |
| `PUT` | `{version, body}` (at most 5,000 characters) | The reply; 409 if stale or being saved |
| `POST /approve` | `{version, payload_sha256}` | The reply, `approval_expires_at` set |
| `POST /save` | `{version, payload_sha256, request_id}` | `state` saved, failed or uncertain; 409 with `Retry-After` while running |
| `POST /verify` | | saved or failed; 409 with `Retry-After` if too early, or when there are too many drafts to check; 503 keeps it uncertain |
| `DELETE` | | 204; 409 with `Retry-After` while saving, or while uncertain during the two-minute wait |
| `POST /ai-draft` | `{version, request_id, local_date}` | The reply filled by the AI ([0121b](implementation/0121b-ai-reply-drafts.md)); 409 without the reply notice, if the reply has text, is stale or changed during the call, or the request ID was used; 409 if the AI found nothing to reply to; 429 and 503 as for AI suggestions; 502 if the answer could not be used. Needs `FLOWPILOT_AI_REPLIES=1` |

The reply notice: `GET /api/v2/ai/reply-settings` (with the notice text),
`PUT /api/v2/ai/reply-consent` with `{disclosure_version}` and
`POST /api/v2/ai/reply-consent/withdraw`.

The reply has `state`, `version`, `account_email`, `to`, `reply_to_differs`, `subject`,
`body`, `body_origin`, `payload_sha256`, `approval_expires_at`, `saved_at`, `threaded`
and `retry_after`. The download has a `gmail_drafts` object with `connections`, `events` (the
connection's), `replies`, `approvals` and `reply_events`.

### Scheduled cleanup (increment 0120)

`POST /api/v2/maintenance/cleanup` exists only when `FLOWPILOT_CLEANUP_KEY` is set. It
takes `Authorization: Bearer <key>` and no body, and ignores cookies and user tokens.

| Status | `result` | Meaning |
| --- | --- | --- |
| 200 | `finished` | Everything done |
| 424 | `partial` | At least one Slack connection was not checked |
| 409 | `running` | Another run is going |
| 429, with `Retry-After` | `too_soon` | Less than 60 seconds since the last run |
| 503 | `failed` | The database failed |
| 401 | none | Missing or wrong key |
| 500 | none | Another failure, such as invalid Slack settings |

## Optional browser session contract (increment 0012)

Opt-in browser login (0016) adds GET/POST `/api/v2/login`, GET
`/api/v2/login/callback` and POST `/api/v2/login/complete`. 0058 adds the static
GET `/api/v2/login/signed-out` page and optional provider sign-out ([0058](implementation/0058-provider-sign-out-and-account.md)). A successful
`POST /api/v2/login/complete` returns `303` to `/api/v2/workspace` ([0060](implementation/0060-first-run-onboarding-and-joining.md)).
Default-disabled;
explicit endpoints/client and browser origin are required. Callback GET presents
a form; exact-Origin completion POST consumes/exchanges/verifies before issuing
the existing session. The Railway pilot uses Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)). See
[login contracts and compatibility](implementation/0016-browser-login.md).

Enabled only with an exact loopback `FLOWPILOT_BROWSER_ORIGIN`. The configured
origin must also be the API's origin. Existing bearer-only requests remain valid.

| Method and path | Contract |
| --- | --- |
| `POST /api/v2/session` | Verified read-scoped bearer, exact Origin, no session cookie; 201 with `expires_at` (Unix seconds; the session expiry, see [0059](implementation/0059-all-day-sign-in.md)), `csrf_token`, `can_write`, `subject` (verified token subject) and HttpOnly session cookie |
| `GET /api/v2/session` | Active cookie, safe same-origin read; same fields, no renewal |
| `DELETE /api/v2/session` | Exact Origin, active cookie's `X-CSRF-Token`; atomic revocation then cookie deletion, 204. Unchanged by 0058: with provider sign-out configured, the workspace then navigates to the fixed provider logout URL |

Unsafe cookie requests require exact Origin plus CSRF. Foreign supplied Origin
and cross-origin Fetch Metadata are denied on reads too. Missing/invalid/expired
sessions return 401, origin/CSRF/scope failures 403, and session-storage outages
503. Bearer-plus-cookie or duplicate credentials return 401. Expired/revoked or
malformed cookies can be cleared by same-origin DELETE without CSRF or persisted
state mutation. Retrying logout is safe. Session exchange is not idempotent: an
ambiguous response may leave an unused row until expiry; no automatic retries.
Scopes/expiry come from verified claims and permissions remain live service checks.
The `can_write` field describes the session's API scope. A write also requires
the appropriate active workspace membership and object access.
See [0012](implementation/0012-browser-sessions.md) for limitations.

## Remaining cross-app contract (design only)

The next contract must distinguish records with different trust and authorization meanings:

- `source_items`: provider, provider item ID, owner connection, event time, source link, visibility, and minimal retained content.
- `work_items`: typed commitment, task, or event with workspace, owner, status, due/start/end times, and version.
- `evidence_links`: source item plus a bounded quote/span supporting a proposal or work item.
- `proposals`: proposed work/state changes with evidence references, confidence/abstention, reviewer, and review state.
- `action_proposals`: provider connection, operation, target, exact payload, payload version/hash, and expiry.
- `approvals`: authenticated approver and approved action version; changing the payload makes the approval stale.
- `executions`: idempotency key, attempt/result, provider response reference, and verification status.

Every endpoint must derive permissions from authenticated identity. A client-supplied
workspace selector is not proof of access. Typed work and manual source/evidence
services now exist; provider ownership, exact-payload action approvals,
executions, and the authenticated frontend remain future work.

## Private task review (workspace API)

Work browsing: `GET /api/v2/workspaces/{workspace_id}/work-page?limit=50&after=<UUID>`
returns `{items, next_after}` in descending creation-time/UUID order. Omit `after`
on the first request; null `next_after` ends traversal. Read scope and active stored
membership are required; private work remains creator-only. Inaccessible/unknown
pivots return 404, invalid limit/UUID 422. The existing `/work` list is preserved.
See [work pagination](implementation/0014-work-pagination.md) for live-traversal limits.

Sorted work pages: `GET /api/v2/workspaces/{workspace_id}/work-page/sorted?sort=due|priority`
and `POST /api/v2/workspaces/{workspace_id}/work-page/sorted/search` (JSON body
with the same fields plus `q`, at most 200 characters) return
`{items, next_cursor}` with tasks only. `sort` is required. Optional: `limit`
(1–100, default 50), `cursor` (the previous `next_cursor`, at most 120
characters), `visibility`, `task_status`, `project_id`, and `priority`. Unknown
body fields, including `after` and `kind`, are 422. `due` orders dated tasks by
date, then undated ones; `priority` orders High, Normal, then Low, each in due
order; ties are newest first, then by ID, descending. A null `next_cursor`
ends traversal. A well-formed cursor from another sort, other filters,
another search term, the other route, or another workspace, or one holding an
impossible date or time, is 422 `{"detail": "Page cursor is invalid for this
sort and filters; start from the first page."}`. A cursor that does not match
the cursor pattern or is over 120 characters gets the standard validation 422
instead. Read scope and active membership are required; private tasks
stay creator-only, and nothing is written. `task_status=unfinished` (open,
active, or blocked tasks) is accepted on `work-page`, `work-page/search`, and
both sorted routes. See [0070](implementation/0070-tidy-work-items.md).
`task_status=unfinished_work` is accepted on the same routes and lists every
item that is not completed or canceled: open, active and blocked tasks,
scheduled events, and commitments that are not yet completed or canceled. The browser uses it as the default filter. The sorted routes
list tasks only, so there it returns the same rows as `unfinished`. See
[0105a](implementation/0105a-unfinished-by-default.md).

`work-page` accepts an optional `visibility=private|workspace`. It applies the
filter before pagination and requires the cursor to match the filter as well as
the current authorization boundary. `GET /api/v2/workspaces/{workspace_id}/work/{work_id}/share-preview`
requires the originator of a private record with write capability. It returns
`{item, evidence}` with the current work version and the evidence fields other
members can read after sharing. Event previews require the scheduled status.
Confirm with that `expected_version` on the
existing `/share` POST. See [0030](implementation/0030-workspace-sharing.md).

Due tasks: `GET /api/v2/workspaces/{workspace_id}/work-due?limit=20` returns
`{items, has_more}`. It includes visible tasks in open, active, or blocked state
with a due date. Earliest dates come first, with descending creation time and UUID
as tie breakers. The limit accepts 1–100 and `has_more` counts only eligible,
authorized tasks. Use `work-page` to browse all work. See
[increment 0019](implementation/0019-task-lifecycle-and-due-view.md).

Upcoming events: `GET /api/v2/workspaces/{workspace_id}/work-events?limit=5`
returns `{items, has_more}`. It requires read scope and active workspace
membership. The response contains authorized scheduled events that end after
the query starts and start before its 168-hour cutoff, including ongoing events.
The limit accepts 1–100. Sort is start time, then ID, ascending. See
[increment 0023](implementation/0023-today-upcoming-events.md).

### Manual events

`POST /api/v2/workspaces/{workspace_id}/work-events` creates a private event with
`title`, optional `description`, and `schedule`. The schedule contains
`starts_at`, `ends_at`, and `time_zone`. For example, pair `2030-06-14T23:30`
and `2030-06-15T00:30` with `America/New_York`. Local timestamps use ISO date and
time without an offset. Seconds and up to six fractional digits are optional.
A skipped or repeated wall time, unknown zone, or reversed interval returns 422.

`GET /api/v2/workspaces/{workspace_id}/work/{work_id}/event-details` returns the
event's version and its server-resolved local times for the editor. The same
path accepts `PATCH` to replace `details` (`title` and nullable `description`)
and accepts a `schedule`. Omit the schedule or send null to preserve all times.
When the zone stays the same, omit or null an individual time to preserve its
exact instant. When the zone changes, supply both local times.
Send `expected_version`. This action is creator-only. A stale version or canceled
event returns 409. The existing versioned `/transitions` endpoint accepts
`target: "canceled"` for a scheduled event. Writes require the verified write
scope, active write membership, and CSRF for cookies.

To browse events, pass `kind=event` to `GET /api/v2/workspaces/{workspace_id}/work-page`.
This filter uses the same creation order and pagination contract. An `after` ID
for a different work kind returns 404. See
[increment 0025](implementation/0025-manual-workspace-events.md).

### Browser workspace access

**Workspace access** uses the existing `me`, `workspaces`, `members`, and
`membership-history` routes. On safe cookie requests a supplied `X-CSRF-Token`
must match the cookie session. A mismatch returns 401. Bearer clients authenticate
with verified access tokens. See [0028](implementation/0028-workspace-access.md).

### Workspace invitations

`POST /api/v2/me` returns the idempotently registered profile for the verified
identity and requires write scope. Workspace owners use
`GET|POST /api/v2/workspaces/{workspace_id}/invitations`. To offer a role, send
`user_id` and `role`. To revoke a pending offer, post `expected_version` to
`/api/v2/workspaces/{workspace_id}/invitations/{invitation_id}/revoke`.

`GET /api/v2/invitations?limit=20` lists the current registered user's actionable
invitations. `POST /api/v2/invitations/{invitation_id}/decision` takes `decision`
(`accept` or `decline`) and `expected_version`. Acceptance creates the offered
membership. `GET /api/v2/workspaces/{workspace_id}` verifies active membership and
returns current workspace details for an accepted workspace outside the bounded list.
Lists support limits 1 through 100. An unknown or out-of-scope
invitation returns 404. Expired, stale and conflicting writes return 409. Cookie
writes also require the same-origin CSRF token. See
[0029](implementation/0029-workspace-invitations.md).

### In-app reminder candidates

`GET /api/v2/workspaces/{workspace_id}/reminders?local_date=2030-09-30` returns
`{tasks, events, has_more}`. `local_date` is the viewer's local calendar date in
YYYY-MM-DD format. Unfinished tasks must match that date. Scheduled events must
start after the database statement time and within the selected event window.
The optional `category` is `tasks`, `events`, or `both` (default).
The optional integer `event_lead_minutes` ranges from 5 to 60 and defaults to 15.
The optional `task_priority` is `all` (default) or `high`; `high` returns only
High-priority due tasks and does not affect events
([increment 0052](implementation/0052-priority-reminders.md)).
The optional integer `task_lead_days` ranges from 0 (default) to 7. Unfinished
tasks then match from `local_date` through `local_date` plus that many days, in
due-date order, and the response shape is unchanged. A range past 9999-12-31
returns 422 ([increment 0090](implementation/0090-advance-task-reminders.md)).
An excluded category returns an empty list and does not contribute to `has_more`.
Each list returns up to five authorized items with their ID, title, and relevant
date or start instant. The server filters by active membership and visibility
before applying each limit. Cookie clients send the current session's
`X-CSRF-Token` as a tab-to-session binding. A missing or stale binding returns
401. Bearer clients use the usual read scope. See
[increment 0026](implementation/0026-in-app-reminders.md) and
[increment 0027](implementation/0027-reminder-settings.md).

### Week agenda

`GET /api/v2/workspaces/{workspace_id}/work-week?start_date=2029-12-31&window_start=2029-12-31T08:00:00.000Z&window_end=2030-01-07T08:00:00.000Z`
returns `{tasks, events, more_tasks, more_events}`. Each list holds stored work
items in the usual shape. The caller computes its local week:

- `start_date` is the first local day (`YYYY-MM-DD`). Tasks are unfinished
  (`open`, `active`, `blocked`) and due from `start_date` through six days
  later, ordered by due date, then newest first.
- `window_start` and `window_end` are local midnight of day 1 and day 8 as ISO
  8601 instants with an offset (at most 40 characters each). Events are
  `scheduled` and overlap the half-open window: they start before
  `window_end` and end after `window_start`. They are ordered by start, then ID.
- `limit` (1–100, default 100) applies to each list separately; `more_tasks`
  and `more_events` report whether more matched.

Validation errors return 422: "Use a valid local calendar date" (an impossible
date, or a week ending after 9999-12-31), "Use an ISO 8601 time with a UTC
offset", "The week window must cover about seven days" (outside 6–8 days, or
an end not after the start), and "The week window does not match its start
date" (`window_start` more than 15 hours from `start_date` at 00:00 UTC). A
missing or overlong parameter, or a `limit` outside 1–100, returns FastAPI's
standard validation list. The caller needs the read scope and active
membership (observers included); visibility matches `/work-due-page` and
`/work-schedule`. Nothing is written. See
[increment 0067](implementation/0067-week-agenda.md).

### Private notes

Paths below are relative to `/api/v2/workspaces/{workspace_id}/notes`.
Notes belong to the verified caller inside the selected workspace. Cookie
writes require the usual CSRF token and all writes require write scope plus
an active owner or member role. Reads require read scope and active membership.

| Method and path | Contract |
| --- | --- |
| `GET /` | `archived=false`, `limit=25` (1–100), and optional UUID `after`. Returns `{items, next_after}` in descending creation time and ID. |
| `POST /` | `{"body":"Plain text"}`. Returns 201 with note version 1. |
| `PATCH /{id}` | `{"body":"New text","expected_version":1}`. Edits an active note. |
| `POST /{id}/state` | `{"archived":true,"expected_version":2}`. Use false to restore. |
| `POST /{id}/delete` | `{"expected_version":3}`. Permanently deletes the caller's archived note and its history; returns 204. An active note or stale version is 409. Private inbox copies stay, detached from the note. See [increment 0091](implementation/0091-delete-archived-notes.md). |
| `PUT /{id}/task-proposal` | `{"expected_version":1}`. Copies that active note version into a private source and returns its task proposal. Repeating the current version returns the same proposal in its current state. See [increment 0055](implementation/0055-review-private-note-as-task.md). |

Notes return `id`, `body`, `archived`, `version`, `created_at`, and `updated_at`.
The body supports 1–2,000 characters with meaningful text. A foreign or missing
ID or cursor returns 404. A stale version or an edit to an archived note returns
409. Repeating a current value leaves the version and audit history intact.
Validation errors use `{"detail":"Invalid note request"}` and omit the submitted
body. See [increment 0024](implementation/0024-private-sticky-notes.md).

See [the request sequence](implementation/0009-private-task-review.md#try-the-request-sequence)
for source-to-proposal creation, listing, correction, and review contracts.

The [source inbox](implementation/0010-private-source-inbox.md) lists the caller's
manual sources with review status at `GET /api/v2/workspaces/{workspace_id}/sources`.
Continue with the returned `next_after` UUID as the `after` query parameter.

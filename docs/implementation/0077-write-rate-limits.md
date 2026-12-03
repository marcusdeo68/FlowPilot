# Implementation 0077 — Per-account write rate limits

Before this increment, a signed-in account could send changes as fast as the
server answered. Only sign-in starts ([0056](0056-bounded-sign-in-starts.md)),
feedback sends ([0065](0065-pilot-feedback.md)) and AI requests
([0068](0068-ai-task-suggestions.md)) had their own caps, and
[0069](0069-request-body-limits.md) bounded only the size of each request.
One invited account, or a stuck script using its token, could fill storage or
slow the shared app for everyone (FP-061).

Now every change counts against two windows for the account that makes it:

| Window | Default | Setting | Allowed values |
| --- | --- | --- | --- |
| One minute | 120 changes | `FLOWPILOT_WRITE_LIMIT_PER_MINUTE` | 10 to 10,000 |
| One day | 2,000 changes | `FLOWPILOT_WRITE_LIMIT_PER_DAY` | 100 to 1,000,000, and at least the per-minute value |

Both settings are optional. A value that is not plain ASCII digits in range
stops the app at startup with a message that names the variable.

A change that would pass either limit is refused before its route runs:

```
HTTP/1.1 429 Too Many Requests
retry-after: 37
content-type: application/json
cache-control: no-store
x-content-type-options: nosniff
...

{"detail":"Too many changes in a short time. Wait a moment and try again."}
```

`Retry-After` is a whole number of seconds from 1 to 86,400: the time until
every exceeded window has ended. The response never repeats the input.

**What counts.** Every request that passes `write_identity`, which every
state-changing workspace route depends on, plus `POST /api/v2/session`
(starting a browser session from a bearer token writes a session row). Cookie
and bearer requests from the same account share one count, because the key is
the verified principal: the token issuer and subject.

**What does not count.** Reads, the read-only POST searches
(`work-page/search` and `work-page/sorted/search`), `GET` and
`DELETE /api/v2/session`, the sign-in routes (already capped by 0056),
`/healthz` and `/readyz`. A limited person can still read their work and sign
out.

**Rejected before counting.** A missing or invalid token (401), a missing
write scope, a bad CSRF token or a foreign `Origin` (403), an oversize body
(413) and a malformed JSON body (422) are all answered before the limiter
runs, so an anonymous or cross-site caller cannot create a counter row or
spend someone else's quota. A change that is admitted and then fails, for
example with a 404 or a schema 422, still counts: the server did the work of
checking it.

In the browser, a refused change shows a polite status line under the
Workspaces heading, such as "You're making changes faster than FlowPilot
allows. Wait about 37 seconds, then try again." It clears after the next
successful counted change, including a feedback send or an AI request; the
read-only title search does not clear it. The task editor keeps the draft and re-enables Save. The
feedback and AI panels show the same general message for this 429, and keep
their own messages ("You can send 10 messages a day…", "You can request 20
suggestions a day…") for their own limits; they tell the two apart by the
exact `detail`.

## Example

Ana has made 120 changes in the 23 seconds since her current minute window
started. Her 121st change, a task edit, reaches the server:

1. The token and CSRF checks pass, and her session has the write scope.
2. The limiter's upsert finds her row: the minute window started 23 seconds
   ago and holds 120 changes, so this one would be the 121st. The upsert's
   `WHERE` clause skips the update, so the row stays exactly as stored, and
   the limiter reads the stored windows to work out the wait.
3. The app answers 429 with `Retry-After: 37` (60 − 23). The edit route never
   runs, so the task is unchanged and no audit event is written.
4. Ana's browser shows "Wait about 37 seconds". Thirty-seven seconds later her
   next change starts a fresh minute window with a count of 1.

## Request and data path

`services/api/src/flowpilot_api/write_limits.py` holds the settings
(`WriteLimits`), the limiter (`WriteLimiter.admit`) and the `Retry-After`
arithmetic. `create_workspace_app` builds one limiter at startup and calls it
at the end of `write_identity`. The path through the middleware from
[0069](0069-request-body-limits.md) is unchanged; the limiter sits inside the
route's dependencies:

```text
uvicorn
└─ ingress, host, private_response_headers, RequestBodyLimit (0069)   413 here touches no rows
   └─ FastAPI reads and parses the body                               malformed JSON → 422, no rows
      └─ dependencies: identity → read_identity → write_identity
         │   401 / 403 (token, Origin, CSRF, scope) here touch no rows
         └─ limiter.admit(principal)     one upsert in its own committed transaction
            ├─ refused     → WriteRateLimited → 429 + Retry-After
            ├─ DB error    → WriteLimitUnavailable → 503 "Changes are temporarily unavailable"
            └─ admitted    → schema validation (422 still counts) → route → its own transaction
```

The table from migration `0021_write_limits` holds one row per principal:

| Column | Meaning |
| --- | --- |
| `issuer`, `subject` | The verified principal (primary key). No foreign key: a first write can come before the `users` row exists. |
| `minute_start`, `minute_writes` | Start and count of the current one-minute window. |
| `day_start`, `day_writes` | Start and count of the current one-day window. |

It stores counts and times only: no workspace, route, content or IP address.
It is not workspace-scoped and not part of the personal data export, like
browser sessions.

The upsert is one statement:

```sql
INSERT INTO write_rate_limits AS w (...) VALUES (:issuer, :subject, now, 1, now, 1)
ON CONFLICT (issuer, subject) DO UPDATE SET
  minute_start  = CASE WHEN minute ended THEN now ELSE w.minute_start END,
  minute_writes = CASE WHEN minute ended THEN 1 ELSE w.minute_writes + 1 END,
  -- day_start and day_writes the same way
WHERE (minute ended OR w.minute_writes < :per_minute)
  AND (day ended OR w.day_writes < :per_day)
RETURNING 1
```

where "minute ended" means the stored start is at least 60 seconds old and
"day ended" at least 86,400 seconds old. The lengths are fixed second counts,
not `interval '1 day'`, which is 23 or 25 hours across a DST change when the
session time zone observes it. A returned row means admitted. No row means
the `WHERE` clause refused the update; the stored row is unchanged, and a
`SELECT` in the same transaction reads its windows to compute `Retry-After`.
PostgreSQL locks the conflicting row and re-checks the `WHERE` clause against
its latest version, so concurrent requests still cannot pass the limit.
`now` is `statement_timestamp()`; tests pass a fixed time instead. On a
refusal, Python converts the stored times to UTC, takes the later end of the
full windows, and raises `WriteRateLimited` with that wait.

## Why it is structured this way

- **The database, not memory.** The pilot sleeps when idle and may run more
  than one process. A counter in memory would reset on every wake and would
  not be shared, which is why decision 0034 deferred this. PostgreSQL is
  already on every write path.
- **One atomic upsert.** A read-then-write check (`SELECT` the count, compare,
  then `UPDATE`) loses updates under READ COMMITTED: two parallel requests can
  both read 119 and both be admitted. `INSERT … ON CONFLICT DO UPDATE` locks
  the row, and a waiting request re-evaluates against the committed row, so
  parallel requests are admitted one at a time. The same holds for the very
  first write: concurrent inserts wait on the primary key and then take the
  update branch. A test races 12 threads against a limit of 5, with and
  without an existing row, and exactly 5 are admitted.
- **Its own short transaction.** The upsert commits before the route starts.
  A route that fails and rolls back cannot undo the count, and the row lock is
  held only for one statement, never across a slow route or an AI call.
- **Refusals cost nothing.** A refused request changes nothing in the row, so
  a person who retries while limited does not push a window forward or spend
  quota, and counts never exceed the limits. Lowering the limits mid-window
  refuses the next request without rewriting the counts already admitted
  (independent audit, medium finding).
- **Fixed windows.** Two timestamps and two integers per account, with no
  history table to scan or purge on every request. The trade-off is the
  boundary burst described under Limitations.
- **Fail closed.** If the limiter cannot reach its table, the change is
  refused with 503 instead of running unlimited. Reads are unaffected.
- **Rejected alternatives** (decision 0038): an in-memory counter (resets on
  sleep, not shared between processes); counting each person's own rows in
  the content tables (different for every table, slow, and blind to edits and
  deletes); a global advisory lock around a count (serializes every write in
  the app instead of one account's).
- **Downgrade drops the table.** Earlier downgrades refuse to drop tables that
  hold user data. These rows are disposable throttling state that rebuilds on
  the next write, so the downgrade drops them, which also keeps the existing
  downgrade round-trip tests working.

## Retention

`python -m flowpilot_api.purge_expired` now also deletes counter rows whose
day window started more than two days ago, in batches of 1,000, and prints
"Deleted N write-limit record(s)." when it deleted any. A stale row limits
nothing: the next write starts fresh windows. Nothing purges these rows
automatically; they are removed when the operator runs the command.

## Validation evidence

- `tests/test_write_limits.py`: settings parsing (defaults, bounds, zero,
  non-ASCII and full-width digits, whitespace, a daily limit below the
  per-minute limit, failure at app startup); `Retry-After` arithmetic; the
  fourth write at a limit of 3 refused with the exact body, security headers
  and no new work item; minute rollover with an injected clock (refused at
  +30 s with `Retry-After: 30` and +59.5 s with `1`, admitted at +60 s with a
  count of 1, the row unchanged by refusals); the daily window; a refusal
  after the limits are lowered mid-window keeping the admitted counts, and
  raising them again admitting on top of those counts; a day lasting 86,400
  seconds when the session time zone is America/Los_Angeles across the spring
  DST change (this test fails with `interval '1 day'`);
  12-thread races with and without an existing row; per-account isolation;
  reads, searches, `GET` and `DELETE /api/v2/session` while limited; session
  starts counted and refused; 401, 403 (scope, CSRF, Origin), 413 and
  malformed-JSON requests leaving no row; admitted failures counted; a broken
  limiter table giving 503 without running the route; an unreachable database
  mapped to `WriteLimitUnavailable`; feedback getting the general 429; the
  purge and its output line; the migration round trip with rows present.
- `tests/test_write_limits_browser.py` (Chromium): a limited task create shows
  the status line, keeps the draft and re-enables Save, and the next success
  clears it; a title search leaves it, and a successful feedback send or AI
  request clears it; the feedback and AI panels show the general message for the
  general 429; no Content Security Policy violations.
- The only existing test changed is the schema head literal in
  `tests/test_feedback.py` (`0020_ai_usage` → `0021_write_limits`), as in
  0068. See [STATUS](../STATUS.md) for suite results.

## Limitations

- **Boundary bursts.** Fixed windows allow up to about twice the per-minute
  limit across a window boundary (120 at the end of one minute and 120 at the
  start of the next). That still bounds a runaway client.
- **One more statement per write.** Each change runs one extra short
  transaction. With `FLOWPILOT_DATABASE_POOL=disabled` (the sleeping Railway
  setting) that is one more connection per write.
- **Failed writes count.** An admitted request that then fails validation or
  authorization still uses quota.
- **Leaving and deleting are not exempt.** Leaving a workspace or deleting
  one counts like any change; at the defaults this should never matter.
- **Manual purge.** Counter rows are removed only when the operator runs
  `purge_expired`.
- **Per account, not per IP.** Anonymous traffic is bounded by 0056 and 0069
  and by Railway's edge, not by this limiter.

## Next increment

Watch the pilot for refused changes and the extra write latency before
changing the defaults. If sign-up ever opens, add an IP-based limit at the
edge for anonymous traffic as well.

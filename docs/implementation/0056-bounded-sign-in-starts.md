# Implementation 0056 — Bounded sign-in starts

Choosing **Sign in** starts a login: FlowPilot stores a pending transaction and
an append-only audit row before redirecting to the identity provider. That
start is anonymous, so before live sign-in is enabled the deployment now limits
how many starts it accepts per hour. When the limit is reached, **Sign in**
shows “Sign-in is busy. Try again in a few minutes.” instead of redirecting.

## Example

With the default limit of 60, the 61st start within an hour returns HTTP 429.
Its `Retry-After` was a fixed 300 here; [0063](0063-sign-in-retention.md) now gives
the seconds until the window reopens. No transaction, audit row, or pending cookie is
created, and the browser stays on FlowPilot. A friend who already reached the
provider can still return and finish signing in, and existing sessions keep
working.

## Request and data path

1. `POST /api/v2/login` keeps its Origin, existing-session, and pending-cookie
   checks.
2. `LoginTransactions.begin` opens one transaction and takes a PostgreSQL
   transaction-level advisory lock.
3. It counts transactions created in the last hour, consumed or not. At or above
   `LOGIN_STARTS_PER_HOUR`, it raises `LoginBusy` and writes nothing.
4. Otherwise it inserts the transaction and its `created` audit row as before.
   The lock is released at commit.
5. The route turns `LoginBusy` into the busy page, using the same no-store,
   restrictive Content Security Policy, and referrer policy as other sign-in pages.

Migration `0013_login_start_index` adds an index on
`login_transactions(created_at)` so the count reads only the last hour.

## Why it is structured this way

- **Per deployment, not per client.** The Railway pilot strips forwarding
  headers and trusts no client IP ([0035](0035-railway-direct-pilot.md)).
  A per-IP limit would need a new trust decision. A global cap keeps storage
  bounded without one.
- **Serialized count and insert.** Two requests could each count 59 and both
  insert. The advisory lock makes check-then-insert atomic for starts only, so
  it never blocks completing a login or using a session. A row lock would need
  a shared parent row, which does not exist.
- **Rejected starts are not audited.** Auditing them would let an anonymous
  caller grow the append-only table, which is the problem being bounded.
- **Starts count even after they complete.** Each one already wrote rows, so
  the cap measures storage written, not open logins.

## Validation evidence

- PostgreSQL tests in `tests/test_login_transactions.py` cover the cap, a
  completed start still counting, the window reopening after an hour, eight
  concurrent starts against three remaining slots, and the index migration in
  both directions.
- `tests/test_login_flow.py` checks the 429 response, its headers, that no
  cookie, redirect, or row is created, and that the earlier start still
  completes.
- A Chromium test in `tests/test_login_browser.py` shows the busy page and then
  finishes the earlier sign-in.
- See [STATUS](../STATUS.md) for results and the [CI workflow](../../.github/workflows/ci.yml) for the commands.

## Limitations

- An anonymous script can use up the hourly allowance and delay new sign-ins for
  up to an hour. Sessions last at most 15 minutes, so that can affect everyone.
  This trade-off suits an invited-friends pilot. It bounds storage growth to
  about 1,440 transactions and 2,880 audit rows a day.
- Retention, the lock timeout, and the busy page's `Retry-After` were
  addressed in [0063](0063-sign-in-retention.md).

Apply `alembic upgrade head` to reach `0013_login_start_index`. The Railway
pre-deploy command does this automatically.

## Next increment

Configure the selected identity provider in Railway staging, then verify
callback log privacy and two-account isolation with synthetic users.

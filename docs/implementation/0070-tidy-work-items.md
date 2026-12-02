# Implementation 0070 — Tidy Work items: Unfinished filter and sorting

Work items can now show only the tasks that still need doing and list tasks by
due date or priority.

- **Unfinished** is a new **Task status** choice, right after **Any status**.
  It lists open, active, and blocked tasks; completed and canceled tasks,
  events, and commitments are left out. **Any status** stays the default.
- **Sort by** sits next to the status and priority filters:
  - **Newest first** (the default) is the list as before.
  - **Due date** lists dated tasks from the earliest date, then tasks without
    a date.
  - **Priority** lists High, then Normal, then Low; within each, the same due
    order.
  - Ties, such as two tasks due the same day, show the newer task first.
- Due date and Priority list **tasks only**; the help line under **Sort by**
  says so, and **New event** is hidden while they are chosen. Events and
  commitments still appear under Newest first.
- Both controls appear wherever **Task status** does (All work, Shared work,
  My private work) and combine with the project, priority, and title filters.
  They are hidden in Due tasks, Schedule, Events, and a saved item.
- Changing either restarts the list from page one; **Load more** continues in
  the same order. The page announces "Tasks sorted by due date." or "Tasks
  sorted by priority, then due date." in the list's status line.
- The sort is remembered only in this tab: it survives Week, a saved item, and
  returning to the list, and resets on a workspace switch, sign-out, or reload.
  **View blocked tasks** and **Go to work list** reset it to Newest first.

## Example

Sam has "Pay rent" (High, due 2027-01-31) and "Buy stamps" (Normal, no due
date), plus an event "Dentist". With **Sort by: Due date**, the list shows
"Pay rent" then "Buy stamps"; the event is not listed. With **Priority**, it is
the same here, because High comes before Normal. If Sam marks "Buy stamps"
High, Priority shows "Pay rent" first (dated before undated within High).

With a page size of 1, the first due-date page returns "Pay rent" and a
`next_cursor` such as:

```text
d1.trH7uOIiJIbXzGiL.2027-01-31.1796117415123456.0a1b2c3d-4e5f-4a6b-8c7d-8e9fa0b1c2d3
```

That is the sort's prefix and version (`d1`), a fingerprint of the workspace,
sort, and filters, the due date (`-` when there is none), the creation time in
microseconds since 1970, and the task's ID. A priority cursor adds the rank
letter `h`, `n`, or `l` after the fingerprint (`p1.<fingerprint>.h.…`).

## Request and data path

1. **Browser** (`workspace.js`). `selectedSort()` reads **Sort by** only where
   Task status applies. With a sort, `loadWork` calls
   `GET /api/v2/workspaces/{id}/work-page/sorted?limit=20&sort=due` (plus any
   filters), or `POST …/work-page/sorted/search` with the same fields and `q`
   when a title search is applied. It keeps `next_cursor` as `{cursor}` for
   **Load more**. Without a sort, the request is byte-for-byte the old one.
   `task_status=unfinished` is sent to whichever route is used.
2. **Routes** (`workspace_api.py`). Both need the read scope; cookie POSTs get
   the usual Origin and CSRF checks. `sort` is required and must be `due` or
   `priority`; `limit` is 1–100; `cursor` is at most 120 characters and must
   match the cursor pattern. The search body forbids unknown fields such as
   `after` and `kind`. Errors: 401 without credentials, 403 for a missing
   scope or a non-member or inactive member, 413 over 16 KiB, 422 for
   validation (including a cursor that does not match the cursor pattern),
   invalid Unicode, or a well-formed cursor that does not fit its sort,
   filters, term, route or workspace (one fixed detail: "Page cursor is
   invalid for this sort and filters; start from the first page.").
3. **Service** (`WorkService.list_sorted_work_page`). It resolves active
   membership first, then computes the filter fingerprint and decodes the
   cursor (`work_cursor.py`). The SELECT uses the usual visibility rule
   (`visibility = 'workspace' OR creator_id = :user`), `kind = 'task'`, the
   shared filter builder `_page_filters` (also used by `list_work_page`, which
   now accepts `unfinished`), and:
   - due key: `due_date IS NULL, COALESCE(due_date, DATE '9999-12-31')`;
   - priority key: `CASE task_priority WHEN 'high' THEN 0 WHEN 'low' THEN 2
     ELSE 1 END`, then the due key;
   - continuation: `(key) > (cursor key) OR ((key) = (cursor key) AND
     (created_at, id) < (cursor created, cursor id))`;
   - `ORDER BY key, created_at DESC, id DESC LIMIT limit + 1`.
   Every value is bound; the SQL fragments are fixed strings. Nothing is
   written, locked, or audited.

## Why it is structured this way

- **Value cursors, not pivot IDs.** The newest-first list continues after the
  last row's ID and looks that row up again. A sorted list cannot: the row's
  due date or priority may have changed, so a lookup would give a different
  position, and a hidden or deleted row would end the traversal. The cursor
  instead carries the sort values themselves, so the next page needs no lookup
  and no lock, and still works when that row is completed, edited, or hidden.
- **The fingerprint.** It binds a cursor to its workspace, sort, and filters,
  so reusing one with other filters fails clearly instead of returning a page
  that skips rows. It is a hash, not a MAC, and protects nothing secret: a
  forged cursor only moves the reader to another position among rows the
  reader may already see (see [SECURITY](../SECURITY.md#sorted-work-pages)).
- **Tasks only.** Events have no due date or priority, and commitments have no
  priority. Placing them in a due or priority order would be arbitrary.
- **New routes.** Existing clients and tests read `{items, next_after}`
  exactly. A separate response, `{items, next_cursor}`, keeps that contract
  unchanged and keeps the two cursor kinds from being confused.
- **Unfinished as a filter value.** It is one more choice in the status filter
  (`TaskStatusFilter`), not a new task status, and maps to the existing
  `UNFINISHED_TASK_STATUSES`.
- **No index.** The pilot has small workspaces; the sorted query filters by
  workspace first. Revisit at about 5,000 items in one workspace, or when a
  sorted page is slower than 200 ms at the 95th percentile.

## Validation evidence

- `tests/test_work_sorting_unit.py`: encode and decode round trips (no due date,
  0001-01-01, 9999-12-31, microsecond times, all ranks), the fingerprint for
  every field including a trimmed term, and every rejection (another sort or
  fingerprint, impossible dates, out-of-range times, uppercase or braced
  UUIDs, non-ASCII digits, a trailing newline, 121 characters).
- `tests/test_work_sorting.py` (PostgreSQL): traversal with limits 1, 2, 3, and
  100 against an order computed independently in Python, for three readers,
  with ties forced by equal creation times; both sorts with every filter and
  combinations, literal `%` and `_`; private rows never filling the look-ahead
  row; `unfinished` on the existing GET and search routes, including paging
  and reopening; authorization (401, 403 for write-only, outsider, inactive
  member; observers read); cursor binding to sort, status, priority,
  visibility, project, search term, route, and workspace; validation; the
  response shape; unchanged audit counts; and the key changes below.
- `tests/test_work_sorting_browser.py` (Chromium): exact requests for Due date
  and Priority with Unfinished, a project, and a search; order, status line,
  and **Load more**; completion and **Undo** in a sorted Unfinished list; the
  repeated-row and refused-cursor restarts; hidden and kept states, the
  shortcuts, workspace switch, and sign-out; checklist ticks and editing a due
  date; layout, tap targets, axe, CSP, and the keyboard at 360 and 414 px.
- The existing page, event, project, priority, sharing, reopen, recurrence,
  checklist, week, request-limit, sign-in, and phone suites pass unedited. See
  [STATUS](../STATUS.md).

## Limitations

- **Live traversal.** Pages read current data. A task moved to before the
  cursor between pages is missed until the list restarts; a task moved past
  the cursor appears again, and the browser then restarts with "The work list
  changed. Retry to start from the first page." A task completed under
  Unfinished simply leaves later pages.
- **Tasks only** in Due date and Priority.
- **Exact term.** A search cursor is bound to the trimmed term as typed, so a
  differently cased term starts a new list.
- **Not a MAC.** The fingerprint detects mistakes, not tampering; tampering
  gains nothing.
- **No index** yet (see above).

## Next increment

See [STATUS](../STATUS.md) for the next pilot increment.

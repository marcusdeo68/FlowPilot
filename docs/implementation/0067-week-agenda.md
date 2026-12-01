# Implementation 0067 — Week agenda in Schedule

Schedule can now show a week at a glance. Choose **Schedule** in **Work view**,
then **Week** in **Show schedule as**. **List** stays the default and works
exactly as before.

- **Seven days** from the first day of the week for your browser's language
  (Monday for en-GB, Sunday for en-US). Each day has a heading such as
  "Monday 31 December"; today's day says **Today** and carries
  `aria-current="date"`. An empty day says "Nothing scheduled."
- **Events** that overlap the day, in your time zone, first. Each shows one of:
  "9:00 AM – 10:00 AM" (starts and ends that day), "From 11:30 PM, continues",
  "Until 12:30 AM", or "All day (continues)". Ongoing, multi-day, and
  past events in the shown week all appear; canceled events never do.
- **Tasks** that are unfinished (open, active, or blocked) and due that day,
  high priority first. Cues: Overdue (days before today), Active or Blocked,
  High or Low priority, **Repeats …**, and **Checklist d/t**. Finished tasks,
  undated tasks, and tasks overdue from earlier weeks are not shown; Due tasks
  lists those.
- **Previous week**, **This week**, and **Next week** move the week. The heading
  reads "Week of …", followed by "Times are in your time zone: <IANA zone>".
- **Opening an item.** Each title is a button that opens the item as **Saved
  task** or **Saved event** in Work items, with its usual actions. Choosing
  Schedule again returns to the same week in Week layout.

The rows are read-only on purpose; every action lives in the opened item.

## Example

Sam is in Los Angeles and uses en-GB. On Wednesday 2 January 2030 at 22:30
(already 3 January in UTC), Sam's "Late night" event runs from 23:30 to 00:30.
Sam opens Week. The browser sends `start_date=2029-12-31`,
`window_start=2029-12-31T08:00:00.000Z` and `window_end=2030-01-07T08:00:00.000Z`
(local midnight on Monday and on the next Monday). The server returns the event
because it starts before the window's end and ends after its start. The browser
places it on Wednesday as "From 23:30, continues" and on Thursday as
"Until 0:30". A task due Monday 31 December shows **Overdue**; Wednesday says
**Today**.

## Request and data path

1. **Browser** (`workspace-week.js`, `createWorkspaceWeek`).
   - It finds the first day with `Intl.Locale(navigator.language)` week
     information (`getWeekInfo()` or `weekInfo`, `firstDay` 1–7), falling back to
     Monday when the browser has none.
   - Days are built with `new Date(y, m, d + i)`, never by adding 24 hours, and
     date keys come from local date parts. Due dates are compared as
     `YYYY-MM-DD` strings; `new Date("YYYY-MM-DD")` is never used because it
     means UTC midnight.
   - It sends `GET /api/v2/workspaces/{id}/work-week?start_date&window_start&window_end`,
     with the two instants from `Date.prototype.toISOString()`.
   - It groups the answer into days: an event belongs to a day when it starts
     before the day's end and ends after the day's start, so an event ending at
     exactly local midnight stays off the next day.
2. **Route** (`workspace_api.py`, `work_week`). It needs the read scope. It
   validates, each as 422:
   - `start_date` matches `YYYY-MM-DD` and is a real date, with the sixth day
     after it no later than 9999-12-31 ("Use a valid local calendar date");
   - both instants are at most 40 characters, parse with `fromisoformat`, and
     carry a UTC offset ("Use an ISO 8601 time with a UTC offset");
   - the window lasts 6–8 days, which allows for a daylight-saving change ("The
     week window must cover about seven days");
   - `window_start` is within 15 hours of `start_date` at 00:00 UTC, because
     local midnight is always between UTC−12 and UTC+14 ("The week window does
     not match its start date");
   - `limit` is 1–100 (default 100).
3. **Service** (`WorkService.list_week`). It resolves active membership (any
   role, including observers), then runs two parameterized SELECTs in one
   transaction with the usual visibility rule
   (`visibility = 'workspace' OR creator_id = :user`):
   - tasks: `kind = 'task'`, status in `UNFINISHED_TASK_STATUSES`,
     `due_date BETWEEN start_date AND start_date + 6`, ordered by due date, then
     newest first;
   - events: `status = 'scheduled'`, `starts_at < window_end AND ends_at > window_start`,
     ordered by start and ID.
   Each fetches `limit + 1` rows to set `more_tasks` and `more_events`. Nothing
   is written and no audit event is appended.
4. **Page** (`workspace.js`). A `scheduleLayout` variable chooses List or Week.
   In Week, `loadWorkView` clears the event list and deadline preview and loads
   the week; `loadWork` and `loadScheduleDeadlines` do nothing, so no
   `/work-schedule` request is made. A per-module version counter discards a
   late answer (including a late 401 or 403) after another week, a workspace
   switch, or sign-out. A 403 clears Schedule ("Schedule is unavailable…"), a
   401 signs out, and anything else shows "Could not load this week." with
   **Retry week**.

## Why it is structured this way

- **The browser owns the time zone.** A "week" is a local idea: which days, and
  where midnight falls, depend on the viewer's zone, and daylight saving makes
  a week 7 days ± 1 hour. The browser already knows its zone; the server would
  otherwise need a zone parameter, a zone database lookup, and its own
  calendar arithmetic. Sending the local dates and the two instants lets the
  server do only what it is good at: authorized, indexed filtering. The
  server's sanity checks stop nonsense windows without needing the zone.
- **A half-open window** (`starts_at < end AND ends_at > start`) includes every
  event that overlaps the week, including ongoing and multi-day events, while
  an event that ends exactly at the window's start (or starts exactly at its
  end) is excluded. The same rule groups events into days.
- **A new read endpoint.** `/work-schedule` hides ended events and has no upper
  bound, and `/work-due-page` has no upper date bound, so combining them would
  either miss past events in the shown week or page through unbounded lists.
- **Read-only rows.** The item view already has the editors, status changes,
  checklist, sharing, and their locks. Repeating them on a compact row would
  duplicate tested logic.
- **List stays the default.** People already rely on List's paging and
  deadlines; the layout is remembered only in this tab and resets on sign-out.

## Validation evidence

- `tests/test_work_week.py` (PostgreSQL): read scope, outsiders, write-only
  tokens, observers, inactive members, private and shared items, other
  workspaces; task bounds, statuses, commitments, reopening, and order; event
  overlap at both window edges, canceled and past events, offsets other than
  `Z`, and the response shape; every validation detail, including a lone
  surrogate and the last valid week; limits and `more_*` flags with 101 tasks;
  the New York fall-back and spring-forward weeks, and identical results with
  the PostgreSQL session zone set to `Pacific/Chatham`.
- `tests/test_week_agenda_browser.py` (Chromium): the Los Angeles example above
  with en-GB (request, headings, Today, labels, cues, priority order, literal
  HTML, absent items, no `/work-schedule` request, List unchanged); en-US
  starting on Sunday and the Monday fallback without week information; the New
  York fall-back week; a held answer after rapid Next clicks, focus, This week,
  Retry week, 403, a workspace switch mid-request, and 401; opening a task and
  an event and returning to the same week; truncation with **Open due tasks**;
  axe, layout, tap targets, CSP, and keyboard at 360 and 414 px.
- The existing schedule, page, phone, login, reopen, recurrence, checklist,
  export, and feedback suites pass unedited. See [STATUS](../STATUS.md).

## Limitations

- **Locale, not region.** The first day of the week follows the browser's
  language tag (`en-US` starts on Sunday); a person whose language and region
  disagree may see a different first day than their calendar app.
- **No live refresh.** If midnight passes or the device's time zone changes, the
  view updates on the next navigation (Previous, This, or Next week, or
  reopening Schedule).
- **Read-only rows.** Open an item to act on it.
- **100 items per list.** When a list reaches 100, the status says which days
  may be incomplete, each of those days shows a note, and **Open due tasks**
  opens Due tasks from the last date shown.
- **Separate snapshots.** Tasks and events are read by two statements, so a
  change committed between them can appear in one list and not the other.

## Next increment

See [STATUS](../STATUS.md) for the next pilot increment.

# Implementation 0090 — Remind about tasks before their due day

Before 0090, in-app reminders ([0026](0026-in-app-reminders.md),
[0027](0027-reminder-settings.md), [0052](0052-priority-reminders.md),
[0089](0089-persistent-reminder-choices.md)) showed a task only on its due date.
Rent due Friday first appeared on Friday, which is often too late to act on.

## Changed behavior

- **Reminder settings** has a new choice, **Remind about due tasks**: *On the
  due date* (default), *From the day before*, *From 2 days before*, or *From a
  week before*. Like **Due task priority**, it is unavailable when reminders
  cover only upcoming events.
- A task due later shows a heads-up labelled **Due tomorrow** or with its
  weekday and date, such as **Due Friday, October 4**. On the due date it shows
  **Due today**, as before.
- A heads-up is acknowledged separately. Dismissing or snoozing it hides that
  heads-up until the due date, and the due-day reminder still appears.
- At local midnight the open page relabels the rows (tomorrow's heads-up
  becomes **Due today**) without waiting for the next check.
- The choice is saved with the other reminder settings in this browser (0089)
  and follows open tabs.
- Nothing else changes: the default request, response shape, events, limits,
  and the in-page-only delivery boundary (decision 0042) stay the same.

## Example

Rent is due Friday and the setting is *From 2 days before*. On Wednesday the
reminder reads **Due Friday, …**; on Thursday **Due tomorrow**; on Friday **Due
today**. Dismissing it on Wednesday hides it until Friday, when it appears once
more as **Due today**.

## Request and data path

1. `workspace-reminders.js` adds `task_lead_days=N` to
   `GET /api/v2/workspaces/{id}/reminders` only when the setting is not *On the
   due date* and the category includes tasks. The default URL is unchanged.
2. `workspace_api.py` validates `task_lead_days` as an integer from 0 to 7 and
   returns 422 when `local_date + N` would pass 9999-12-31, like the week
   agenda's range guard.
3. `WorkService.reminder_candidates` selects unfinished, visible tasks with
   `due_date BETWEEN :local_date AND :last_day`, applies the priority filter,
   orders by `due_date, created_at, id`, and keeps the limit of five tasks
   (plus five events) with the same `has_more` meaning. The response still
   carries only `id`, `title` and `due_date`.
4. The browser compares each `due_date` with the `local_date` it sent. A later
   due date gets the label from `Intl.DateTimeFormat` (formatted in UTC so the
   calendar day never shifts) and the occurrence key
   `task:<id>:<due date>:before`. A task due that day keeps
   `task:<id>:<due date>`.
5. At local midnight the expiry timer drops yesterday's tasks, rebuilds each
   remaining task's label and key for the new date, rechecks dismissals and
   snoozes, and then polls.
6. Stored keys accept the `:before` suffix. A heads-up key stops mattering at
   the start of its due date, so it is dropped from storage after that. The
   stored `taskLead` setting must be one of the four option values.

## Why it is structured this way

- **The server stays time-zone free.** It filters a bounded date range from the
  viewer's own `local_date` (decision 0033). The label is locale text, so the
  browser derives it; the response shape and contract tests are unchanged.
- **One heads-up key per due date.** "Dismiss" on a heads-up means "noted,
  remind me on the day". A key per day would ask again every day for a week.
  Reusing the due-day key would make one dismissal silence the due day too.
- **Relabel at midnight locally.** Without it, the heads-ups still on screen
  would keep yesterday's labels and `:before` keys until the next response, and
  dismissing one in that window would record a key that has already expired.
  Dismissed or snoozed heads-ups return with that response, which the timer
  requests straight away.
- **No index or migration.** The query already scans one workspace's tasks for
  a date, and the week agenda uses the same unindexed range. Decision 0036 sets
  the threshold for adding one.

Rejected: a server-computed label or `days_until` (needs a time zone and changes
the response), a separate upcoming list with its own limit (new response shape),
date arithmetic in SQL (parameter type ambiguity, differs from the week agenda),
and storing the setting on the server (decision 0042). See decision 0043.

## Validation evidence

- PostgreSQL (`tests/test_reminders.py`): the due range at leads 0, 1, 2 and 7
  (yesterday and day 8 excluded), due-date order before creation time,
  completed, private and other-workspace tasks excluded, the observer and owner
  views, priority with a lead, the five-task limit with `has_more`, and the
  service and endpoint validation (−1, 8, 1.5, empty, `9999-12-31` with lead 1
  in any category; lead 0 identical to no parameter; 401 and 403 unchanged).
- Chromium (`tests/test_reminder_heads_up_browser.py`, `en-US` locale, fake
  clock):
  - labels and keys for due today, tomorrow, 2 and 7 days ahead, and the
    relabel and rekey at midnight while the next response is held;
  - a dismissed and a snoozed heads-up each return as **Due today** under the
    due-day key, and the expired `:before` key leaves storage;
  - the parameter is sent only when needed, survives a reload, and follows
    another tab's change.
- `test_untrusted_reminder_storage_fails_safe[hostile]` now also plants
  `taskLead: "999"` and a `task:…:after` key; both are discarded.
- All three Chromium cases fail on the 0089 code. Removing the midnight rekey
  fails the first; removing the `taskLead` restart check fails the third.
- Builder runs: 38 reminder, persistence, reopen and login reminder tests, and
  24 layout, dark-mode, phone/axe, Firefox/WebKit smoke and preview tests
  passed; ruff, format and pyright 1.1.407 were clean.

## Limitations

- One acknowledgement per heads-up: after dismissing a Monday heads-up for a
  task due Sunday, there is no separate "day before" reminder on Saturday.
- The five-task limit is applied before the browser hides dismissed items, so a
  long lead with many dismissed heads-ups can push a later task off the list;
  "More matching items are available in Work items." then appears. This already applied to due-day tasks.
- Reminders still appear only inside an open, visible FlowPilot page.
- The weekday label follows the browser's language.

## Next increment

Browser/OS notifications and closed-app delivery stay a separate roadmap item
that needs a service worker, a push provider review and generic notification
text (decision 0042).

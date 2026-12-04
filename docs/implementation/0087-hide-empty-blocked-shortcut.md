# Implementation 0087 — Show View blocked tasks only when something is blocked

Today always showed **View blocked tasks** ([0050](0050-today-blocked-tasks.md)),
even in a workspace where nothing was blocked. Pressing it then opened an empty
list. The 0079 walkthrough listed this as the next rough edge.

## Changed behavior

- On Today, the button appears only when at least one task the viewer can see
  is blocked: any of their own tasks, or a task shared with the workspace.
  Another member's private blocked task never makes it appear.
- It stays hidden while the first check is loading, so it never flashes and
  then disappears. While Today reloads in the same workspace (after Start,
  Block, Resume or Complete), it keeps its last state until the new answer
  arrives, so it does not blink.
- Blocking a task in Today makes the button appear after the list reloads.
  Resuming the last blocked task hides it. If the button had keyboard focus
  when it was hidden, focus moves to the **Today** tab instead of the page.
- Its ID, name, enabled rules and the list it opens are unchanged.
- No API, migration, setting, dependency or Content Security Policy changed.

## Example

Sam opens Today in a new workspace: one task is due, and the button is
absent. Sam starts the task and then blocks it. Today reloads, the check
finds the blocked task, and **View blocked tasks** appears. Resuming it hides
the button again.

## Request and data path

Each Today load (not a "Load more") in `loadWork()` also sends
`GET /api/v2/workspaces/{id}/work-page?limit=1&task_status=blocked`, the same
endpoint and filter the button opens, with one row. The server applies
membership and visibility (`visibility = 'workspace' OR creator_id = viewer`)
as for the full list, so "shown" means "the list would not be empty right now".
`loadBlockedShortcut()` stores the answer, and `syncBlockedShortcut()` applies
it.

- A version counter, bumped by `clearTodayLists()`, drops late answers. That
  covers an earlier workspace, a different view, sign-out, and a Today denial.
- A 401 signs out as usual.
- A 403 clears Today like its other lists ("Today is unavailable…").
- Any other failure shows the button (fail open), which is how it behaved
  before this change. The list it opens reports its own errors.

## Why it is structured this way

- **A separate one-row check, not Today's data.** Today's `/work-due` list
  holds only tasks due by today. Blocked tasks with no due date or a later one
  would be missed, and 0050 exists to reach exactly those.
- **No new API field or endpoint.** A count on `/work-due`, or a new endpoint,
  would change the API contract for a show/hide decision. The existing
  filtered page already gives the right answer under the right authorization.
  `limit=1` asks only "is there one?".
- **Fail open.** The button is navigation, not authorization. Hiding it after
  a brief outage would remove the only shortcut while the list itself might
  work. Authorization still happens on the server when the list loads.

## Validation evidence

`tests/test_today_blocked_browser.py` (Chromium):

- The button is hidden with only another member's private blocked task. It
  appears after Block in Today, disappears after Resume, and appears when the
  teammate shares their blocked task. It opens that task.
- It stays hidden while the check is held. Switching to a workspace with no
  blocked task keeps it hidden after the first workspace's late answer arrives.
  Switching back shows it.
- A 503 check fails open and the button still opens the list. A 403 check
  shows "Today is unavailable…". A check that answers after Today was denied
  cannot bring the button back.
- When the button is hidden while focused, focus moves to the Today tab.
- A 401 from an earlier workspace's check is ignored; a 401 from the current
  check signs out (added after the independent audit).

All five fail on the code before this change.
`test_work_sorting_browser.py::test_sort_visibility_persistence_and_reset` now
blocks one task first, because the button needs one, and waits for the button.
`test_login_browser.py::test_today_opens_blocked_tasks_across_work_filters`
waits for the button. Both now match the `limit=20` list request, not the
check.

## Limitations

- The answer is taken when Today loads. A task blocked in another tab, or by
  another member, shows the button on the next Today load.
- There is no index on task status, so with nothing blocked the check reads
  the workspace's visible rows, as the full list does. That is fine at pilot
  scale.
- Today sends one more small request per load.

## Next increment

Pilot feedback from the first invited friends decides the next workflow
polish.

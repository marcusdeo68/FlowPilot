# Implementation 0094 — Keep keyboard focus when a work change is denied

When the server refuses a work change with 403 (access changed) or 404 (the
item is gone), the page clears the work list and explains why. Until now it did
not say where keyboard focus should go. The control that held focus, such as a
row's **Delete task** or **Start task** button or **Undo completion**, was
removed or hidden, so focus fell to the page body. A keyboard or screen-reader
user then had to find their place again. The independent audit of #96 (0092)
found this; it is FP-071.

## Changed behavior

- In **Work items**, after a refused **Delete task** or **Delete event**, a row
  status button (**Start task**, **Complete task**, **Cancel task**…), **Undo
  completion**, a task editor save, **Create project**, or an event, sharing,
  checklist or evidence action, focus moves to **Retry work list**.
- In **Today** or **Schedule**, a 403 shows "Today is unavailable. Refresh your
  workspaces to try again." (or Schedule), and focus moves to **Refresh
  workspaces**, the step the message names. A 404 there moves focus to **Retry
  work list**.
- If the person had already moved focus to a control that is still visible,
  for example the **Workspace name** box while a delete was pending, focus
  stays there.
- The messages, the list clearing and the server's decisions are unchanged.

## Example

A pilot user opens **Delete permanently…** on a canceled task in one tab. In
another tab they delete the same task. Back in the first tab they choose
**Delete task**. The server answers 404, the list clears, the status reads "This
item is no longer available. Refresh the work list.", and focus is on **Retry
work list**. Pressing Enter reloads the list.

## Request and data path

This is a browser-only change. Every denied work write in `workspace.js` (and
the events, sharing and checklist modules through their `deny` callbacks) calls
`clearDeniedWork(status)`:

1. On 403, `clearWorkspaceWriteHint()` drops the cached role, so write controls
   do not return on reload.
2. `clearDeniedFocus(status)` handles a 403 in Today or Schedule by clearing
   those views; otherwise the work list is cleared and **Retry work list** is
   shown.
3. New: `focusAfterDenied()` runs last. If focus is on the body, on a
   disconnected element, or inside a `[hidden]` element, it focuses **Retry work
   list** when shown, otherwise **Refresh workspaces**.

## Why it is structured this way

- **One helper at the shared exit.** Ten callers share `clearDeniedWork`, and all
  had the same defect. Fixing it there fixes them all, and new callers inherit it.
- **Only when focus was lost.** A background load (opening a saved task) or a
  person who moved elsewhere keeps their focus. Moving focus they placed would
  be its own accessibility bug.
- **Why `[hidden]` as well as `isConnected`.** **Undo completion**, the task
  editor and the event and share forms are hidden, not removed. Chromium can
  report a just-hidden element as `document.activeElement` until it fixes focus
  up, so checking only `isConnected` would miss them.
- **`clearDeniedFocus` is about views.** Despite its name it decides whether
  Today or Schedule is cleared, not keyboard focus, so it is left unchanged.

## Validation evidence

- New Chromium tests:
  - `tests/test_work_deletion_browser.py`: a denied delete, for 403 (route
    fulfilled) and 404 (the real server, after deleting the item behind the
    page's back), shows its exact message, removes the confirmation and focuses
    **Retry work list**; after Retry, a 403 shows the row without write
    controls and a 404 shows "No work items yet.". A further test checks that
    focus moved to **Workspace name** during a pending delete stays there.
  - `tests/test_task_reopen_browser.py`: **Start task** 404, and **Undo
    completion** 403 and 404, focus **Retry work list**; **Undo completion** 403
    in Today focuses **Refresh workspaces**.
- Two existing tests in `tests/test_login_browser.py` gained a focus assertion
  and nothing else: `test_today_clears_all_lists_on_denied_task_write` (Start
  task, Edit task) and `test_work_clears_cached_project_names_on_denied_write`
  (Start task, Edit task, Create project).
- On `11eadd7`, without the fix, 11 of these 12 cases fail on their focus
  assertion. The twelfth checks that focus already moved elsewhere stays put,
  which already held. All 12 pass with the fix.

## Limitations

- No real-device or screen-reader pass yet (FP-009). Firefox and WebKit run
  only the smoke suite in CI, not these tests.
- Focusing **Refresh workspaces** scrolls to the top of the page, where that
  button is. That is intended, because the message names it.
- A conflict, a server error or a lost response was not covered here;
  [0096](0096-status-change-failure-focus.md) handles it for status changes.

## Next increment

Delete a single Private inbox source that no task uses as evidence (from 0092).

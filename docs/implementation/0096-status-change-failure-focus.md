# Implementation 0096 — Keep keyboard focus when a status change fails

[0094](0094-denied-change-focus.md) decided where keyboard focus goes when a
work change is refused (403 or 404). The independent audit of #98 found the
remaining case: a status change that conflicts (409), fails on the server (5xx)
or loses its response. The page kept the row, disabled its buttons and showed
**Retry work list**, but the button the person pressed had been disabled while
the request ran. Chromium moves focus off a disabled control to the page body,
and Firefox leaves it on the disabled button. Either way a keyboard or
screen-reader user lost their place. This is FP-072.

## Changed behavior

- After a 409, a 5xx or a lost response from **Start task**, **Complete task**,
  **Block task**, **Resume task**, **Cancel task** or **Reopen task**, in Work
  items, Due tasks, a saved task or Today, focus moves to **Retry work list**.
- The same applies to **Undo completion**, and to a row's **Cancel event** in
  Schedule and Events.
- If the person had moved focus to another visible, enabled control while the
  request ran, for example the **Workspace name** box, it stays there.
- The messages ("This task changed. Refresh the work list…", "Could not confirm
  the update…", and their event versions), the disabled row, Retry's behaviour
  and every server decision are unchanged. 403 and 404 behave as in 0094.

## Example

A pilot user tabs to **Start task** on "Fold laundry" and presses Enter while
the connection drops. The page says "Could not confirm the update. Refresh the
work list before trying again." and focus is now on **Retry work list**, so
pressing Enter again reloads the list. It shows the task as active, because the
server did apply the change before the response was lost.

## Request and data path

Nothing new is sent. In `workspace.js`:

1. `changeTaskStatus` and `reopenTask` already handled 409, 5xx and network
   errors by setting `taskUpdate = "refresh"` and showing Retry. Each now ends
   that branch with `focusRetryWork()`.
2. `focusRetryWork()` focuses **Retry work list** only when `focusLost()` is
   true: the focused element is missing, the body, disconnected, inside a
   `[hidden]` ancestor, or disabled.
3. `focusAfterDenied()` from 0094 now uses the same `focusLost()` check.

In `workspace-events.js`, `mutate` gets a `focusRetry` option. After a 409, 5xx
or lost response it sets `paused`. In its `finally` block, after
`syncControls()`, it calls `focusRetry()` when the event editor is closed, which
is the case for a row's **Cancel event**.

## Why it is structured this way

- **Retry, not the row.** After a 409 the row still exists, but every button in
  it stays disabled until the list reloads. Retry is the step the message names,
  and it matches 0092's delete.
- **Not `focusAfterDenied`.** That falls back to **Refresh workspaces** when
  Retry is hidden, which is right only for a denied Today or Schedule. Here
  Retry is always shown.
- **After `syncControls()` for events.** While an event write is pending,
  `syncWorkControls` makes Retry `inert`, and an inert control ignores
  `focus()`. The `catch` block runs before the lock is released, so focusing
  there silently does nothing. A mutation test confirms this.
- **`:disabled` counts as lost.** Chromium already moves focus to the body, but
  Firefox keeps it on the disabled button, where a keyboard user is stuck. The
  check also makes 0094's `focusAfterDenied` slightly broader, and its tests
  still pass.
- **Only status actions.** The task and event editors, sharing, checklists,
  **Create project** and **Edit event** each need their own focus target, for
  example the editor's **Cancel** or **Close**. Retry is inert only while the
  event editor or the sharing dialog is open. They are FP-073.

## Validation evidence

- `tests/test_status_failure_focus_browser.py` (10 Chromium cases):
  - `test_failed_status_change_focuses_retry` for **Start task** and **Undo
    completion**, each with a real 409, a mocked 503, and a lost response (the
    server applies the change and the browser sees a network error). Each checks
    the message, that Retry is focused, and that Retry then shows the server's
    state;
  - `test_failed_status_change_in_today_focuses_retry` (**Complete task**, 503);
  - `test_failed_cancel_event_focuses_retry` in Schedule (a real 409 after the
    event changed) and Events (a lost response);
  - `test_failed_status_change_leaves_focus_moved_elsewhere`, the guard.
- With the previous `workspace.js` and `workspace-events.js`, the 9 focus cases
  fail and the guard passes. Moving the event focus into the `catch` fails both
  **Cancel event** cases.
- Also in this change: the `pg_proc` lookups in `tests/test_note_deletion.py`
  and `tests/test_work_deletion.py` now filter on the current schema, as the
  0095 test does, so a second schema on the same database cannot break them.
- Builder runs are listed in the pull request.

## Limitations

- Chromium only. Firefox and WebKit run only the smoke suite in CI (FP-009),
  so the `:disabled` branch is not exercised by a browser that keeps focus on a
  disabled button.
- Pressing **Retry work list** reloads the list and hides Retry, so focus falls
  to the body again. A successful in-place status change does the same. Both
  were verified while building this change and are recorded in FP-073.
- Focusing Retry can scroll the page below a long Today list. That is intended,
  as for delete.

## Next increment

FP-073: decide and test where focus goes after pressing Retry, after a
successful status change, and after a failed editor, sharing, checklist or
**Create project** write.

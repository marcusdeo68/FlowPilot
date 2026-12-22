# Implementation 0066 — Reopen finished tasks and undo a completion

A completed or canceled task can now be reopened. It always returns to
**open**; its earlier status is not restored.

- **Reopen task** appears on every completed or canceled row. Filter Work items
  by **Completed** or **Canceled** to find them.
- **Undo completion** appears under the work list right after **Complete
  task** succeeds, and reopens that task even when its row has left the list
  (Today, Due tasks, or a status filter). It stays until the list reloads for
  another reason, another status change happens, or you switch workspace or
  view or sign out. There is no timer.
- **Who.** Reopening follows the status-change rule: any owner or member who
  can see the task. Observers and read-only sessions get 403; another member's
  private task stays 404.
- The cancel confirmation now reads "Cancel this task? You can reopen it later
  from Work items."

Completing straight from **open** was not part of this change. It came later, in
[0142](0142-one-click-complete.md).

## Example

Sam's shared task "Water plants" repeats weekly and is due today. Sam starts it
and chooses **Complete task** by mistake. The row leaves Today, the next
"Water plants" (due in a week) is created, and the page says "Task completed.
The next one is due …". Focus moves to **Undo completion**. Sam chooses it:
the task is open again with a new version, and the page says "Task reopened.
Its next occurrence stays in your list, so this one no longer repeats." The
row no longer shows **Repeats weekly**; next week's task still does. The
history of today's task gains `status_changed` (completed to open) and
`details_changed`, both by Sam at the same version.

## Request and data path

1. **Rules** (`work.py`). `TASK_TRANSITIONS` gains `"completed": ("open",)` and
   `"canceled": ("open",)`. The page reads this table, so rows show **Reopen
   task** without a second copy of the rule.
2. **The unfinished set.** Before this change, code used the keys of
   `TASK_TRANSITIONS` to mean "statuses that still need doing", because only
   unfinished statuses had moves. Now finished statuses have a move too, so a
   new constant, `UNFINISHED_TASK_STATUSES = ("open", "active", "blocked")`,
   replaces every such use:
   - `ChecklistService._write`: finished tasks' checklists stay read-only.
   - `WorkService.list_due_page` and its deadline cursor: Due tasks, Today, and
     the Schedule deadline list.
   - `WorkService.reminder_candidates`: reminders.
3. **Reopening** (`WorkService.change_status`). It reuses
   `POST /work/{id}/transitions` with `{"target":"open","expected_version":n}`.
   Under the task's row lock (`FOR UPDATE`) it checks the version and the move,
   then:
   - **Detach.** If the task is repeating and its next occurrence already
     exists (a row whose `recurrence_previous_id` is this task), the same
     UPDATE also clears `repeat_unit`, `repeat_interval`, and `repeat_day`, so
     there is one version bump.
   - It appends `status_changed`, plus `details_changed` at the same version
     when the rule was cleared.
   - The response is a `TransitionResult` with `next_occurrence: null`.
4. **Editing** (`WorkService.edit_task`). A new or changed rule on a task whose
   next occurrence exists returns 409 `SeriesContinued`: "This task already
   created its next occurrence. Change the repeat rule on that task." Stopping
   the rule (`repeat: null`) and editing other fields still work.
5. **Browser** (`workspace.js`).
   - `changeTaskStatus` records `undoState` (workspace, task ID, the version
     returned by the completion, and whether it repeated) and shows Undo
     **after** calling `loadWork`, because `loadWork` runs `clearWork`
     synchronously, and `clearWork` hides Undo.
   - `reopenTask` needs no row. It refuses to run if the workspace changed or
     anything else is pending (the same locks as the row buttons: a status
     change, a checklist write, or an open editor). A 409 hides Undo, says "This
     task changed. Refresh the work list…", and offers **Retry work list**.
   - After a successful reopen the list reloads, and focus moves to the
     reopened row's first button when it is shown.
   - The task editor recognizes the `SeriesContinued` detail and says "This
     task already has its next occurrence. Choose Does not repeat, or change
     the rule on that task.", with **Save changes** still enabled.

## Why it is structured this way

- **Reopen to open, not to the previous status.** The previous status is
  recorded in history but is not part of the task row. Open is always valid,
  and the person can start or block the task again in one click.
- **Why reopening detaches the rule.** Completing a repeating task creates its
  next occurrence, and the unique predecessor link allows only one. If the
  reopened task kept its rule, completing it again would need a second
  successor: the unique index would refuse it, and the completion would fail
  with 409. Clearing the rule keeps the series on the existing next occurrence,
  so completing the reopened task is an ordinary completion. A canceled task,
  or one due 9999-12-31, has no successor, so reopening it keeps its rule.
- **No race.** Successors are inserted only while their predecessor's row is
  locked, and the reopen holds the same lock, so the existence check cannot
  miss a successor created at the same time.
- **An explicit unfinished set.** "Has a move" and "still needs doing" were the
  same set only by accident. Naming the second one stops finished tasks from
  reappearing in Today and reminders, or getting editable checklists, the day
  they gained a move.
- **Undo without a timer.** A timed toast is hard to reach by keyboard or
  screen reader. A plain button that stays until the context changes is easier
  to use and simpler to reason about; the version check makes a late undo
  safe.

## Validation evidence

- `tests/test_task_reopen.py` (PostgreSQL): the unfinished set and the move
  table; reopening completed and canceled tasks (version, history as a set at
  one version, open to open, stale version, open to completed); observers,
  read-only sessions, outsiders, another member's private task, and a member
  reopening the creator's shared task; events staying canceled; a finished task
  leaving `/work-due`, `/work-due-page`, its cursor, and `/reminders`, with
  checklist writes refused, then returning after a reopen; the detach (rule
  cleared, `details_changed`, successor unchanged, no second successor, the
  series continuing from the successor); a canceled task and a 9999-12-31 task
  keeping their rule; `SeriesContinued` with the exact detail; two concurrent
  reopens (one success, one `VersionConflict`).
- `tests/test_task_reopen_browser.py` (Chromium): Undo in Today with focus and
  the exact request body; the detach message and rows; **Reopen task** with the
  Completed filter and on a canceled row; the cancel confirmation text; an
  Undo conflict; Undo hidden on a view change and another status change, and
  disabled while the editor is open; the editor's `SeriesContinued` message;
  axe, layout, and CSP checks at 360 and 414 px.
- The existing status, recurrence, checklist, reminder, page, schedule, export,
  and phone suites pass unedited.

## Limitations

- **Completing from open** needed **Start task** first until
  [0142](0142-one-click-complete.md).
- **A detached series ends with its next occurrence.** If that occurrence is
  canceled, the series ends. To restart it, reopen the canceled occurrence: it
  keeps its rule.
- **Overdue repeats.** Completing an overdue daily task creates a successor
  that is also overdue; after Undo, both appear in Today.
- **Undo is per page.** It reopens only the latest completion made on this
  page, and is gone after a reload.

## Next increment

A week agenda in Schedule. See [STATUS](../STATUS.md).

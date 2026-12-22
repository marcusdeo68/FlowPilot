# 0142 - Complete a task in one click

The circle beside a task now completes it with one press, and **Undo completion** appears
beside a message that names the task. The owner approved this on 2026-12-22.

| Task is | The circle | Its name for screen readers |
|---|---|---|
| open or active | completes it | "Complete task: Water the plants" |
| blocked | resumes it (active) | "Resume: Water the plants" |
| completed or canceled | is a mark, not a button | none |

- Pressing the circle never opens the details panel. **Start task** is still there, under
  **More actions**, because Active still says what someone is working on. An open task has
  **Complete task** there too.
- The message is "Completed: Water the plants", then the next date for a repeating task, or
  where the task went when the default list hides it (0105a).
- **Undo completion** reopens the task, also after its row has left the list. As in
  [0066](0066-reopen-finished-tasks.md) it returns to **open**, even if it was active: the
  earlier status is in the history, not on the task, and one press on **Start task** restores
  it. The Help page says so.
- After a completion, focus goes to Undo. After Undo, or after resuming on the circle, it
  goes to that row's circle.

## Example

Sam has four tasks due today and double-clicks the first circle by mistake. "Water the plants"
is completed and its row leaves, so "Post letter" moves under the mouse. The second click is
ignored. The page says "Completed: Water the plants" with **Undo completion** beside it. The
task's history has one new event, `status_changed` from `open` to `completed`.

## Request and data path

1. **Rule** (`work.py`). `TASK_TRANSITIONS["open"]` gains `"completed"`. That is the whole
   server change. The page reads the same table.
2. **Change** (`WorkService.change_status`, unchanged). Role, visibility, the row lock, the
   version check, the audit event, the next occurrence and the detach on reopen never looked at
   "active", so they apply as they did. The event records the real earlier status; no active
   step is invented.
3. **Page** (`workspace.js`). The circle calls `changeTaskStatus` with `quick` set, which keeps
   the details shut and sends focus to the circle or Undo. Conflicts (409), denials (403, 404),
   failures and lost answers take the same paths as before.
4. **One press, one change.** `quickPress` remembers the last press on a circle or on Undo. A
   listener ignores another press of the same kind in the same place (within 24 px) while the
   change and its reload run, for 500 ms after the page shows the result, and when the system
   counts it as part of a double click. For the keyboard, "same place" is wherever the page put
   the focus. Holding Enter down never repeats on a circle or Undo. A press anywhere else
   always counts, so ticking off several tasks quickly works. After a refused or uncertain
   answer the guard ends, so **Retry work list** works at once (0096).

## Why it is structured this way

- **Blocked to completed stays refused.** Blocked means something is in the way. The
  **Blocked tasks** view and the history rely on that word, the commitment rules
  (`domain.py`) also require unblocking first, and no other place offered the move. It costs
  one more press, on the same circle, and the history then shows when the task was unblocked.
- **A guard by place and time, not a longer lock.** Disabling the buttons only covers the
  request. The danger comes after it, when the next row is already under the mouse. Without the
  guard, real second clicks completed a second task, and a second Enter undid the first.
- **No timer on Undo.** It stays until the list reloads for another reason, as in 0066.

## What assumed that a completed task had been active

Every use of a task status, the audit table and the migrations were searched.

| Place | Finding |
|---|---|
| Due, Today, week, reminders, AI duplicate check, checklists | use `UNFINISHED_TASK_STATUSES`; no change |
| Recurrence and reopening | look only at the target status and the rule; no change |
| History and export | show the stored `from_status`; "open to completed" is a new pair of old values |
| Database | the checks limit values, not their order, and no trigger reads a status order; no migration |
| AI quality report and evaluation | never read task statuses |
| Legacy local API and its dashboard | separate commitment rules, unchanged; commitments still complete only from active |
| Demo pictures (`docs/demo`) | the circle looks the same at rest |

## Validation evidence

- `tests/test_one_click_complete.py` (PostgreSQL): the whole move table; one version and one
  history event; stale and repeated requests; observer, read-only, outsider, wrong workspace
  and another member's private task; blocked refused, then resumed and completed; lists,
  reminders and checklists; a repeating task, its undo and the series after it; a completion
  racing a completion, a start and a cancel.
- `tests/test_one_click_complete_browser.py` (Chromium): the circle for each status, the
  message, Undo, focus and the closed panel; second clicks after 0 to 400 ms, and after 0 to
  900 ms on a slow connection; a slow system double click; Undo and a blocked circle clicked
  twice; Enter, a held Enter and Space; taps at 360 px with the longest title and axe; 403,
  404, 409, 503 and a lost answer.
- With each part of the guard removed in a scratch copy, those tests fail.

## Limitations

- Undo does not restore **active**, and covers only the last completion on the page.
- A deliberate second press at the same spot within half a second is ignored; press again.
- After a completion the list reloads from its first page, as before, so a long list that was
  extended with **Load more** starts again at the top.
- A double click on **Start task** in the details can still complete the task, because
  **Complete task** takes its place. That was so before this change.
- Not checked with a real screen reader, in Safari or Firefox, or on a real phone.

## Next

The visual redesign (0135) restyles the message and the rows. **Cancel task** could use the
same named message with Undo.

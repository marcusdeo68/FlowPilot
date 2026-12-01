# Implementation 0064b — Recurring tasks

A task with a due date can now repeat daily, weekly, or monthly, every 1–99
units. Completing it creates the next occurrence in the same transaction. Lists
show **Repeats weekly** or **Repeats every 2 weeks**.

- **The task creator** sets, changes, or stops the rule, in the New task or
  Edit task editor or through the API.
- **Anyone who may complete the task** (any owner or member who can see it)
  triggers the next occurrence by completing it.
- **Canceling** ends the series. Nothing is created for a non-repeating task.
  Since [0066](0066-reopen-finished-tasks.md), reopening a canceled task
  restarts it with its rule.

## Example

Sam creates "Pay rent", due 2027-01-31, Repeat **Monthly**, with two checklist
steps. Alex, a member, completes it. The response's `next_occurrence` is a new
open task "Pay rent", due 2027-02-28, created by Sam, with **Checklist 0/2**.
Its history has one `created` event by Alex. When that one is completed, the
next is due 2027-03-31: the rule remembers the 31st.

## Request and data path

1. **Storage.** Migration `0018_task_recurrence` adds four `work_items` columns:
   `repeat_unit`, `repeat_interval`, `repeat_day` (the monthly anchor day), and
   `recurrence_previous_id`.
   - A CHECK allows either no rule, or a complete rule on a task with a due
     date: unit in daily/weekly/monthly, interval 1–99, and an anchor day only
     for monthly rules. Explicit `IS NOT NULL` tests stop a half-cleared rule
     from slipping through as a NULL (accepted) CHECK result.
   - A partial unique index on `(workspace_id, recurrence_previous_id)` allows
     at most one successor per task.
   - The link has no foreign key: leaving a workspace can delete a private
     predecessor while a successor that was later shared survives.
   - The downgrade is refused (SQLSTATE 23514) while any rule or link exists.
2. **API.** `POST /work` and `PATCH …/task-details` accept `repeat`. Stored work
   returns `repeat` (unit and interval only). The transition response is a
   `TransitionResult`: the stored work plus `next_occurrence`. See
   [API contracts](../API_CONTRACTS.md#recurring-tasks).
3. **Editing** (`WorkService.edit_task`). Like priority and project, an omitted
   `repeat` keeps the current rule and `null` stops it. A rule with no due date
   is `InvalidRepeat` (422). A new or changed rule on a finished task is 409.
   The rule is part of the no-op comparison. The anchor day is kept when the
   rule stays monthly and the due date is unchanged, even if the interval
   changes. Otherwise it is taken from the new due date.
4. **Completion** (`WorkService.change_status`), in one transaction:
   1. Lock the task row (`FOR UPDATE`), check the version and that the
      transition is allowed. A retry fails here on the version check (since
      [0066](0066-reopen-finished-tasks.md), `completed` can move to `open`).
   2. Update the status and append `status_changed`.
   3. If the target is `completed` and a rule is set, compute the next date
      (`recurrence.next_due`). If it is after 9999-12-31, stop.
   4. `recurrence.insert_next_occurrence` copies the row with
      `INSERT … SELECT` (status `open`, version 1, the new due date, the
      predecessor link, `checklist_done` 0, and `checklist_total` counted from
      the step rows), then copies the steps unchecked, in order.
   5. Append `created` for the successor, with the completer as actor.
   An `IntegrityError` from the unique index rolls back the completion too and
   maps to 409. `WorkService.transition` keeps returning plain stored work for
   internal callers.
5. **Your data.** The export includes `repeat` on each task (format version 1).
   The series link and anchor day are internal and never exported. Leave and
   workspace delete need no change: successors are ordinary rows, and their
   steps are deleted with the other steps.
6. **Browser.** The task editor has **Repeat** and **Every** after Task
   priority. Both are disabled while Due date is empty, and clearing the due
   date clears the rule, so saving sends `repeat: null`. An edit sends `repeat`
   only when it changed. When a completion returns `next_occurrence`, the page
   reloads the list with "Task completed. The next one is due YYYY-MM-DD.".
   The reload runs `clearWork`, which resets the pending status change and the
   checklist module, so no control stays disabled. The sharing review has a
   **Repeats** row.

## Why it is structured this way

- **Create on completion, not on a schedule.** No background job or clock is
  involved, and the next task exists only after someone finished the last one.
- **Date-only arithmetic from the stored due date.** The result does not depend
  on the server's or the viewer's time zone. There is no catch-up: completing a
  long-overdue daily task creates one next task, not one per missed day.
- **A stable predecessor link instead of a (series, date) key.** Due dates are
  editable, so a date-based key would conflict falsely. The row lock and
  version check stop duplicates; the unique link is the database backstop if
  some future path skips them.
- **The copy keeps the creator.** Only the creator edits the task definition,
  so the series stays theirs even when someone else completes it.

## Validation evidence

- `tests/test_task_recurrence.py`: date arithmetic (daily, weekly, interval 99,
  year rollover, month-end clamping, leap days over four years, overflow);
  setting, keeping, and stopping rules; the due-date rule; invalid bodies;
  creator-only edits; finished tasks; the copied fields, creator, visibility,
  steps, evidence, and history; the anchor across a title edit; cancel,
  non-repeating, and overflow; a resubmitted completion; two concurrent
  completions (one success, one `VersionConflict`, one successor); the unique
  index; a planted successor rolling back the completion (and 409 over HTTP);
  the CHECK; the share preview and stale share; leave and workspace delete;
  the guarded downgrade and an empty round-trip.
- `tests/test_my_data.py`: the export includes `repeat` but not the link.
- `tests/test_task_recurrence_browser.py` (Chromium): the editor rules, a
  monthly task completing from Jan 31 into Feb 28 with **Checklist 0/2**, every
  control enabled afterwards (with an open checklist panel on the replaced
  row), editing and stopping the rule, the share review, and axe and layout
  checks at 360 and 414 px.

## Limitations

- **Departed creators.** A shared series whose creator left continues under
  that creator; nobody can then change its rule or checklist steps.
- **No catch-up and no end date.** The series ends only when it is canceled or
  the rule is stopped.
- **Each completion creates at most one successor.** Reopening finished tasks
  came later, in [0066](0066-reopen-finished-tasks.md): reopening a task whose
  next occurrence exists clears its rule, so the series stays on that
  occurrence.

## Next increment

Continue the pilot roadmap in [STATUS](../STATUS.md).

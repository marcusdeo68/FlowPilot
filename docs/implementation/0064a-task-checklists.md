# Implementation 0064a — Task checklists

A task can now hold an ordered checklist of up to 50 short steps. Lists show
progress as **Checklist done/total** in All work, Due, Today, the Schedule
deadline list, and the saved task.

- **The task creator** adds, renames, and deletes steps while the task is
  unfinished.
- **Any owner or member who can see the task** checks or unchecks steps. This
  is the same rule as changing its status.
- **Observers and read-only sessions** see the steps with disabled checkboxes.

## Example

Sam creates a private task "Plan trip" and adds three steps: "Book train",
"Pack bag", and "Water plants". The row reads `task · open · Checklist 0/3 ·
Private`. Sam shares the task: the sharing review lists the three steps.
Alex, a member, opens **Checklist 0/3** and checks "Book train". The row now
reads **Checklist 1/3**, and the task's history gains a `checklist_changed`
event by Alex, with no step text.

## Request and data path

1. **Storage.** Migration `0017_task_checklists` adds the
   `task_checklist_steps` table (workspace, task, ID, position, text, done) and
   two counts on `work_items`: `checklist_total` and `checklist_done`.
   - A CHECK keeps the counts within 0–50, keeps done within total, and keeps
     the counts at zero on items that are not tasks. The step table has no kind
     rule of its own; the service only adds steps to tasks.
   - The step text has its own CHECK: 1–200 characters after trimming.
   - Steps reference their task by `(workspace_id, work_id)`, with no cascade,
     so every delete path removes steps explicitly.
2. **API.** `/api/v2/workspaces/{workspace}/work/{task}/checklist` has GET, POST
   (add), PATCH `/{step}` (rename), POST `/{step}/check`, and POST
   `/{step}/delete`. Every write sends `expected_version` and returns the task
   and its steps. See [API contracts](../API_CONTRACTS.md#task-checklists).
3. **One transaction per write** (`checklists.ChecklistService`):
   1. Resolve the membership and lock the task row (`FOR UPDATE`).
   2. Check that it is a task, the creator rule, the version, and that the task
      is not finished.
   3. Change one step, looked up by workspace, task, and step ID together.
   4. In one UPDATE, recompute both counts from the step rows, bump the
      version, and return the row.
   5. Append `checklist_changed` to the task history.
   A change that changes nothing (the same text or the same checked state)
   returns the current record and writes nothing.
4. **Sharing.** The share preview reads the step texts under the same row lock.
   Any checklist change bumps the version, so an older review is refused with
   409.
5. **Your data.** The export lists each visible task's steps. Leaving deletes
   the steps on the member's private tasks and keeps them on shared tasks.
   Deleting a workspace deletes all its steps.
6. **Browser.** `workspace-checklist.js` adds a **Checklist** toggle to task
   rows that have steps, or that the viewer may add to. Each step is a checkbox
   with a label. The creator also sees Rename, Delete, and a **New step**
   field. After a write it updates the row's version in place, so the
   **Edit task** and status buttons keep working, and it restores focus to the
   field, checkbox, or Rename button. A 409 offers **Retry work list**.
   - Checklist controls are disabled while a status change, the task editor,
     or a sharing or event dialog is pending, because those can replace the
     row. Status buttons are disabled while a checklist write is pending.
   - Every write releases its pending state on every exit. If the row was
     replaced meanwhile, the page asks for a refresh instead of staying locked.
   - Opening the panel adopts the returned version and progress when only the
     checklist changed. If other fields changed too, it asks for a refresh, so
     the row's buttons never send stale details.

## Why it is structured this way

- **Recompute, don't increment.** The counts are always derived from the step
  rows inside the locked UPDATE. A retried or racing request cannot drift
  them, and the CHECK constraint catches any bug that tries.
- **The task row is the lock and the version.** Steps have no version of their
  own. Every change goes through the task, so stale tabs, share reviews, and
  task edits all see one version number.
- **Checking follows the status rule.** Ticking a step is progress on the work,
  like starting or completing it. Changing what the steps say changes the task
  definition, which only the creator can edit.
- **History stays metadata-only.** As with task edits, audit rows record who
  changed the checklist and when, never the text.

## Validation evidence

- `tests/test_task_checklists.py` (PostgreSQL): the contract, versions, counts
  and history; no-op writes; roles (observer, read scope, non-creator,
  outsider, private task, cross-task step, non-task); invalid bodies including
  control characters, line separators, and a lone surrogate; the 50-step limit
  and its CHECK; counts equal to the step rows; two racing adds; finished
  tasks; the share preview and stale share; rollback when history fails; the
  guarded downgrade (refused by steps, and by `checklist_changed` history
  alone after every step is deleted) and an empty round-trip.
- `tests/test_my_data.py`: the scenario adds steps. Export includes them, leave
  removes only the private task's steps and keeps the owner's
  `checklist_changed`, and workspace delete leaves no step rows.
- `tests/test_task_checklist_browser.py` (Chromium): a keyboard flow with focus
  checks, the conflict and retry, the share preview, a member who can check
  but not edit, a read-only session, and axe plus layout checks at 360 and
  414 px. Audit regressions: a tick attempted during a held status change
  (controls disabled, list released afterwards), a write whose row is replaced
  in flight, controls disabled while the task editor is open, and the panel
  refreshing the row's version and progress.

## Limitations

- **No reordering.** Steps keep the order they were added.
- **Departed creators.** If the creator leaves, nobody can rename, add, or
  delete steps on their shared tasks. Members can still check them.
- **Finished tasks are frozen.** Completed or canceled tasks keep their steps
  as they were.
- **Deleted step text is gone.** It is not kept in history or anywhere else.

## Next increment

0064b: recurring tasks. Completing a repeating task creates the next one, with
its checklist reset.

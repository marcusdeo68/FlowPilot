# Implementation 0092 — Delete a canceled private task or event permanently

A task or event made by mistake could only be canceled. It then stayed in
**Work items**, in exports, and in its history for as long as the workspace
existed. [0091](0091-delete-archived-notes.md) added permanent deletion for
archived notes and named this as the next step.

## Changed behavior

- In **Work items**, each canceled task or event that you created and that is
  still private offers **Delete permanently…**. Open, active, blocked, completed
  and scheduled items do not, so an item is always canceled first, as a note is
  archived first.
- Shared items never offer deletion, even to their creator. Other members may
  rely on them and on their history.
- **Delete permanently…** opens a confirmation inside the row:
  - for a task, "Delete this task permanently? This cannot be undone. Its
    checklist and history are deleted. Sources stay in your Private inbox.",
    with **Delete task** and **Keep task**;
  - for an event, "Delete this event permanently? This cannot be undone.", with
    **Delete event** and **Keep event**.

  Focus starts on **Keep**. **Keep** or Escape closes it and returns focus. Only
  one confirmation is open at a time, and the rest of the list waits until it
  closes. It never repeats the item's title.
- **Delete task** removes the item, its checklist steps, its evidence links and
  its history. The list reloads, the status reads "Task deleted." (or "Event
  deleted."), and focus moves to **Work view**.
- Sources linked as evidence stay in **Private inbox**. A suggestion that
  created the task stays **Accepted**, and the inbox now reads "Accepted. Its
  task was deleted." with no **Open saved task** button.
- Read-only sessions and observers see no delete buttons, as before.

## Example

A pilot user creates a private task "Call <dentist>" in the wrong workspace,
adds two checklist steps and links a pasted reminder as evidence. They cancel
it, choose **Delete permanently…**, then **Delete task**. The task, both steps,
the evidence link and all of its history are gone, and their export no longer
contains it. The pasted reminder is still in
their Private inbox.

## Request and data path

1. `workspace.js` sends `POST /api/v2/workspaces/{ws}/work/{id}/delete` with
   `{"expected_version": n}` and the CSRF token. The request counts toward the
   account-wide write limit.
2. `workspace_api.py` validates the body (`ExpectedVersion`: a strict integer
   ≥ 1 and nothing else; otherwise 422).
3. `WorkService.delete_work` runs in one transaction:
   1. Resolve the caller as an active owner or member with write scope.
   2. Lock the item (`FOR UPDATE`) through the usual visibility check, so
      another person's private item is 404.
   3. Refuse a shared item created by someone else (403), a stale version
      (409), and a commitment, a shared item, or an item that is not canceled
      (409).
   4. Insert a `work` erasure grant naming the item. The database trigger
      checks that it is a canceled private task or event, that the grant's user
      created it, and that they are still an active owner or member.
   5. Clear `task_proposals.work_id` for the suggestion that created it. The
      suggestion keeps its state, version and history.
   6. Delete the item's `evidence_links`, `task_checklist_steps` and
      `audit_events`, then the item, then release the grant.
4. The route returns 204. The browser reloads the list.

Migration `0024_work_deletion`:

- adds the nullable `erasure_grants.work_id`, the `work` scope, and a check
  that only `work` grants name an item;
- adds a `work` branch to `check_erasure_grant()` and `guard_history_delete()`.
  The member, workspace and note branches are copied unchanged from 0023, as
  decision 0013 asks. The `work` branch checks `TG_TABLE_NAME` in its own `IF`
  before reading `audit_events` columns, the lesson from 0091. It also
  re-checks that the item is still a canceled private task or event when each
  history row is deleted, so a grant cannot outlive a concurrent reopen or
  share even if a caller forgot the row lock. The `note` branch lacked this
  re-check until [0095](0095-delete-inbox-sources.md) (FP-070);
- replaces the `task_proposals` check "accepted exactly when it names a task"
  with "names a task only when accepted", so an accepted suggestion can outlive
  its task. The downgrade refuses while any such suggestion exists.

## Why it is structured this way

- **Cancel first.** Deleting from an active list would be one mis-tap away on
  a phone. The server enforces it as a state rule, not just a hidden button.
- **Private only.** A private item was never visible to anyone else, so
  deleting it cannot remove something another member relied on. Shared items
  and their history belong to the workspace, as in 0062a.
- **Tasks and events, not commitments.** The browser cannot create
  commitments, so there is no path to test. They can be added once they have a
  user interface.
- **Keep the suggestion's decision.** Deleting the suggestion would let the
  same source be suggested again as if it were new, and its history records a
  review that happened. Keeping it accepted with no task is honest.
- **A catalog test.** `test_work_item_foreign_keys_are_all_handled` lists every
  table that references `work_items`. A future table that does must be handled
  here, or that test fails.
- **Recurrence needs no change.** `recurrence_previous_id` is not a foreign
  key. Deleting an occurrence leaves its neighbours alone, and completing the
  previous occurrence again creates a new one.

See decision 0045.

## Validation evidence

- PostgreSQL (`tests/test_work_deletion.py`, 10 tests):
  - the HTTP lifecycle: 401; 403 for outsiders, read-only sessions and
    observers; 404 for the workspace owner, other workspaces and unknown IDs;
    422 bodies; 409 for open, active, completed and stale tasks, scheduled
    events and the creator's shared item; 403 for someone else's shared item;
    204 for tasks and events;
  - afterwards the item, history, evidence, share preview, share, list and
    export no longer find it, while a sibling and its history are untouched;
  - sources stay, the accepted suggestion keeps its state, version and
    history with `work_id` cleared, and suggesting again returns it;
  - the foreign-key catalog guard and the new `task_proposals` check;
  - recurrence: deleting a next occurrence lets a later completion create one;
  - service order: commitments, other creators, someone else's private item,
    a stale version;
  - grant guards: an open, shared, commitment, unknown or other workspace's
    item, another user, a creator who became an observer, a deactivated
    creator and a missing target are refused; the `work` target check; under a
    valid grant, a sibling's history, an update, `note_events`, a truncate, and
    the item's own history after it is reopened or shared in the same
    transaction stay append-only; an unreleased grant fails at commit. Removing
    the re-check or the role rule fails these tests;
  - races: delete against reopen, share and a second delete leave exactly one
    winner;
  - a migration round trip to `0023_note_deletion` and back, and a refused
    downgrade while an accepted suggestion has no task.
- Chromium (`tests/test_work_deletion_browser.py`, 8 tests): the keyboard and
  focus flow with a hostile title and list locking, an event, a stale delete, a
  lost response that keeps navigation locked, a rate-limited retry, a read-only
  member, the inbox wording, and a 360 px phone with axe. Removing the 429
  branch or the focus hand-off fails its test.
- Four migration-head assertions now name `0024_work_deletion`; nothing else
  in them changed. `test_workspace_browser_event_lifecycle_in_work_and_today`
  expected a canceled event to have no buttons; it now expects exactly one,
  **Delete permanently…**, so edit and cancel actions are still checked absent.
- Builder runs: 337 related PostgreSQL tests (note deletion, my data,
  suggestions, inbox, note suggestions, recurrence, checklists, sharing,
  evidence privacy, feedback, write and request limits, storage); all 212
  Chromium, Firefox and WebKit browser tests; the hosted image rehearsal
  (`alembic heads` shows `0024_work_deletion`, smoke checks before and after
  the migration); ruff, format and pyright 1.1.407 clean.

## Limitations

- Only canceled private tasks and events, and only by their creator.
- A refused delete (403 or 404) left keyboard focus on the page body until
  [0094](0094-denied-change-focus.md).
- There is no undo.
- Sources stay until their owner leaves or deletes the workspace. There is no
  way yet to delete a single source.

## Next increment

Delete a single Private inbox source that no task uses as evidence, which
would let a person fully remove a pasted request made by mistake.

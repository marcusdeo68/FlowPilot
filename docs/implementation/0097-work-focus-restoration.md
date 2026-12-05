# Implementation 0097 — Restore keyboard focus after a work list refresh

[0096](0096-status-change-failure-focus.md) moved focus to **Retry work list**
after an unconfirmed status change. Using Retry then hid the focused button.
Successful status changes could also replace the focused row or remove it
from the current filter. Both cases left keyboard users at the page body.

## Changed behavior

- A successful **Retry work list**, **Retry saved task** or **Retry saved
  event** focuses the current list heading. If the read fails again, focus
  returns to Retry or, for a denied Today or Schedule read, **Refresh
  workspaces**.
- After **Start task** and other successful task status changes, focus moves
  to the updated row's first enabled action, usually **Edit task**. If the
  current view excludes the task, focus moves to the heading. **Complete
  task** still offers and focuses **Undo completion**, which returns focus
  to the reopened row or the heading after it reloads.
- **Cancel event** focuses the heading in Schedule or Work items. In Events,
  the row can remain with **Delete permanently** as its only action.
- A visible, enabled control that the person focused while waiting keeps
  focus. A response for a previous workspace or view cannot move it.

## Request path and design

The signed-in workspace still sends its versioned status change and fetches
the existing list or saved-item endpoint when needed. In `workspace.js`, the
Retry and status-change callers opt into focus restoration. An in-place task
update restores focus after replacing the row and synchronizing controls.
The list and saved-item loaders restore focus after their generation check
and after rendering, so they can find the new row by work ID. On failure they
use the same recovery controls as [0094](0094-denied-change-focus.md) and
[0096](0096-status-change-failure-focus.md). In `workspace-events.js`, the
row's **Cancel event** opts in through its existing reload callback.

Today and Schedule have companion reads. If one returns a 403 first,
the shared denial handler clears the list and can restore focus to
**Refresh workspaces** while the primary read is still pending.

The heading has `tabindex="-1"`. Code can focus it and announce the current
list, and it stays out of the normal Tab sequence. A canceled event can no
longer be edited. The heading keeps focus away from its destructive action.

For example, pressing Enter on **Reopen task** in the Completed filter
removes that row. Focus lands on **Work items**, from which the user can
continue through the filters or list.

## Validation and next increment

The Chromium regressions exercise Retry recovery and repeat failure,
focus moved while a read is pending, in-place task updates, Today reloads,
filtered-out tasks, saved tasks, and event cancellation in Schedule and
Events. Thirteen cases reach their new focus assertion and fail with the
unchanged UI from `cdb2497`. A separate test holds the main Today read so
the blocked-task read can be denied first. The existing 0094 and 0096 denial
and failure cases still apply.

FP-073 remains open for failed task and event editor saves, sharing
confirmation, checklist writes, project creation, and event-detail loads.
This increment uses Chromium coverage. Real devices and a screen-reader
pass remain FP-009 in [the status tracker](../STATUS.md).

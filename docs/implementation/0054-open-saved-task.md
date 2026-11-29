# Open a saved task from its inbox suggestion

Choose **Open saved task** after accepting a suggestion or when revisiting an
accepted source in Private inbox. Work items opens that task with its current
title, status, evidence, and the actions available to the viewer. Choose
**All work** in the Work view selector to return to browsing.

For example, accept “Reserve a room” and later rename the task “Book room 204.”
The original suggestion still says “Reserve a room.” Opening the saved task
shows “Book room 204,” even if someone has since created another task titled
“Reserve a room.”

Acceptance records the task ID on the proposal. The browser uses that ID for
a session-bound read of `GET /api/v2/workspaces/{workspace_id}/work/{work_id}`.
The service checks the viewer's current membership and work visibility. The
workspace reuses its existing task row so edits, transitions, evidence, and
sharing follow the same rules as in the work list.

The saved task has its own temporary option in the Work view selector. This
keeps the result independent of the first page, list filters, and search.
Leaving the view invalidates outstanding task reads. If a read fails, the
viewer can retry it without submitting the proposal again.

The [synthetic browser walkthrough](0049-workspace-demo.md) exercises acceptance,
direct navigation, and source evidence against PostgreSQL. The shortcut applies
to accepted manual task suggestions. The next hosted check is to repeat the
workflow with separate synthetic accounts in Railway staging.

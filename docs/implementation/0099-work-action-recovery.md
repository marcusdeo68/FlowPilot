# Implementation 0099 — Keyboard recovery after work actions fail

Four signed-in workspace actions temporarily disable the button, field or
checkbox that started a request. Chromium can leave focus on the page body
when the request fails. Each action now focuses the control that carries out
its recovery, provided the user has lost focus. This completes the cases
listed under FP-073 in [the tracker](../STATUS.md).

| Action and response | Keyboard recovery |
| --- | --- |
| Confirm sharing conflicts or the result is uncertain | Close sharing review, then Retry work list |
| A checklist write conflicts or the result is uncertain | Retry work list, including when the task row was replaced |
| A checklist write fails validation | The add or rename field, restored checkbox, or originating delete button |
| Create project finds a duplicate name | New project name |
| Project creation cannot be confirmed | Refresh workspaces |
| Edit event cannot load its details | Edit event again |
| The event details have a newer version than the row | Retry work list |

For example, checking a step after a collaborator changed the task sends its
previous version to the existing checklist endpoint. On a conflict the panel
restores the saved checkbox state, locks the stale list, and focuses Retry.
After a validation error the panel remains editable. A replaced checkbox is
found by its existing ID once the controls have synchronized.

Each handler chooses its destination after its request and control updates.
The existing generation or workspace checks discard stale responses, and
the focus check from [0096](0096-status-change-failure-focus.md) preserves
an active usable control. A failed read or ambiguous write still requires the
person to initiate the displayed recovery action.

## Validation and remaining work

Four Chromium regressions reached their focus assertions and failed on
`83bb6a9`. Coverage includes a real version conflict during sharing and
checklist updates, duplicate project names, an uncertain project write,
event detail load errors and stale versions, and validation failures across
the four checklist actions. The real-device and screen-reader pass remains
tracked under FP-009. The next product increment follows the
[pilot roadmap](../ROADMAP.md#stage-8--hosted-portfolio-pilot).

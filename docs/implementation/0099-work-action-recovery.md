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

## Example

Checking a step after a collaborator changed the task sends its
previous version to the existing checklist endpoint. On a conflict the panel
restores the saved checkbox state, locks the stale list, and focuses Retry.
After a validation error the panel remains editable. A replaced checkbox is
found by its existing ID once the controls have synchronized.

## Request and data path

No request changes. Each handler already knew the outcome; it now picks a
focus target once its controls are re-enabled:

- `workspace-sharing.js`: after a 409 or uncertain confirm, the `finally`
  block re-enables **Close sharing review** and focuses it. Closing the review
  then hands focus to **Retry work list**, as before.
- `workspace-checklist.js`: `write()` takes the control that started the
  request (`correction`). A conflict or uncertain result focuses Retry through
  `focusRetry`; a validation error refocuses the correction, looking a
  re-rendered checkbox up again by its ID.
- `workspace.js`: **Create project** remembers `projectName` (409) or
  **Refresh workspaces** (uncertain) and focuses it after `syncWorkControls()`.
- `workspace-events.js`: `openExisting` focuses Retry when the loaded details
  are newer than the row, and the **Edit event** button that started the load
  when the load fails.

## Why it is structured this way

Each handler chooses its destination after its request and control updates,
because a disabled or inert control cannot take focus. The existing generation
or workspace checks discard stale responses, and the `focusLost()` check from
[0096](0096-status-change-failure-focus.md) preserves an active usable control.
The target is always the control that performs the recovery the message names.
A failed read or ambiguous write still requires the person to start the
displayed recovery action; nothing retries automatically.

## Validation evidence

- With the previous JavaScript, 7 Chromium cases fail on their focus
  assertions: `test_stale_checklist_offers_retry`,
  `test_rejected_checklist_write_focuses_correction` [add, rename, delete], and
  in `tests/test_login_browser.py` the stale event draft, project creation and
  sharing review tests. The `check` case passes on the base too, because the
  old revert already refocused the box; it guards that behaviour.
- Existing tests were strengthened, not weakened: their `click()` steps now
  assert focus and use the keyboard.
- Follow-up from the #103 audit: `tests/test_recovery_focus_browser.py` adds a
  503 and a lost response for **Confirm sharing** and for a checklist check
  (all 4 fail on `83bb6a9`), and guards that leave focus a person moved to the
  sharing heading or the work heading in place. Removing the `focusLost()`
  check in `workspace-sharing.js` or in `focusRetryWork()` fails its guard.

## Limitations

- Chromium only; the real-device and screen-reader pass remains tracked under
  FP-009.
- A checklist conflict locks the whole stale panel, so focus moves to Retry
  even if the person had moved to another step, because that step is now
  disabled.

## Next increment

FP-073 is closed. The next product increment follows the
[pilot roadmap](../ROADMAP.md#stage-8--hosted-portfolio-pilot).

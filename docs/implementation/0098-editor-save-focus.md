# Implementation 0098 — Keep keyboard focus after an editor save fails

Task and event editors disable Save while sending a draft. Chromium can move
focus to the page body during that request. After a failed save, the editor
now checks focus once its controls become available again.

If Save is available, the editor focuses it. If the response requires a fresh
read, the editor focuses **Cancel** for tasks or **Close event editor** for
events. Activating that control focuses **Retry work list**. A person who
already moved focus to another usable control keeps their place.

For example, another tab might update an event while its editor is open.
The versioned PATCH returns 409. The draft remains visible, and a keyboard
user can press Enter on Close, then Enter on Retry to read the current event.

The request uses the existing create or versioned update route. Each
editor uses its generation check to ignore an obsolete response. After
synchronizing controls, it uses the focus check introduced in
[0096](0096-status-change-failure-focus.md) and chooses the recovery action
from the actual state of Save. This also covers a task rate limit and an
event validation error, both of which permit another save.

## Verification and remaining work

Both stale-save Chromium tests failed on the focus assertions at `5906074`.
The browser tests also cover recoverable errors and moving focus during a
pending save. Real-device and screen-reader validation remains FP-009.
FP-073 continues with failed sharing confirmation, checklist writes,
project creation, and event-detail loads in [the tracker](../STATUS.md).

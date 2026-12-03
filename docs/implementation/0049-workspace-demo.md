# From a workshop request to a private task

This walkthrough follows one synthetic request through a signed-in local
FlowPilot workspace. You can browse the screenshots here or try the same
sequence in the [interactive preview](0040-local-workspace-preview.md).
Each screen appears in light mode and, since
[0072](0072-dark-mode.md), in dark mode as well.

### 1. Find the request on Today

Under **Recent pending reviews**, select **Reserve a room for the workshop**.
The agenda task above it is already open. The room request still needs a decision.

![Today shows the agenda task, a planning session, and the pending room request.](../demo/today.png)

![The same Today view in dark mode.](../demo/today-dark.png)

### 2. Check what was asked

The private source asks for space for twelve people. Read the excerpt, then
choose **Accept and create task**. You can also edit the suggestion and save
your changes, or dismiss it.

![Private inbox shows the request for twelve seats and the controls for accepting or dismissing the suggestion.](../demo/review.png)

![The same source details in dark mode.](../demo/review-dark.png)

### 3. Find the task in Work items

Choose **Open saved task**. The room task is **open** and **Private**.
The user can now schedule it, start it, or review it for sharing.
Choose **View source evidence** on the task to read the original room request.

![The accepted private task shows the original room request in its expanded source evidence.](../demo/task.png)

![The same task and source evidence in dark mode.](../demo/task-dark.png)

### Reproduce the demo

The preview seeds a manual source and requests a pending suggestion using
the signed-in session in its disposable PostgreSQL schema. The interactive
run stops on Today so the visitor can make the decision. The headless run
clicks through the same controls and checks the accepted proposal's source
ID, the resulting task in Work items, its stored title and visibility, and
the original excerpt displayed on that task.

With the [preview prerequisites](0040-local-workspace-preview.md) running,
use these settings in PowerShell to regenerate the panel captures:

```powershell
.venv\Scripts\python.exe -m playwright install --only-shell chromium
$env:FLOWPILOT_INTERACTIVE_PREVIEW = '0'
$env:FLOWPILOT_CAPTURE_PREVIEW = '1'
.venv\Scripts\python.exe -m pytest -q --basetemp .tools\demo-preview-temp tests/workspace_preview.py
```

Chromium writes six PNGs under `.tools/preview-images`: `today.png`,
`review.png`, and `task.png`, plus a `-dark` copy of each. The capture calls
Playwright's `page.emulate_media(color_scheme=...)` before each screenshot, so
the light images are explicitly light and the dark ones use the
`prefers-color-scheme: dark` styles; the panel and data are otherwise
identical. Capturing does not change what the test asserts. Copy the six
files into `docs/demo/` to publish them.

The published copies show synthetic data from one run on 2026-12-02 (0076).
Dates reflect the time of capture. Live Railway sign-in and provider imports
remain separate pilot milestones.

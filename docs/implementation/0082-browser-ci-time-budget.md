# Implementation 0082 — Browser CI time budgets

Both browser jobs in Quality can run for up to 20 minutes. Each initializes
PostgreSQL and installs the browser engines and their system dependencies.
The Chromium job runs the full browser suite and headless workspace preview.
The separate Firefox and WebKit job runs the focused smoke test.

## What happened

- The Chromium install took 9 minutes 26 seconds at `92f663b`. The package
  manager spent most of that time downloading system libraries. Pytest
  started with seconds left in the 10-minute job, then GitHub canceled it
  and skipped the preview. The retry on the same revision passed.
  [Canceled run on main](https://github.com/marcusdeo68/FlowPilot/actions/runs/47167205128/job/144470447169)
- Another runner reached the job limit during the install and skipped both
  pytest steps.
  [Canceled run on PR #85](https://github.com/marcusdeo68/FlowPilot/actions/runs/47245090143/job/144746223375)
- A successful run of the browser workflow ran 162 Chromium tests in 319
  seconds and the preview in just over two seconds.
  [Successful run on PR #85](https://github.com/marcusdeo68/FlowPilot/actions/runs/47246081957/job/144763567743)
- The Firefox and WebKit installer spent about 9 minutes 53 seconds in its
  step. GitHub canceled the job during system package downloads and skipped
  the smoke test.
  [Canceled smoke job on PR #86](https://github.com/marcusdeo68/FlowPilot/actions/runs/47252978691/job/144773130686)

## How the budget works

GitHub's job timer includes setup and test execution. For example, a
9-minute-26-second install followed by 5 minutes 19 seconds of Chromium
tests takes 14 minutes 45 seconds before the preview, initial setup or
cleanup. A 20-minute budget covers that observed combination with time for
the other steps. The test commands still determine whether the job passes.
[GitHub Actions workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idtimeout-minutes)

## Verification

Compare the parsed workflow with the previous revision and verify that only
the two job timeouts differ. In Quality, verify both Chromium pytest steps and
the Firefox and WebKit smoke test complete. A run with fast downloads verifies
the workflow. Confirm the timing mitigation on the next slow setup and record
the longest step and its result under [FP-067](../STATUS.md#open-issues-and-verification-gaps).

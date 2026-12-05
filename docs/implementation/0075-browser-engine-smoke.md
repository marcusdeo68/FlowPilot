# Implementation 0075 — Browser engine smoke tests

The Quality workflow runs a small signed-in workspace smoke test in
Playwright's Firefox and WebKit engines. The Chromium job continues to run
the existing full browser suite, including the same smoke test as a baseline.

## Workflow

Each engine opens the workspace in dark mode and completes the normal
sign-in flow through the synthetic HTTPS identity provider. The test
creates a workspace and a task through the browser. It checks the
task creation response and sees the task after a reload. It then changes the
browser preference to light and checks the computed page background.

The smoke test selects the engine through the existing sign-in fixture.
That fixture serves the same PostgreSQL workspace API, redirects, and
cookie-protected browser routes for each engine. Keeping these requests
real exercises browser behavior around redirects, cookies, CSRF, and CSS.
The Chromium suite retains its more detailed request-header assertions.

For example, WebKit must complete the synthetic redirect and start a
session before the task editor can save anything. Reloading then tests
that the task came from PostgreSQL and that the browser still
renders the workspace with the chosen color scheme.

## Run locally

Use the disposable PostgreSQL project and test URL from
[0013](0013-local-postgres-tests.md). Install the browser builds for the
locked Playwright release into a separate cache:

```powershell
uv sync --locked --extra dev --extra browser
$env:FLOWPILOT_BROWSER_TESTS = '1'
$env:FLOWPILOT_ALT_BROWSER_SMOKE = '1'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.tools/playwright-cross-browser'
uv run --no-sync playwright install firefox webkit
uv run --no-sync pytest -q tests/test_workspace_browser_smoke.py
```

The Ubuntu job also installs the operating system dependencies with
`playwright install --with-deps firefox webkit`. The Chromium baseline runs
when `FLOWPILOT_ALT_BROWSER_SMOKE` is unset. In that mode pytest collects
only the Chromium cases, so it reports no skipped Firefox or WebKit cases.
The smoke file also covers [stale task editor keyboard recovery](0101-cross-browser-editor-recovery.md).
The verification results are recorded in [STATUS](../STATUS.md).

## Coverage limits

These are desktop smoke tests on Playwright's bundled browser engines.
The full suite still centers on Chromium. Real Safari and iOS, manual
screen-reader review, and physical-device behavior remain open under
FP-009. Expand the alternate-engine coverage when a pilot issue calls for it.
See [Playwright's browser guide](https://playwright.dev/python/docs/browsers).

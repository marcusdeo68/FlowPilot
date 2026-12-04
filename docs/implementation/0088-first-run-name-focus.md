# Implementation 0088 — Keep the first-run name out of the way of typing

Since [0060](0060-first-run-onboarding-and-joining.md), a new user's workspace
name box is prefilled with **My workspace** once the workspace list loads and
turns out to be empty. On a slow load, such as a Railway cold start, someone
could click or tap the still-empty box, and the list could arrive after that
but before their first keystroke. The default was then written into the focused
box with the caret at the end, and their typing was appended to it:
"My workspaceBook club". The same
race made one browser test fail intermittently (FP-065).

## Changed behavior

- When the list arrives, the default is written only if the name box is empty
  and **not focused**. A focused empty box means the person is about to type,
  so it stays empty and what they type becomes the whole name.
- Otherwise nothing changes:
  - an unfocused empty box still gets **My workspace**, so one click still
    creates it;
  - typed text is never overwritten;
  - read-only sessions and failed loads get no prefill;
  - the welcome text still shows.
- No API, ID, label or CSP change.

## Example

Ana opens FlowPilot for the first time while the hosted app is waking up. She
taps the name box straight away. The list arrives after she taps the box but
before her first keystroke. The box stays empty, she types "Book club", and
Create workspace makes "Book club".

## Request and data path

`start()` checks the session and then calls `loadWorkspaces()`, which fetches
`GET /api/v2/workspaces?limit=100`. When the response is empty and the session
can write, `loadWorkspaces()` shows the welcome and, since 0088, prefills the
name only if `document.activeElement !== nameInput`. The name box stays enabled
while the list loads, so the guard is about attention, not about disabling the
field.

## Why it is structured this way

- **Focus is the guard.** The existing check `!nameInput.value` protected text
  that had already been typed, but not the moment between focusing and typing.
  Disabling the box during the load would have blocked fast users. A
  placeholder instead of a value would have broken 0060's one-click create.
- **Test helpers wait for a readiness signal.** `open_workspace` waited only for
  the static "Workspaces" heading, which appears before the list loads. The new
  `wait_for_workspace_list` helper waits until **Refresh workspaces** is visible
  and enabled. The page shows that button only after a list load finishes, and
  disables it while another load, a create, or another save that locks the
  workspace selector is running.
  `create_workspace_in_browser` now waits before filling and again after the
  create, so a following call cannot race the form reset and the reload.
  Playwright's `fill` focuses, selects and then inserts. The product fix alone
  closes the race, and the helper wait makes the tests independent of timing.

## Validation evidence

`tests/test_login_browser.py::test_first_run_prefill_respects_failures_typing_and_read_only`
has a new `focused` case. It holds the list request, focuses the empty box,
releases an empty list, and checks that the box stays empty and that typing
gives exactly "Trip planning". On the earlier code it fails with
"My workspace". The invitation lifecycle test now asserts the Accept decision's
status before waiting for the workspace read, so a failed decision reports its
status instead of a 30-second timeout.

Builder runs: the new case fails on the earlier code and passes with the change. All browser tests passed (185, `pytest -m browser`), which covers every caller of the helpers. The FP-065 test passed 5 of 5 times on its own.

## Limitations

- If the person focuses the box and then leaves it empty, the default does not
  come back. The next list load, or a reload, suggests it again.
- FP-065's other symptom, a timeout after Accept invitation, is a separate
  cause. It is still open; the new decision assertion will show its status if it
  recurs.

## Next increment

Configurable in-app reminders (ROADMAP Stage 2).

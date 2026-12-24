# Implementation 0133 — Browser tests that lose a request's events

FP-065's second symptom was a browser test that timed out after **Accept invitation**. The
decision returned 200, but the test never saw `GET /api/v2/workspaces/{id}` for the joined
workspace. This note explains why that can happen while the page works, and fixes the test.
No product code changed.

## Cause

The test answered the workspace list once with `page.route(..., times=1)`. When a page's last
route expires, the Playwright client asks for interception to be turned off
(`Fetch.disable`). FlowPilot asks for the joined workspace as soon as it has the list, so both
happen within a few milliseconds:

1. Chromium announces the workspace request (`Network.requestWillBeSent`). Interception is
   still on, so Playwright stores the announcement and waits for the matching
   `Fetch.requestPaused`.
2. Playwright handles the expired route and sends `Fetch.disable`.
3. The request then goes straight to the server. No `requestPaused` comes, so Playwright
   never creates the request and drops its response (`CRNetworkManager`, Playwright 1.65.2).

The server answers and the page opens the workspace, but `expect_response` waits until it
times out. A busy computer widens the gap between steps 1 and 3.

## Changed behavior

- `list_no_workspaces` in `tests/test_login_browser.py` answers every workspace list with
  `[]` and stays installed. The lifecycle test uses it for both of its empty-list steps.
- If the lifecycle test ever times out there again, its message also says whether the page
  opened the workspace (`opened=True` means that only events were lost).

## Why it is structured this way

Keeping the route installed removes the switch-off, so there is nothing to race. A longer
timeout or a retry would not help, because the events never arrive. Checking only the
selected workspace would have dropped the test's check of the direct read's status.

## Example

A test answers a list with 503 once and waits for the error text before it clicks **Retry**:
`times=1` is fine, because the switch-off is over before the click. A test that answers a list
once and then observes the request the page sends by itself must keep the route installed.
Since [0148](0148-browser-test-races.md) the shared browser fixture keeps interception on, so
its tests no longer meet this switch-off.

## Validation evidence

- `test_accepting_reports_the_workspace_read_that_follows_an_empty_list` forces the order: a
  second DevTools session holds the workspace request until the list route has finished. With
  `times=1` in the helper it failed 2 of 2 times with the CI error, although its checks that
  the workspace opened had passed. With the route kept, it passes.
- Without forcing, 160 **Refresh workspaces** clicks on the real page with a one-time route
  lost the event 6 times. The workspace opened all 160 times. With the route kept, 219
  clicks lost none. 51 real accepts with a one-time route also lost none.
- In a minimal page without FlowPilot code, 1 of 366 tries lost the event.
- Forced on the page after the accept answer: focus, visibility, storage and online events,
  extra clicks and an invitation reload while the list was pending (the workspace was still
  requested), and 401, 404 and 503 answers to the list and to the direct read. Only a failed
  list stops the request, and the page then says "Could not load workspaces." or asks the
  person to sign in.

## Limitations

- The two recorded failures (2026-12-03 and 2026-12-21) kept no page state, so they cannot be
  proven to be this race. It gives the same symptom at the same line.
- The race is in Playwright and remains for any new test that observes a request sent right
  after a one-time answer. A review of the other tests that combine `times=1` or `unroute`
  with observed requests found no other that waits for such a request.
  `test_workspace_browser_opens_exact_review_from_today` checks that a request is *not* sent
  after a one-time 403, so a lost event there could hide a fault.
- FP-092 (accepting while a workspace deletion is pending) was found on the way. It is fixed
  in [0141](0141-invitations-during-deletion.md).

## Next increment

[0141](0141-invitations-during-deletion.md), which fixes FP-092.

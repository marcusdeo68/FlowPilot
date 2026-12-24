# Implementation 0148 — Two browser tests that depended on timing

Two browser tests failed now and then in CI although the page was right: one because a
Playwright route started too late (FP-097), one because two tabs were not in a fixed order
(FP-100). Tests only; no product code changed and no product fault was found.

## Cause

**FP-097.** Playwright intercepts requests only while a route is installed. The first route on
a page makes it ask Chromium to switch interception on. If the page has a backlog of work, it
can still send a request the old way for a few milliseconds after `page.route()` has returned,
and the real server answers it. A key press is handled ahead of that backlog, so a test that
adds a route and then presses a key can hit the gap. `times=1` matters only because its expiry
switches interception off, so the next route has to switch it on again.

**FP-100.** The test signs out in one tab, then changes a filter in a second tab to show that
it no longer saves the place. The second tab could still be loading. An answer that reached it
after the sign-out was a 401, so the tab correctly hid its workspace, and the click on
**Filters & search** waited for a control that would not come back.

## Changed behavior

- `keep_interception_on(context)` in `tests/browser_routing.py` installs one route that matches
  nothing before the context opens a page. The shared fixtures call it for Chromium, as do the
  tests that open a second person's browser and add routes there. No assertion was changed for it.
- `test_sign_out_forgets_the_place_and_another_tab_stops_saving` now fixes the order. It holds
  the second tab's background answers, waits until that tab has heard of the sign-out, and makes
  the choice. Then it lets the answers through and checks that the tab says the session ended,
  hides the workspace and still saves nothing. Every earlier assertion is kept.

## Why it is structured this way

- **One route for the whole test, not a wait after each `page.route()`.** Nothing tells a test
  when the page has made the switch. Without a switch there is no gap. It also covers the
  lines in `tests/` that use `times=1` without touching them.
- **`tests/test_session_browser.py` does not use it.** That file checks cross-site requests, and
  Playwright answers CORS preflights itself while a route is installed.
- **The two cross-site sign-in tests opt out** through the `login_browser_interception` fixture.
  They read the browser's own headers, and Playwright's `all_headers()` leaves out `Sec-Fetch-*`
  while a route is installed. The server still receives them: a comparison of links, form posts
  with a redirect, `fetch` and a cross-site `no-cors` post gave the same `Sec-Fetch-*`, `Origin`,
  `Referer` and cookie headers with and without a route. Its checks are tested as before.
- **The late 401 is tested, not avoided.** It is what a person with two tabs can meet.

## Example

A test completes a task, replaces the next status answer with a 404 and presses Enter on
**Undo completion**. On a slow runner the page is still drawing the new list. Before, Enter
could reach the server and undo for real, and the test then waited for an error that never came.

## Validation evidence

Playwright 1.66.0, Chromium.

| FP-097 measurement | Route added when needed | Interception kept on |
| --- | --- | --- |
| FlowPilot page, CPU slowed 6 times, helper off and on in turn | 5 of 41 missed | 0 of 39 missed |
| Small page, backlog of 100 tasks of 4 ms, CPU slowed 6 times | 5 of 25 missed | 0 of 25 missed |
| Small page, backlog of 200 tasks of 4 ms | 2 of 22 missed | 0 of 22 missed |
| Small page, backlog of 600 tasks of 1 ms | 0 of 28 missed | 0 of 29 missed |
| Small page, no backlog | 0 of 417 missed | 0 of 531 missed |

- The small-page rows count only requests sent after `page.route()` had returned. The misses
  were sent 2 to 13 ms after it.
- `test_a_new_route_catches_the_next_request_of_a_busy_page` fails without the helper (the real
  401 arrives instead of the test's 503). It forces a simpler order than CI's: the request leaves
  while `page.route()` is still waiting. It proves that interception is already on.
- FP-100: with the second tab's list answer held until after the sign-out, the old steps failed
  with the CI symptom (control found, "not visible"). The new test fails when the other tab ignores
  the sign-out (`detached`), and when sign-out does not clear the stored places.

## Limitations

- The CI failures kept no trace, so the causes are the ones that give the same symptom, not proof
  about those runs.
- A context that a new test creates itself needs the helper if it adds routes.
- `test_accepting_reports_the_workspace_read_that_follows_an_empty_list`
  ([0133](0133-one-time-route-events.md)) is now protected
  twice: by its kept route and by this helper. With a one-time route it still fails if the helper
  is off, and passes if it is on.

## Next increment

FP-101: a message shown inside a hidden panel.

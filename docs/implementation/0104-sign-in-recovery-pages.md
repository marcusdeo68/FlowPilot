# Implementation 0104 — Sign-in recovery pages

A sign-in problem used to end in a dead end. Two conflicts returned raw JSON
(`{"detail":"A login is already pending; retry after it expires"}`), and the
cancelled, failed, busy and unavailable pages had a heading and a sentence but
no way forward. A friend who pressed Back on the Auth0 page and chose **Sign
in** again saw JSON. This increment fixes FP-074, found by the 2026-12-09
pilot-readiness review.

## Changed behavior

| Situation | Status (unchanged) | Page now shows | Link |
| --- | --- | --- | --- |
| **Sign in** while a sign-in from the last 5 minutes is pending | 409 | "Sign-in already in progress" and what to do | **Sign in again** |
| **Sign in** while already signed in | 409 | "You're already signed in" | **Open FlowPilot** |
| Provider reports cancellation | 400 | "Sign-in cancelled" | **Sign in again** |
| Invalid or stale completion | 400 | "Sign-in could not complete" | **Sign in again** |
| Completion while a session exists | 409 | "Sign-in could not complete" | **Open FlowPilot** and **Sign in again** |
| Callback after the 5-minute pending sign-in expired, or already used | 400 | "Invalid sign-in callback" and what happened | **Sign in again** |
| Malformed completion request | 400 | "Invalid sign-in request" | **Sign in again** |
| Too many sign-ins starting | 429 | "Sign-in is busy" ("Try again later", since the limit can last up to an hour) | **Sign in again** |
| Identity or storage unavailable | 503 | "Sign-in unavailable" | **Sign in again** |

## Request and data path

`POST /api/v2/login` still checks the request origin first. It then returns
the `_page` HTML response for a session or a pending-sign-in cookie instead
of raising `HTTPException`. The completion handler already rendered pages; each
now appends a fixed link. The links are constants (`SIGN_IN_AGAIN`,
`OPEN_FLOWPILOT`) in `login.py`, so no request value reaches the page.

## Why it is structured this way

- **Same status codes.** Tests, logs and the security model treat these as
  conflicts and failures. Only the body changed, so nothing that counts
  statuses is affected.
- **No new behavior on conflict.** A new **Sign in** still does not replace a
  pending one. Replacing it would change the tested login-transaction rules,
  which deserves its own decision.
- **Links, not forms.** The pages keep `default-src 'none'`. A plain anchor
  is a navigation, which that policy does not restrict, and it cannot carry a
  cross-site request.

## Example

A friend on a phone chooses **Sign in**, then presses Back on the Auth0 page
and chooses **Sign in** again. The page says "Sign-in already in progress … wait
up to 5 minutes, then sign in again" and offers **Sign in again**.

## Validation evidence

- `tests/test_login_flow.py`:
  - `test_sign_in_conflicts_are_readable_pages` checks both 409s: HTML type,
    `no-store`, the CSP, the heading, the link, no `detail`, and no redirect;
    the pending cookie is untouched, and a later completion still signs in.
  - `test_failed_sign_in_pages_offer_a_way_forward_without_reflecting_input`
    checks the cancelled and failed pages and that a script-like marker in
    `error_description` and `state` never appears.
- `tests/test_signin_recovery_browser.py` (Chromium): Sign in, Back, Sign in
  shows the pending page and its link returns to the sign-in page; signing in
  from a second tab while signed in offers **Open FlowPilot**, which loads the
  workspace.
- `test_expired_callback_and_invalid_completion_offer_a_way_forward` (added
  after the #108 audit, finding F1) covers a callback whose pending cookie
  expired and a completion with the wrong content type.
- The existing status-code assertions in `tests/test_login_flow.py` and
  `tests/test_login_browser.py` pass unchanged.

## Limitations

- The pending page asks the person to wait up to 5 minutes; it does not cancel
  the pending sign-in.
- The pages are English only, like the rest of FlowPilot.

## Next increment

Daily home: remember the last workspace and view, and explain a task created
from Today that falls outside the list (FP-075).

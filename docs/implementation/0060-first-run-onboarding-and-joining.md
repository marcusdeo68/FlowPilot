# Implementation 0060 — First-run onboarding and joining

A new friend can now go from **Sign in** to their own workspace in a few
clicks, and join a shared workspace without hunting for their user ID.

## Changed behavior

- **Straight to the workspace.** After **Continue sign-in**, the browser goes
  straight to the workspace. The "Signed in / Open workspace" page is gone.
  The Continue button is focused, so Enter works.
- **First-run welcome.** With no workspaces and a write-enabled session, a
  welcome message explains that the first workspace is private. The name field
  is prefilled with **My workspace**, so one click creates it. Since
  [0088](0088-first-run-name-focus.md), the box is left empty if it already
  has focus when the list arrives, so the default never lands in front of
  typing.
- **One workspace.** A single workspace is selected automatically on every
  load. This already worked and now has a regression test.
- **Copy user ID.** The Invitations panel has a **Copy user ID** button with
  instructions. If copying is blocked, the ID is selected so it can be copied
  with Ctrl+C or Command+C.
- **Owner help.** The owner's **Invite user** form explains where the ID comes
  from and that the person must accept.
- **Pilot guide.** [PILOT_GUIDE](../PILOT_GUIDE.md) covers friend steps and
  the owner runbook.

## Example

Ana signs in for the first time, chooses **Continue sign-in**, and lands on
"Welcome to FlowPilot…" with **My workspace** already typed. One click creates
it. To join Sam's shared workspace, she chooses **Copy user ID** and sends the
ID to Sam. Sam pastes it under **Invite user**, and Ana accepts.

## Request and data path

1. `POST /api/v2/login/complete` sets the Strict session cookie on a `303` to
   `/api/v2/workspace` with `no-store`. Failures still return their pages.
2. The workspace shell loads `GET /api/v2/workspaces`. An empty list shows the
   welcome and the prefill, but only when the name field is empty.
3. Creating a workspace registers the profile, so the ID appears under
   Invitations.
4. **Copy user ID** calls `navigator.clipboard.writeText`. It falls back to
   selecting the text. A copy that finishes after sign-out is ignored.

## Why it is structured this way

- **The redirect is safe.** Browsers store `Set-Cookie` from a 3xx response
  before following it. The completion POST starts in the FlowPilot callback
  page, so the redirect chain is same-origin and the Strict cookie is sent. The
  earlier hop from Auth0 was a separate navigation. Chromium shows the landing
  request with the cookie and `Sec-Fetch-Site: same-origin`. The shell also
  holds no user data, so a browser that withheld the cookie would still work
  through its same-origin `fetch`.
- **The completion click stays.** Auto-submitting the callback form would need
  script on that page. Its CSP and decision 0019 forbid that.
- **The landing view stays Work items.** An empty Today has nothing to act on,
  while Work items offers **New task** right away.
- **No invite links.** A user ID is not a credential. It only lets an owner
  offer an invitation, which the recipient must accept. Bearer invite links
  would add a secret that could leak, plus expiry rules, with no benefit for
  ten or fewer friends.

## Validation evidence

- **HTTP:** completion returns `303` to `/api/v2/workspace` with `no-store`,
  `strict-origin`, no code or state in `Location`, and Strict HttpOnly
  `Path=/api/v2` cookie attributes. The callback button has `autofocus`. The
  hosted (HTTPS) test checks `Secure` on the 303.
- **Chromium:**
  - The redirect lands with the session cookie and `same-origin` fetch
    metadata.
  - First run creates **My workspace** in one click.
  - A single workspace is auto-selected.
  - The prefill is skipped on a load failure, keeps typed text, and is hidden
    for read-only sessions.
  - Copy works with permission and falls back when the API rejects or is
    missing.

## Limitations

- **Back button.** Back after signing in returns to the used callback URL,
  which shows "Invalid sign-in callback".
- **Browser coverage.** Only Chromium is tested (FP-009). Check Safari live.
- **Invitation delivery.** FlowPilot sends no invitation emails, by design.

## Next increment

Mobile layout and accessibility baseline.

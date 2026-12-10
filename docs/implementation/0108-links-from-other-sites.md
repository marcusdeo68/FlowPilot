# Implementation 0108 — Open FlowPilot from a link on another site

Clicking the FlowPilot address in webmail (for example Gmail in a browser) or
a chat web app returned `{"detail":"Same-origin browser request required"}`
with a 403. The workspace page, `/api/v2/workspace`, used the same Fetch
Metadata rule as the data routes and refused any request marked
`Sec-Fetch-Site: cross-site`. The `/` redirect kept that marking. Typed
addresses and bookmarks worked, so the owner's own testing never hit it. Every
invited friend following a link would have. This fixes FP-077, found by the
2026-12-09 first-run planning review.

## Changed behavior

- A top-level page load of `/api/v2/workspace` from another site now shows
  FlowPilot. The page then checks the session with its own same-origin
  requests: a signed-out visitor sees **Sign in**, and a signed-in one sees
  their workspace.
- Everything else is unchanged. The data and session routes (`/api/v2/me`,
  `/api/v2/session`, `/api/v2/workspaces/...`) still refuse cross-site
  requests. The shell still refuses a cross-site request that is not a document
  navigation (an embedded frame, a script or image load, a `fetch`), a foreign
  `Origin`, or a wrong host.

## Request and data path

`workspace_ui.py` calls `BrowserAuth.check_navigation` instead of
`check_origin(required=False)`. `check_navigation` in `session_routes.py`
accepts a `GET` with exactly one `Sec-Fetch-Site` of `cross-site` or
`same-site`, exactly one `Sec-Fetch-Mode: navigate` and exactly one
`Sec-Fetch-Dest: document`, if the host matches the configured origin and any
`Origin` header matches too. Any other request falls through to the existing
`check_origin` rule.

## Why it is structured this way

- **The shell holds no user data.** It is the same static HTML for everyone.
  The session cookie is `SameSite=Strict`, so the browser does not send it with
  a navigation from another site. Loading the shell this way reveals nothing and
  changes nothing.
- **The page's own requests are still same-origin.** After the shell loads,
  its `fetch` calls come from FlowPilot's own page, so they are marked
  `same-origin` and carry the cookie. The data routes keep their strict rule.
- **Only document navigations.** `frame-ancestors 'none'` and
  `X-Frame-Options: DENY` already stop framing. Refusing other request modes
  keeps the shell from being loaded as a subresource by another site.
- **Duplicate headers are refused.** An ambiguous header falls back to the
  strict rule.

## Example

A friend opens the welcome email in Gmail and clicks
`https://flowpilot-production-c03bef64.up.railway.app`. The browser follows
`/` to `/api/v2/workspace`, marked `cross-site`, `navigate`, `document`.
FlowPilot loads, sees no usable session, and shows **Sign in**.

## Validation evidence

- `tests/test_hosted_workspace.py::test_shell_opens_from_a_link_on_another_site[cross-site, same-site]`
  (hosted app, real PostgreSQL):
  - a document navigation from another site gets 200 with the shell's CSP,
    `no-store` and no cookie;
  - plain Fetch Metadata, a `no-cors` load, an `iframe` navigation, a foreign
    `Origin`, a duplicated `Sec-Fetch-Site` and a duplicated `Sec-Fetch-Mode`
    are all 403;
  - `/api/v2/me`, `/api/v2/session` and `/api/v2/workspaces` are not opened up;
  - a wrong host is still 400.

  Both cases fail before the change.
- `tests/test_browser_sessions.py` is unchanged and still proves the data
  routes refuse cross-site requests with a session cookie.

## Limitations

- The regression test forges Fetch Metadata through the test client. The
  #111 audit confirmed in real Chromium that a link click from another origin
  sends `cross-site`/`navigate`/`document` and loads the shell, and that
  frames, objects and images from that origin get 403. A Chromium regression
  test for it is a follow-up.
- The shell sends no `Cross-Origin-Opener-Policy`, so a window another site
  opens to FlowPilot keeps its opener reference (the site cannot read the
  page, but could navigate that window later). Adding
  `Cross-Origin-Opener-Policy: same-origin` is a follow-up hardening step.
- The sign-in page already accepted navigations from other sites; this only
  aligns the workspace page with it.
- Fetch Metadata is sent by current Chromium, Firefox and Safari. A browser that
  sends none is treated as before (allowed for the shell).

## Next increment

First-run guidance and the Help page (0107).

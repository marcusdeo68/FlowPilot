# Implementation 0081 — Mobile sign-in targets

FlowPilot's **Sign in** and **Continue sign-in** buttons have a minimum width
and height of 44 CSS pixels. The same sizing applies to the **Sign in** button
on FlowPilot's provider-return page after sign-out. The sign-in pages use the
browser's native button appearance and focus indicator.

## How the style reaches the browser

`LoginFlow._page` adds one fixed style block to the three pages with a sign-in
form. It computes a SHA-256 hash from the exact CSS bytes and puts that hash
in the response's Content Security Policy (CSP). The browser can apply the
block because its own hash of the bytes matches. The style stays with the
response, so the browser needs no separate request for it.

For example, on a 360 px viewport the OAuth callback still presents the
**Continue sign-in** form. The fixed rule sizes the focused submit button.
The form posts to the same-origin continuation route, where FlowPilot
validates the pending sign-in, exchanges the code and issues a session.
The policy still binds form destinations, base URLs and frame embedding.
The provider's own sign-in controls belong to its hosted page.

## Verification

The HTTP tests hash the emitted style bytes independently and assert the
full CSP, including the allowed form destinations. The existing callback
test exercises escaped fields, autofocus and the session lifecycle.
Chromium's mobile suite checks each named sign-in control at 360 px,
414 px and 360 px with a dark device preference. It verifies both target
dimensions, horizontal overflow, axe's serious and critical violations,
and CSP messages as part of the signed-in workflow.

The builder ran 79 affected login, mobile and sign-out tests successfully.
The strengthened HTTP test fails against the previous revision because the
sign-in page has no sized style block. Ruff and Pyright also passed.

These tests use a synthetic identity provider and disposable PostgreSQL.
Physical devices, real Safari and manual screen-reader checks remain open
under [FP-009](../STATUS.md#open-issues-and-verification-gaps).

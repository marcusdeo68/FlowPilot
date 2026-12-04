# Implementation 0061 — Mobile layout and accessibility baseline

The workspace now fits phone screens (360–414 px) without sideways scrolling,
and controls are large enough to tap. An automated accessibility scan is part
of the browser test suite. This is partial work on FP-009.

## Changed behavior

- **Layout.** The header and account area wrap. The signed-in ID breaks
  inside long values. Below 40rem, inputs, selects, and text areas fill their
  container, and page margins shrink.
- **Long text.** `overflow-wrap: anywhere` on `body` stops long unbroken text,
  such as a 200-character workspace name or title, from widening the page.
- **Tap targets.** Buttons, inputs, selects, text areas, `summary`, and the
  **Sign in** link are at least 44 × 44 CSS px. WCAG 2.2 requires 24 px; 44 px
  is the common guideline for touch.
- **Header focus.** The focus outline is white in the dark header. The green
  outline was below the 3:1 non-text contrast minimum there.
- **Sign-in pages.** Sign-in, callback, busy, and error pages now have a
  viewport meta tag, so phones no longer render them at 980 px and zoom out.
  Their CSP is unchanged.

## Example

On a 360 px phone, a friend with a long workspace name opens Work items. The
name wraps, **New task** is a full-size target, and the event editor's date
fields fill the width. Nothing scrolls sideways.

## Request and data path

No server behavior or data changed. Only CSS and the sign-in page markup
changed. The workspace CSP (`default-src 'none'; script-src 'self'; ...`) is
byte-identical, and a browser test checks the exact header.

## Why it is structured this way

- **CSS only, no markup churn.** The scans found no serious or critical rule
  needing HTML changes.
- **Axe runs only in tests.** axe-core 4.14.1 is vendored in
  `tests/vendor/axe-core/`. It is pinned by version, npm sha512, and file
  SHA-256, and `.gitattributes` keeps its line endings fixed. Tests check the
  hash, then inject it with Playwright `evaluate`. DevTools evaluation is not
  subject to the page CSP, so neither production CSP nor `bypass_csp` changes.
  A `<script>` tag would be blocked by `script-src 'self'`. Decision 0025 covers
  why this beats a Python wrapper package.
- **Fail only on serious and critical.** The tests fail on serious or critical
  violations from the WCAG 2.0, 2.1, and 2.2 A/AA rule sets and best-practice
  rules. Moderate and minor items are not failures. Disabling rules is not
  allowed.

## Validation evidence

`tests/test_mobile_accessibility_browser.py`:

- **Phone views.** At 360 × 740 and 414 × 896 Chromium mobile emulation, with
  200-character names, titles, notes, and source references, each state fits
  the viewport, meets the tap-target size, and has zero serious or critical axe
  violations. The states are:
  - Continue sign-in
  - First run
  - Work items, with the task editor and event editor
  - Schedule
  - Today
  - Notes
  - Private inbox, after capturing a source
  - Workspace access
  - Reminder settings
  - Signed out

  The workspace response carries the exact production CSP, and no CSP console
  errors occur.
- **Keyboard only.** Create a workspace, a task, and a note, then sign out,
  using only Tab, Shift+Tab, typing, and Enter. Every reached control shows a
  visible focus outline of at least 2 px. The header outline is white.
- **Known violation.** A negative test proves the axe helper fails on a known
  violation (an unnamed button).
- **Sign-in pages.** `tests/test_login_flow.py` checks that the rendered sign-in
  and signed-out pages carry the viewport meta and their exact, unchanged CSP.
- **No regressions.** All 94 browser tests pass with the new CSS. The full
  suite has 443 tests.

## Limitations

- **Browsers.** This is Chromium emulation only. Firefox, WebKit, iOS Safari,
  and real devices are not tested (FP-009 remains partial).
- **Partial accessibility.** Automated axe checks are partial and do not
  establish WCAG conformance. No manual screen-reader pass has been done.
- **Sign-in pages.** The original baseline used browser-sized buttons under
  a style-free policy. [0081](0081-mobile-sign-in-targets.md) adds 44 px tap
  targets to the FlowPilot sign-in forms with a hash-bound style.
- **Event keyboard path.** The keyboard path does not yet cover event date
  entry.

## Next increment

My data: export, leave, and delete.

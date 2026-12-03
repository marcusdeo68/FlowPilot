# Implementation 0072 — Follow the device's dark mode

The signed-in workspace now uses a dark palette when the phone, computer, or
browser is set to dark mode, and keeps today's light palette otherwise.

## Changed behavior

- When the device or browser prefers a dark appearance, every workspace view
  (Work items, Today, Notes, Private inbox, Schedule and Week, Workspace
  access, Your data, Feedback, and the reminder popup) shows dark backgrounds
  with light text. Otherwise nothing changes: the light colors are the same
  values as before.
- There is no toggle. Changing the device setting switches the open page at
  once, without a reload.
- Native controls (text boxes, menus, checkboxes, scrollbars) follow the same
  scheme because the page declares `color-scheme: light dark`.
- The keyboard focus ring in the header stays white in both schemes.
- No JavaScript, dependency, migration, API, setting, or Content Security
  Policy changed.

## Example

`workspace.css` names each color once. The light value lives in `:root`, and
the dark value overrides it only inside the media query:

```css
:root {
  color-scheme: light dark;
  --fp-surface: #fff;
  /* … */
}
@media (prefers-color-scheme: dark) {
  :root {
    --fp-surface: #1a2622;
    /* … */
  }
}
section { background: var(--fp-surface); /* … */ }
```

A section's background is `rgb(255, 255, 255)` in light mode, as before, and
`rgb(26, 38, 34)` in dark mode. `tests/test_dark_mode_browser.py` reads both
from Chromium's computed style.

## Request and data path

There is none beyond the existing stylesheet. The browser loads
`/api/v2/workspace.css` under the unchanged `style-src 'self'` policy. The
`<meta name="color-scheme" content="light dark">` tag in `workspace.html`
comes before that link, so the browser can paint the first frame and native
controls in the right scheme before the stylesheet arrives. The browser then
resolves `prefers-color-scheme` from the device and applies one of the two
token sets. The server never learns which scheme was used.

## Why it is structured this way

- **Follow the device, no toggle (decision 0037).** A toggle needs stored
  state: a cookie, local storage, or a server setting, plus JavaScript that
  runs before paint to avoid a flash of the wrong theme. Following
  `prefers-color-scheme` needs only CSS, keeps the strict CSP and the
  no-new-state rule, and matches what pilot users already chose for their
  device.
- **Tokens, not duplicated rules.** Each color is a `--fp-*` custom property.
  Rules use `var(--fp-…)`, so the dark mode is one block of overrides instead
  of a second copy of every selector. A unit test forbids color literals
  outside the two token blocks, so a new rule cannot silently skip dark mode.
- **Contrast is tested from the source.** `tests/test_dark_mode.py` parses the
  token blocks and computes the WCAG relative luminance contrast ratio for
  each pair the page actually draws. Text pairs need 4.5:1; focus rings and
  control borders need 3:1 (WCAG 1.4.11). axe-core then checks the rendered
  pages in dark mode.
- **Input backgrounds stay unset.** With `color-scheme` declared, Chromium
  draws dark text boxes and menus with matching text. Setting our own colors
  there would fight the browser's form styling.

## Validation evidence

Contrast ratios (computed by `tests/test_dark_mode.py`, light then dark):

| Pair | Light | Dark |
| --- | --- | --- |
| text on page background | 14.04 | 14.86 |
| text on section surface | 15.28 | 13.08 |
| muted text on surface | 6.60 | 8.04 |
| muted text on page background | 6.07 | 9.13 |
| muted text on note | 6.18 | 6.88 |
| muted text on reminder popup | 5.87 | 6.91 |
| link on surface | 8.34 | 9.04 |
| link on page background | 7.66 | 10.26 |
| unpressed view button text on surface | 8.28 | 9.04 |
| button text on button | 8.28 | 6.02 |
| text on note | 14.31 | 11.20 |
| text on reminder popup | 13.59 | 11.25 |
| header text on header | 12.42 | 16.63 |
| focus ring on page background | 4.82 | 8.15 |
| focus ring on surface | 5.25 | 7.18 |
| focus ring on note | 4.92 | 6.14 |
| focus ring on reminder popup | 4.67 | 6.17 |
| control border on surface | 4.72 | 4.99 |
| control border on page background | 4.33 | 5.67 |
| control border on reminder popup | 4.20 | 4.29 |
| header focus ring on header | 12.42 | 16.63 |
| header button border on header | 7.86 | 10.53 |

Tests:

- `tests/test_dark_mode.py` (no database): both schemes meet the ratios above;
  the light tokens equal the previous literal colors; the dark block overrides
  every token; no color literal exists outside the token blocks and every
  token is used; `color-scheme` is declared in the CSS and the meta tag
  precedes the stylesheet. A negative case shows the helper rejects a
  low-contrast pair, and injecting `color: white` into a rule made the
  literal check fail.
- `tests/test_dark_mode_browser.py` (Chromium and PostgreSQL): with the
  emulated dark scheme, the root reports `color-scheme: light dark`, and the
  page, header, section, note, and reminder popup use the dark tokens; axe
  finds no serious or critical violation with a note and a due-task reminder
  showing; the header focus ring is `rgb(255, 255, 255)`. Switching the
  emulation to light, without reloading, restores `rgb(243, 246, 244)` and
  `rgb(255, 255, 255)`, and axe passes again. No CSP console errors.
- The phone layout and axe suites for all views, the week agenda, AI panel,
  checklists, and feedback each gained a `360-dark` case (the 360-pixel phone
  with a dark color scheme). The existing cases are unchanged.

## Limitations

- **Other pages stay light.** The sign-in interstitials from `login.py` have no
  stylesheet under their CSP, and the legacy loopback dashboard is unchanged.
  Both render in the browser's default light colors.
- **No manual override.** A person who wants light FlowPilot on a dark device
  must change the browser or device setting.
- **Forced colors untested.** Windows High Contrast (`forced-colors: active`)
  was not tested; the browser replaces the palette there.
- **Native controls follow the browser.** Text box, menu, and checkbox colors
  come from Chromium's built-in dark form styles and may differ in Firefox or
  Safari, which are not tested (FP-009 remains partial).
- **Automated checks are partial.** axe and the ratio tests do not establish
  WCAG conformance; no manual review on real devices has been done.

## Next increment

Check `forced-colors` mode and add a dark scheme to the sign-in interstitials
if they gain a stylesheet. Add a manual light/dark override only if pilot
feedback asks for one; it would need stored preference and a pre-paint script.

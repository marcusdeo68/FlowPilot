# Implementation 0139 — One look before the workspace

A friend's first sight of FlowPilot was browser-default text with a gray button. Every page
before the workspace now has the strip board look of [0135](0135-strip-board.md): the page is
the FlowPilot mark at full size, one strip slid out between two empty slots, with an orange
holder because the page waits for the person. The strip says what happened and has one filled
button. Signing in, cookies, redirects and permissions did not change.

## The pages

| Page | Made by | Before |
| --- | --- | --- |
| Workspace address, signed out or session expired | `workspace.html` and `workspace.js` | "Workspaces" and a button |
| Session could not be checked | same | Plain **Retry** |
| Sign in; Signed out; Complete sign-in | `login.py` | Unstyled text, gray button |
| Already signed in; Sign-in already in progress; Invalid callback; Invalid request; Cancelled; Could not complete; Busy; Unavailable | `login.py` | Unstyled text and a link; the policy allowed no style |
| Connect Gmail, Google Calendar or Slack, and "was not connected" | `provider_routes.py` | Unstyled text, gray button |
| Help | `help.html` | Restyled in 0135; unchanged here |

There is no separate page for an invitation or for refused access: invitations wait in the
workspace's Invitations panel, and refusals are messages in the workspace. Addresses that are
not pages, such as a wrong host, still answer with JSON. The connection pages exist only when
the feature is on, as before.

**The signed-out page** says "Sign in to FlowPilot" and "FlowPilot is a small, invite-only
pilot that keeps your tasks, events and notes in one place." It names no feature that may be
switched off. **Clear expired session** is now a quiet button beside the filled **Sign in**.

## In the workspace

- **Invitation notice.** One row on phones, and shorter in the rail. **Go to invitations** is
  underlined words.
- **Rail.** Help, Feedback and Sign out share a row. With a notice and three projects the rail
  fits a 900 px screen. On a shorter one the last row stays at the bottom edge while the rest
  scrolls, until a panel such as Settings is open.
- **Rows on phones.** The project takes the room the other facts leave, so the date stays on
  their line. On phones of about 320 px, a task with a status, a priority, a project and a date
  shows the project on its own line.
- **Rows beside open details.** A project name may use two lines.

## How it works

```
web/sign-in.css  the one style, in the default palette
sign_in_page.py  STYLE + STYLE_HASH -> fixed_page(title, content, status, form_action)
login.py, provider_routes.py  build the content; both call fixed_page
```

These pages run no script and may load no file. `fixed_page` puts the style in the page and
its SHA-256 in the `Content-Security-Policy`, so a browser applies that exact text and no other
style. Both come from one constant, so they cannot drift apart. `read_text` turns a Windows
checkout's CRLF into LF first, because a browser hashes the text after doing the same.

**Policy change.** The sign-in problem pages had no `style-src`, so they could have no style.
They now carry the same `style-src 'sha256-…'` as the sign-in form pages. There is no
`'unsafe-inline'`, and no script, image, font or outside source. Every other directive, the
status codes, cookies, redirects, cache headers and words are as they were. Nothing from a
request or a provider is in the style. See [SECURITY](../SECURITY.md).

### One example

A sign-in link used twice returns 400 and `Invalid sign-in callback`. The header says
`style-src 'sha256-…'` for the text of `sign-in.css`. If anything added one rule to that text,
the hash would not match and the browser would show the page without any style.

## Tests that changed

| Test | Change | Why |
| --- | --- | --- |
| `test_login_flow.py` | The full policy, the exact style text and the referrer policy are checked on every problem page; it only checked how the policy began | The pages now have a style |
| `test_gmail_connections.py` | The full policy on four pages; it only checked `form-action` | Same |

New: `test_sign_in_page.py` (colors equal the workspace's, contrast, nothing loadable in the
style), `test_sign_in_pages_browser.py` (the look, axe, overflow and target size at 1440, 1024,
390 and 320 px in light and dark; another style element, a style attribute and an altered style
text are refused) and tests in `test_strip_board_browser.py` for the rail and the rows.

## Validation

The pull request's CI run is the record of totals. Nineteen fixed pages were looked at in light
and dark at 1440, 1024, 390 and 320 px with synthetic data. The busy, unavailable, invalid
request and could not complete pages use the same page function and were not looked at. Of the
workspace pages, a selection of the pictures was looked at.

## Limits

- The sign-in and connection pages use a system font, because their policy allows no font
  file, and always the default palette, because the choice of palette is kept in the browser
  and only a script can read it.
- A first visit to the workspace address says "Your session is unavailable", as before. The
  server cannot tell a new visitor from an expired session.
- On a screen under 900 px, **Settings** and **Invitations** may be below the fold of the rail.

## Next

New content on Today, the inbox layout and the reply approval page are separate changes.

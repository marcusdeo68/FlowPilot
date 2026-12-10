# Implementation 0107a — In-app Help and a welcome message for friends

A friend's only guide used to be `docs/PILOT_GUIDE.md` in the repository, which
an invited friend never sees. Nothing in FlowPilot said where to start or warned
that the pilot keeps no backups.

## Changed behavior

- A **Help** link at the top of the workspace page opens `/api/v2/help` in a
  new tab: the friend half of the pilot guide, starting with **Getting
  started**. It works signed in or signed out, and from a link in an email.
- **Getting started** says, in bold, **FlowPilot keeps no backups.**, and
  points to **Download my data** under **Your data** (owner decision: no
  backups, keep the warning visible).
- `docs/PILOT_CHECKLIST.md` gains a **Welcome message** to send each friend
  with the privacy notice: what FlowPilot is, the same no-backups warning, the
  three sign-in steps, and where **Help** and **Feedback** are.

## Request and data path

`workspace_ui.py` reads `web/help.html` once at startup and serves it from
`GET /api/v2/help` with the same `check_navigation` rule as the workspace page
(0108). The page has no script, no form and no image. Its only references are
`/api/v2/workspace.css` and a link back to `/api/v2/workspace`. Its policy is
`default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'none';
form-action 'none'`. It reads no session and sets no cookie.

## Why it is structured this way

- **A static copy, held to the guide by a test.** The docs folder is not part of
  the installed package, and rendering Markdown at runtime would add a parser
  and an escaping risk for no benefit. Instead
  `test_help_keeps_every_friend_heading_and_label` compares the friend section's
  `###` headings with the page's `h2` headings, and its **bold** labels with the
  page's `strong` text, in both directions. Editing one without the other fails
  the test.
- **A new tab.** Help should not discard an open editor or a draft.
  `rel="noopener"` means the Help tab cannot reach the signed-in page, and the
  link's accessible name says it opens a new tab.
- **Public on purpose.** The text is the same for everyone and describes only
  what the app shows. The owner runbook (Auth0 steps, `list_feedback`) is left
  out, and a test checks that.

## Example

A friend opens the welcome email, signs in, and creates **My workspace**. They
choose **Help**; a new tab shows **Getting started**, with the no-backups
warning in bold. **Open FlowPilot** at the top returns to the app.

## Validation evidence

- `tests/test_help_page.py`:
  - every friend heading and bold label appears on the page, and nothing else is
    bold there;
  - no owner runbook heading, no script, form, image or event-handler attribute,
    and only the two expected references;
  - with real PostgreSQL in hosted mode, the route returns the exact file with
    its policy, `no-store` and no cookie, from a same-origin or cross-site
    navigation; a cross-site frame is refused, and `POST` is 405; the workspace
    page links to it.
- `tests/test_help_browser.py` (Chromium, 360 px, light and dark): the header
  link opens a new tab whose `window.opener` is `null`, shows the heading and
  the warning, passes axe and the overflow and tap-target checks with no CSP
  report, and **Open FlowPilot** returns to the app. The shared tap-target
  check measures buttons and fields only, so the test also measures both header
  links at 44 px or more (the #118 audit found them at 40 px and failing).
- The mobile accessibility, dark mode and feedback browser tests pass with the
  new header link.

## Limitations

- The sign-in pages have no header, so Help is reachable from the workspace
  page and from a direct link, not from those pages.
- The sync test compares headings and bold labels as sets: reworded sentences,
  reordered sections or a label removed in only one of several places are not
  caught.

- The page is English only, like the rest of FlowPilot.
- It describes the app as it is at this revision; changes to labels need the
  guide and page edited together, which the test enforces only for headings and
  bold labels, not for every sentence.
- Screen-reader and device checks remain under FP-009.

## Next increment

0107b: first-run guidance inside the workspace (empty states that point to the
next step, and a clearer path to creating a workspace).

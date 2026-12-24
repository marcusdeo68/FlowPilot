# Implementation 0135 — The strip board look

FlowPilot now looks like a board of paper strips, the kind used to track jobs in progress.
Every row is a white strip with a colored holder at its left edge, and strips sit in
recessed bays on a green board. Nothing about the data, the API or permissions changed.

## What the person sees

| Holder color | Meaning | Also shown as |
| --- | --- | --- |
| Red | Task past its due date | "!" before the date; "Overdue" in the details, the week view and the deadline list |
| Yellow | Task due today | "Today", or "Due today" in a reminder |
| Blue | Event | Calendar icon |
| Orange | Suggestion waiting for a decision | "Pending review" |
| Green | Completed task | "Completed" and a tick |
| Gray-green | Everything else | |

- **The mark** is three strips with the middle one slid out. It replaces the paper plane,
  in Help too.
- **Rail.** The open view is a tab in the strip color that touches the board. Settings,
  Invitations, Help and Feedback are plain words at the bottom. The collapse button sits
  beside the name; when the rail is closed, it moves to a top bar with the workspace, page
  and search. It moves in the document too, so Tab reaches it where the eye sees it.
- **Rows** show status and priority only when they say something. "Open" and "Normal" are
  left out visually and stay in the text that screen readers get.
- **Sliding out.** On Today, late tasks among the first three rows and the first three
  waiting suggestions stick out of their bay. At most three do, so it still means something.
  On phones the bays are narrower to make room. Long project names are cut short in the
  menu, so neither widens the page; both are tested at 320 and 390 px.
- **Details** are boxed fields, like the fields of a strip.

## Buttons

There are four kinds. A view has one filled button: the next thing most people do there.

| Kind | Used for |
| --- | --- |
| Filled | The one main action |
| Plain key, white with an outline | Other actions |
| Quiet, underlined words | Rare actions: refresh, close, archive, dismiss |
| Toggle, outlined; ink when on | Filters, calendar layouts, reminders |

| View | Filled button |
| --- | --- |
| Today, Work items | New task |
| Work items, card's **More actions** open | Start task or Complete task |
| Calendar as month or list, and the Events filter | New event |
| Task or event editor, sharing review | Create, Save, or Confirm sharing |
| Private inbox | Add source; Save source or Accept and create task when open |
| Notes | New note; Save note when the editor is open |
| Workspace access | Send invitation |
| Your data | Download my data |
| Feedback | Send feedback |
| Quick search | Find items |
| First visit, signed out | Create workspace, Sign in |
| Calendar as week, Settings, Invitations, Help | None |

When something opens in a view, its button is filled and the view's own button turns plain.
The **New workspace** form in the rail is the exception: its Create button is filled
beside the view's. **Delete workspace permanently** turns red only after the name is typed.
No action was removed or hidden.

## How it works

```
workspace.html  sprite icons, the mark, button classes, <ul class="strips">
workspace*.js   rows get a holder: stripHolder(icon, tone); tasks get data-due="late|today"
workspace.css   tokens -> keys, sheets and bays -> rail -> strips -> pages
```

`data-due` comes from the due date the row already had, compared with the browser's local
day, as the date text did before. It is presentation only.

Two choices need a reason:

- **Strips slide with `margin`, not `transform`.** The details panel is `position: fixed`
  inside its row, and a transform on the row would pin the panel to the row.
- **The filled button is decided in CSS** with `:has()`, from what is visible. No script has
  to keep a second copy of "what is open".

### One example

"Confirm catering headcount" was due on December 20 and today is December 22. Its row gets
`data-due="late"`, so the holder is red and the date reads "! Dec 20". It is in the first
three rows on Today, so it also slides out. In Work items it has the same red holder and
does not slide: that list is for scanning, and a row should not move under the pointer.

## Font

[Archivo](https://github.com/Omnibus-Type/Archivo) replaces Inter. It has a width axis, so
one 68 KB file gives wide headings and narrow dates. The Latin subset and its SIL Open Font
License are served from the same origin; the Content-Security-Policy is unchanged. See
[decision 0069](../DECISIONS.md).

## Tests that changed

Contrast limits, target sizes, overflow, focus and axe checks are the same or stricter.

| Test | Change | Why |
| --- | --- | --- |
| `test_dark_mode.py` | New color names and exact values; more pairs, on the board, strips, bays and rail | The old names are gone |
| `test_dark_mode_browser.py`, `test_workspace_browser_smoke.py` | New background colors | The page is a green board, not white |
| `test_app_shell_browser.py` | The open view is a tab with strip fill and ink that touches the board; also with the pointer still on it; was icon color and a colored line on the panel | That line is gone |
| `test_work_cards_browser.py` | Hover is read from the strip against exact colors; one filled button in the whole view, was one per card | The strip is now an element inside the row |
| `test_workspace_layout_browser.py` | The reminders toggle is compared with another toggle, on and off, fill and text | The menu tab no longer looks like a toggle |
| `test_mobile_accessibility_browser.py` | The header focus ring is white in light mode | The header is dark in both modes |
| `test_reminder_heads_up_browser.py` | Also checks that only "Due today" has the yellow holder | A heads-up looked due today |
| `test_help_page.py` | Archivo and its license; the old Inter address must be missing | Font replaced |

New: `test_strip_board_browser.py` checks which strips slide out at 1440 and 390 px without
sideways scrolling, the holder colors, that screen readers still get status and priority,
that six views, four open forms and Feedback have exactly one filled button, that
100-character project names never widen the menu, that the name stays on one line in the narrow
rail, that rail errors are red, that forced colors keep what is on, and that Tab follows the eye.

## Validation

- The contrast tests check the pairs listed in `test_dark_mode.py` in all four palettes, light
  and dark.
- Pull request #149 ran the whole browser suite in CI, which is the record of totals. Its
  first run found a real fault: buttons that change role faded their fill while the text
  changed at once, so it was briefly unreadable. Fills now change at once.
- An independent audit of b452a7b found the wide phone menu, the broken name at 641 to 960 px
  and seven smaller faults. They are fixed here, and the two layout tests fail on the old CSS.
- Every page was looked at in light and dark at 1440, 1024 and 390 px with synthetic data,
  including empty, loading and error states. The other three palettes were looked at on
  Today and Work items at 1440 px only. After the audit, Today, Work items, Calendar, Settings
  and the menu were photographed again, and a selection looked at, at 320, 390, 641, 768, 960, 1024 and 1440 px.
- The event styles were also checked with 0138's shorter event times, one line and two.

## Limits

- Project names are cut short in the project column when the details panel is open; the
  full name is in the details.
- Yellow holders contrast only 1.8:1 with the white strip in light mode. The word "Today"
  and the icon inside carry the meaning.
- **Browsers without `:has()`** (before Chrome 105, Safari 15.4 and Firefox 121) get a plain
  page, not this look. The menu stands above the page at every width instead of beside it, and
  phones have no Menu button to fold it. Forms have no white sheet, late tasks do not slide
  out, and more than one button is filled. The name in the bar, the signed-in line and the
  collapse button have too little contrast to read. Every view still opens. This was seen on
  Today, Work items and Notes with the `:has()` rules disabled, not in an old browser.
- Month days are 38 px wide on a 320 px screen: above the 24 px minimum of WCAG 2.2, under
  the 44 px that most other controls have.
- In forced colors (Windows contrast themes) fills disappear, so what is on has a thick
  outline and today a dashed one. This was checked in Chromium's emulation only.

## Next

New content on Today, the inbox layout, the sign-in pages and the reply approval page are
separate changes.

# Implementation 0109b — Work cards, chips, and button roles

R1 ([0109a](0109a-design-foundation.md)) gave FlowPilot a palette and a layout.
Inside the panels, each task was still a title, a grey line of facts, and a row
of identical buttons. R2 turns each row into a card that can be read at a glance.

## Changed behavior

- **Cards.** Each item in Work items and Today is a flat card. Its left edge
  shows what matters most:
  - red for high priority;
  - slate for low priority;
  - blue for an event;
  - a quiet border otherwise.
- **Chips.** Each fact (kind, status, priority, project, due, repeat, checklist,
  visibility) is its own chip, and color follows meaning:

  | Tone | Chips |
  | --- | --- |
  | Violet | active |
  | Amber | blocked, due today |
  | Red | high priority, overdue |
  | Green | completed |
  | Blue | event, scheduled, shared with workspace |
  | Quiet | everything else |
- **Checklist progress.** The checklist chip shows a small progress bar next to
  "Checklist 1/2".
- **Button roles.**
  - **Primary (filled):** each card has one filled button, the main status change (Start, Complete, Resume, Reopen), in its own tray.
  - **Secondary (outlined):** Edit, Share, Checklist, Block and View source evidence.
  - **Danger (red outline):** Cancel and Delete permanently…
  - **Solid red:** final confirmations (Delete task/event/note/source).
  - **Elsewhere:** notes, the Private inbox, access members, invitations and feedback follow the same roles.
- **Other lists.**
  - Private inbox badges are chips: amber while a suggestion waits, green once accepted.
  - Members and invitations put their actions in a right-hand column on wider screens.

## Request and data path

None. The change is client-side rendering (`workspace.js` and the view modules)
and `workspace.css`. Chip text, including project names that people type, is set
with `textContent`, never HTML.

## Why it is structured this way

- **The row reads exactly as before.** Each chip is a `span`. The " · "
  separators stay in the page as visually hidden text, so the row's
  `textContent`, `innerText`, and what a screen reader says are unchanged. Tests
  that find rows by their text keep working, and so do people who learned them.
- **Visually hidden, not `aria-hidden`.** The separators must still be read, so
  they are clipped rather than hidden. The `<progress>` bar is `aria-hidden`,
  because "Checklist 1/2" already says the same thing.
- **Chips are rectangles, buttons are pills.** A chip must never look clickable.
- **The status tray keeps focus order.** The status buttons moved into their
  own group right after Edit, so the DOM and tab order did not change. After
  an action, FlowPilot focuses the card's first button, which is still Edit.
  This is safer than moving Start or Complete first: a second Enter press can't
  trigger a second transition.
- **Data attributes, not inline styles.** `data-priority` and `data-kind` select
  the edge color, because the Content Security Policy allows no `style`
  attributes.
- **A separate outline red.** The dark theme's solid danger red is too dark to
  read as text on a dark card. Outline danger buttons therefore use
  `--fp-tone-alert-text`, which passes contrast in both schemes.

## Example

Today shows "Prepare budget" with a red left edge, chips reading task, open,
**High priority** (red), **Due today** (amber), Due 2026-12-14, and Private.
Below it: an outlined **Edit task**, then a tinted tray holding a filled **Start
task** and a red-outlined **Cancel task**. A screen reader still reads "task ·
open · High priority · Due today · Due 2026-12-14 · Private".

## Validation evidence

`tests/test_work_cards_browser.py` (Chromium, real PostgreSQL):

- **Chips:** chip texts are exact, the row text is unchanged in both
  `textContent` and `innerText`, and the hidden separators are 1 px wide.
- **Colors:** the high-priority chip and the card edge share the alert color,
  and a normal card does not.
- **Buttons:** each card has exactly one filled button, Edit stays first and
  secondary, and Cancel uses the alert color.
- **Checklist:** the progress bar is hidden from accessibility, and its value
  follows checked steps.
- **Events:** the event and scheduled chips share the info tone, and the card
  edge is info.
- **Phones:** at 360 px (light and dark) and 414 px, long titles, projects and
  six or more chips show no overflow, keep 44 px targets, and pass axe in Work
  items and Today.
- **Inbox:** the badge is a chip with its state.

`tests/test_dark_mode.py` adds the 10 tone tokens to the palette pin and checks
seven text pairs and three non-text pairs in both schemes.

## Limitations

- The week agenda, Today's upcoming events, and Schedule deadlines keep their
  R1 look.
- Overdue and due-today chips appear only in Today, as before.
- Note cards only gained button roles.

## Next increment

R3: a Today dashboard with summary tiles, a welcoming first run, and empty
states that suggest the next step.

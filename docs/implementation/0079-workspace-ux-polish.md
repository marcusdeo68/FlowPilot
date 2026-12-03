# Implementation 0079 — Put the work first on the workspace page

A walkthrough of the signed-in workspace as a brand-new user, at 1280 px and
390 px, found that account setup crowded out the work itself. On a phone the
first task started about 1,000 px down the page, below the Invitations card,
the workspace chooser, a column of full-width filters and the new-project
form. Before any workspace existed, the page also showed view tabs and a panel
of disabled filters that could not be used. This increment fixes the four
largest of those rough edges without renaming or collapsing any control.

## Changed behavior

- **Invitations moved to the bottom of the page.** The card (your user ID,
  Copy user ID, Refresh invitations, incoming invitations) is unchanged but now
  follows the active view instead of preceding it. A person who already has a
  workspace sees their work first. Someone joining a friend's workspace still
  finds the card on the same page.
- **First run shows only the setup.** When a successful workspace load finds
  none, the view tabs and every panel (Work items, Today, Private inbox, Notes,
  Workspace access, Your data) are hidden. The welcome text, the Create
  workspace form and Invitations remain. Creating a workspace, accepting an
  invitation, or a refresh that finds one brings the views back on Work items.
  Deleting or leaving the last workspace returns to the setup view and moves
  focus to the workspace name box, because the empty workspace select is
  disabled and cannot take focus.
- **Compact Work filters.** Task status, Priority filter, Sort by and Project
  filter share a CSS grid: one row on a wide screen, two columns on a phone. The
  sort help text spans the full width below them.
- **Create project moved below the list.** The New project name field, the
  Create project button and the project feedback follow the work list. The
  rule for when they appear is the same as before.
- **Quieter reminder toggle.** When off, In-app reminders uses the same
  outlined style as an inactive view tab. When on, it keeps the filled style,
  so its state is visible at a glance.
- No API, migration, setting, dependency or Content Security Policy changed.
  No element ID, label or accessible name changed.

## Example

A friend signs in for the first time on a phone. Before, they saw Invitations,
the chooser, a row of six tabs, a reminder button and eight disabled filter and
search controls. Now they see the welcome text, **Create workspace** (prefilled
"My workspace") and Invitations. After they create the workspace, the tabs
appear with Work items selected and "No work items yet." In that view, a task
they add appears directly below two rows of filters instead of below the
Invitations card and five full-width ones.

## Request and data path

Nothing new is requested. `loadWorkspaces()` in `workspace.js` already fetches
`GET /api/v2/workspaces?limit=100` (plus one direct read when the preferred
workspace is missing from that list). After a successful load it now sets
`noWorkspaces = !options.length` and calls `syncWorkspaceNavigation()`, which
hides the `#workspace-views` nav and each panel while the flag is true. The
flag changes only after a successful load. While a refresh is in flight, or
after one fails, it keeps its previous value, so the views do not flicker.
`clearSession()` resets it on sign-out.

## Why it is structured this way

- **Move, don't collapse.** Wrapping Invitations, Create workspace or Create
  project in `<details>` would hide controls that people, and more than twenty
  browser tests, reach by role and name. One mobile test also opens the first
  `details summary` on the page. Reordering the DOM and using CSS keeps every
  locator working and keeps the order of keyboard focus logical: work first,
  setup last.
- **Hide only what cannot be used.** With no workspace, every tab and filter is
  already disabled. Hiding them removes noise without hiding anything a person
  could act on. A read-only session with no workspaces gets the same view.
- **Set the flag only on success.** Hiding the views at the start of every
  reload would make the tabs blink on each refresh, and on a failed load would
  hide work that is still valid.
- **`minmax(min(100%, 8.5rem), 1fr)` with `min-width: 0`.** `auto-fill` makes
  as many columns as fit, giving two on a 360 px phone and four on a desktop.
  The `min(100%, …)` stops a cell from being wider than a very narrow
  container. Grid items default to `min-width: auto`, so a long option such as
  a 100-character project name would otherwise widen the page. `min-width: 0`
  lets the select shrink instead.

## Validation evidence

New `tests/test_workspace_layout_browser.py` (Chromium):

- **First run:** setup only. The views appear after Create workspace and stay
  visible while a held refresh loads. Deleting the last workspace hides them
  again and focuses the name box.
- **Read-only session with no workspaces:** the views are hidden.
- **Layout at 1280 px, 360 px and 360 px dark:**
  - the first task is above the Invitations heading;
  - the four filters share one row (1280) or form two rows of two (360);
  - Create project is below the list;
  - with a 100-character project selected there is no horizontal overflow,
    tap targets are at least 44 px, and axe is clean.
- **Reminder toggle in light and dark:** the outlined colors when off, the
  filled colors when on.

Builder runs on this revision: the new file and the affected browser suites
(results recorded in STATUS). The full suite runs at audit.

## Limitations

- People who already have a workspace and want to join a friend's must scroll
  to the bottom for their user ID. [PILOT_GUIDE](../PILOT_GUIDE.md) now says
  where it is.
- **View source evidence** still appears on tasks created by hand (FP-066).
  Hiding it needs an evidence indicator on the work item response. That
  indicator could reveal that private, unshared evidence exists, so it needs
  its own privacy review.
- **View blocked tasks** still shows in Today when nothing is blocked. Hiding
  it needs an extra count request.
- Create workspace stays visible after the first workspace exists, because
  second workspaces are created through the same form.

## Next increment

FP-066 (an evidence indicator, reviewed against the private-evidence boundary
in `access.py`), then hiding View blocked tasks when the count is zero.

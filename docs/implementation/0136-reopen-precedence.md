# 0136 - A choice beats the place waiting to reopen

Fixes FP-078, found by the #117 audit. Follows [0105b](0105b-remember-where-i-was.md).

## What changed

FlowPilot reopens where a person left off. That needs their profile, because the saved place
is stored under their user ID. If the profile fails to load, the page opens on its defaults
and the reopen waits for **Refresh workspaces**. Until now only choosing a workspace canceled
that wait, so a view or filter chosen in between was thrown away.

Now any explicit choice cancels it:

- **Views:** Today, Work items (even when already open), Calendar, Private inbox, Notes,
  Workspace access, Manage access and Your data, and links that open one of these.
- **Lists and filters:** Work view, Due soon, High priority, Task status, Priority filter,
  Sort by, Project filter, a project in the sidebar and **Clear filters**.
- **Search:** the search dialog, Search work titles and Clear search.
- **Layout:** the Schedule's List, Week and Month, and Group loaded items.

Looking around is not a choice. Opening the filters, or opening and closing the search dialog,
still lets the saved place reopen, as does an untouched page.

## Request and data path

No request, API, migration or stored format changed. `placePending` in `workspace.js` says a
reopen is waiting. One listener on the workspace page sees every change, click and submit before
the control's own handler does, and sets `placePending` to `false` when the control is in the
`PLACE_CHOICES` list. `loadWorkspaces` already reads it when **Refresh workspaces** is chosen:
when it is false, the current workspace, view and filters stay, and `rememberPlace` then saves
them as the new place.

## Why it is built this way

- **A flag, not a comparison with the defaults.** Someone who picks Completed and then goes
  back to Unfinished has chosen Unfinished, though the page looks untouched.
- **From the controls, not in the loading functions.** The page calls those itself while it
  opens, and **Retry work list** calls them too, so they cannot tell a choice from a reload.
- **One list, not a line in each handler.** The list names groups where it can, such as every
  button in the view menu and every select in the filters, so a new one there is covered. The
  workspace picker, which had its own line, is now in the list as well.
- **Some controls are left out on purpose.** The due date filter, the Schedule layout and Today's
  shortcuts appear only after a view was chosen.
- **No race with the refresh.** These controls are disabled while workspaces load.

## Example

Maya's saved place is Zulu's Notes. Her profile fails to load, so FlowPilot opens Alpha's Work
items. She chooses **Due soon**, then **Refresh workspaces**. Before, she was moved to Zulu's
Notes. Now she stays on Alpha with **Due soon** on.

## Validation

`tests/test_daily_home_browser.py::test_an_explicit_choice_beats_the_place_still_waiting_to_reopen`
(Chromium) fails the profile once, makes one of 23 choices, refreshes, and compares the
workspace, pressed buttons and filter values before and after. On a316e50 22 of the 23 were
replaced; only the workspace picker held. The same test checks that looking around still reopens
the saved place, and `test_refresh_after_a_failed_profile_load_still_reopens_the_place` still
covers the untouched page.

## Limitations

- Search text that was typed but not submitted is not a choice, and a reopen clears it.
  Submitting a blank search counts as a choice.
- A new control outside the listed groups must be added to `PLACE_CHOICES`.
- After such a choice and a refresh, the current workspace becomes the saved place, exactly as
  after choosing a workspace. This includes Workspace access and Your data, which keep the last
  ordinary view but not the old workspace or filters.
- The choice is saved only once the profile loads. Reloading the page before that reopens the
  old place.

## Next increment

None needed for this defect.

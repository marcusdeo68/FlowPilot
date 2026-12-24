# Implementation 0151 — Say where it can be seen that a workspace is gone

Fixes FP-101 and FP-095. After a person left, deleted or lost a workspace, the page wrote the
result beside the workspace chooser. On a phone, or with the sidebar collapsed, the chooser is
hidden, so nothing visible said what had happened. Builds on
[0147](0147-removal-focus.md), which moved keyboard focus for the same actions.

## Changed behavior

- "You left the workspace…", "The workspace was deleted.", "You no longer have access to that
  workspace." and "Access removed." (when the access page closes with it) now show at the top of
  the page, in every layout.
- The message stays while the person works in the list that opened. It goes when they open
  another view, workspace, project, search or filter, refresh the workspaces, or sign out.
- If the workspace list then fails to load, "Could not load workspaces." shows beside the chooser,
  which is open in that case. Before, both were joined into one line there.
- An old "Workspace created." no longer stays under "The workspace was deleted."
- **FP-095.** If an accepted invitation's workspace is neither listed nor readable, the page says
  "Could not open the workspace you joined. Refresh workspaces to try again." It used to say
  "Create your first workspace to get started." with the welcome text, beside "Invitation
  accepted." **Refresh workspaces** now also clears that old "Invitation accepted."
- No API, permission or data change.

## Example

On her phone, Ana leaves a shared workspace. The menu is closed, her own workspace opens, and above
**Work items** it says "You left the workspace. Your private notes and items there were deleted."
She adds a task, and the message stays. She opens **Notes**, and it is gone.

## Request and data path

`workspaceRemoved()` in `workspace.js` still reloads the list and places focus as in 0147. It then
calls `showOutcome()`, which writes to `#workspace-outcome` and scrolls the least that shows it.
`loadWorkspaces()`, `loadSelectedWorkspaceView()` and `loadWorkView()` clear it.

## Why it is structured this way

- **One place, not a second copy.** Two live regions with the same text would be read twice, and
  one of them could still be hidden. `#workspace-outcome` is the first thing in `#workspace`, outside
  the menu and the sidebar.
- **In the page, not floating.** It takes its own row in the grid, so it covers no control.
- **No workspace name in it.** The person may no longer be allowed to see that name.
- **Written after focus moves.** Moving focus can scroll the page.
- **It is empty but always there.** A screen reader announces a change to a region it already knows
  more reliably than a region that has just been added.

## Validation evidence

`tests/test_visible_outcomes_browser.py`, 22 cases in Chromium, at 390 by 844, 768 by 1024 with the
sidebar collapsed, and 1440 by 900; also 360 by 560 without a workspace, and axe at 360 by 740. They
check that the message is on the screen, in one place, put into a status region once, and over no
control. The first version had 20 cases, and 19 failed on 0147; the other checks sign-out.

| Removed | Cases that fail |
| --- | --- |
| Clearing when the person moves on | 18 of 18 |
| Scrolling to the message | 1 of 18 (360 by 560) |
| Hiding the first-run welcome after an accepted invitation | 1 of 2 |
| Clearing "Invitation accepted." on refresh | 1 of 2 |

Existing tests that read these messages now read them from the new place. The two that expected
one joined line check both messages separately.

## Other messages that can be hidden this way

Seen on a phone at 390 px with the menu closed, and not changed here:

| Message | When | Effect |
| --- | --- | --- |
| "Could not load your profile. Refresh workspaces to edit tasks." | The profile request fails while the page opens | Nothing visible says why tasks cannot be edited |
| "Could not load invitations. Try refreshing." | The invitation request fails while the page opens | A waiting invitation goes unnoticed; **Invitations** is also closed on a desktop |
| "Workspace created." | After creating the first workspace | Small: the new workspace opens |
| "Invitation accepted." | First workspace, with **Invitations** opened by hand instead of from the notice | Small: the joined workspace opens |
| "Loading workspaces…", "Showing the first 100 workspaces." | Any reload; more than 100 workspaces | Small. From the code, not measured |

The first is the one worth fixing next.

## Limitations

- With #150, completing a task right after leaving shows its floating message at the foot of the page
  while this one is still at the top. They are separate rows, but were not tested together.
- When someone removes their own access and the access page closes, "Access removed." is first said
  there and then at the top, so a screen reader can say it twice.
- "Announced once" is measured as one write to a status region. No screen reader was used (FP-009).

## Next increment

Show the profile failure where a phone or a collapsed sidebar can see it.

# Implementation 0147 — Focus after a failed deletion or leave

Fixes FP-094. When **Delete workspace permanently** or **Confirm leaving** failed or was not
confirmed, keyboard focus fell to the page itself. A person using a keyboard or a screen
reader lost their place just when the page asked them to do something.

## Changed behavior

| Answer | What the page says | Where focus goes |
| --- | --- | --- |
| 503, any other error, or no answer | "Refresh workspaces to check." | **Refresh workspaces** |
| 409 | "Review the details and try again." | The **Your data** heading, above the reloaded details |
| 403 | "You no longer have access to that workspace." | The workspace chooser |

- On a phone with the menu closed, focus goes to **Menu**. With the sidebar collapsed, it goes
  to **Expand sidebar**. Those open the control the message is about.
- After a 409, a 503 or no answer, the message stays on the screen when focus moves.
- Focus that the person has already moved elsewhere stays there. After a confirmed deletion or
  leave the page used to take it to the chooser; now it does so only if the control the person
  was on has gone. For example, a phone has no **Menu** once no workspace is left, or when the
  list cannot be loaded, so focus goes from there to **Workspace name**.
- No API, permission, label or layout change.

## Example

Ana presses Enter on **Delete workspace permanently** and the connection drops. The page says
"Could not confirm the deletion. Refresh workspaces to check." and **Refresh workspaces** has
focus, so Enter does what the message asks. If she had already moved to **Help**, she stays
there.

## Request and data path

The pressed button is disabled while the request runs, and browsers drop focus from a
disabled button. When the answer arrives, `workspace-data.js` asks `focusLost()` before it
enables the button again, then `recover()` shows the message and moves focus only if it was
lost. After a confirmed removal the page reloads the list first and then asks the same question.
`focusLost()` now also counts a control that only CSS hides, as **Menu** is. The browser would
take focus from it at the next frame anyway, so its other callers get the same answer sooner.
When the account menu moves to the header, `placeRail()` keeps focus on **Help** or its
neighbours. `reachable()` in `workspace.js` picks the control, or the button that opens it. It is the
rule `focusAfterDenied()` already had ([0094](0094-denied-change-focus.md)), moved into its
own function.

## Why it is structured this way

- **Not back to the pressed button.** The workspace may already be gone. One more Enter would
  send the deletion or leave again before the person had checked.
- **Not to the reloaded form after a 409.** The details may have changed, and the button may
  not be offered any more. The heading is always there and does not wait for the reload.
- **Focus is checked before the button is enabled again.** The browser takes focus off a
  disabled button only when it next draws the page. If the answer comes first, a later check
  would find nothing wrong and leave the person on **Delete workspace permanently**.
- **`scrollIntoView({ block: "nearest" })`.** Focusing **Menu** or **Expand sidebar** scrolls to
  the top, which can leave the message below the edge of a small screen. This scrolls the
  least that shows it, and does nothing when it is already visible.
- **`getClientRects()`, not `checkVisibility()`.** Safari before 17.4 lacks the second, and the
  error would also stop **Undo** and other task actions. Two cases run without it; both failed
  before this change.

## Validation evidence

All in `tests/test_my_data_browser.py`, in Chromium, on the strip board layout
([0135](0135-strip-board.md)). 17 cases:

- `test_unconfirmed_removal_keeps_keyboard_focus` (7): 503 and a lost connection, on a desktop, a
  phone and a collapsed sidebar, and with focus already on **Help**. It checks that the message is
  on the screen and that the keyboard alone then reaches a refresh.
- `test_answered_removal_moves_focus_only_when_it_was_lost` (2): 409 and 403 with and without
  moved focus, 403 on a phone, and a confirmed answer with moved focus.
- `test_removal_moves_focus_from_a_menu_button_that_goes_away` (4): focus on **Menu**, then no
  workspace is left or the list fails to load.
- `test_removal_keeps_focus_on_help_when_the_account_menu_moves` (2): the same two endings with
  focus on **Help**.
- `test_an_immediate_failure_does_not_leave_focus_on_the_button` (2): the answer arrives before
  the page is drawn again.

With no fix at all 11 of the 17 fail. The other six guard what worked before: focus already on
**Help** (2), and leaving **Menu** when it goes away (4), which the first version of this change
broke and its independent audit found. Removing one part at a time also fails tests:

| Part removed or changed | Cases that fail |
| --- | --- |
| Seeing what only CSS hides | 4 |
| Looking for a closed menu in `reachable()` | 4 |
| Keeping focus when the account menu moves | 2 |
| Checking focus before the button is enabled again | 2 |
| Scrolling to the message | 3 |
| Leaving moved focus alone after a failure | 4 |
| Leaving moved focus alone after a removal | 4 |

## Limitations

- On a phone or with the sidebar collapsed, "You left the workspace", "The workspace was
  deleted" and "You no longer have access" are written next to the chooser, which is hidden
  there until the person opens it. Focus now leads to that button, but nothing visible says
  what happened. This was already so and is not fixed here.
- If the focused control and the message do not fit on one screen, the message wins and the
  focused control is off the screen until the next Tab. At 360 by 560 this happens to **Menu**
  after a 503 or no answer, and to the **Your data** heading after a 409. At 1280 by 600 with
  the sidebar collapsed it happens to **Expand sidebar**.
- The tests ran in Chromium only, and no screen reader was used (FP-009).
- An expired session (401) shows the sign-in page as before.

## Next increment

Show the outcome of leaving or deleting where a phone or a collapsed sidebar can see it.

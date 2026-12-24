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
- Focus that the person has already moved elsewhere stays there. This now also holds after a
  confirmed deletion or leave, when the page used to take it to the chooser.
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
lost. `reachable()` in `workspace.js` picks the control, or the button that opens it. It is the
rule `focusAfterDenied()` already had ([0094](0094-denied-change-focus.md)), moved into its
own function.

## Why it is structured this way

- **Not back to the pressed button.** The workspace may already be gone. One more Enter would
  send the deletion or leave again before the person had checked.
- **Not to the reloaded form after a 409.** The details may have changed, and the button may
  not be offered any more. The heading is always there and does not wait for the reload.
- **Focus is checked before the button is enabled again.** A fast answer can arrive before the
  browser has taken focus off the disabled button. A later check would find nothing wrong and
  leave the person on **Delete workspace permanently**.
- **`scrollIntoView({ block: "nearest" })`.** Focusing **Menu** or **Expand sidebar** scrolls to
  the top. On a 360 by 560 screen that left the message 114 px below the edge. This scrolls the
  least that shows it, and does nothing when it is already visible.

## Validation evidence

All in `tests/test_my_data_browser.py`, with the request held so that the order is certain:

- `test_unconfirmed_removal_keeps_keyboard_focus` (7 cases): 503 and a lost connection, on a
  desktop, a phone and a collapsed sidebar, and with focus already on **Help**. It checks that
  the message is on the screen and that the keyboard alone then reaches a refresh.
- `test_answered_removal_moves_focus_only_when_it_was_lost` (delete and leave): 409 and 403 with
  and without moved focus, 403 on a phone, and a confirmed answer with moved focus.

Without the fix 7 of the 9 fail; the two "already on **Help**" cases pass, because they guard
what already worked. Each part of the fix was then removed in turn: always moving focus after a
failure (4 fail), always moving it after a removal (2), ignoring a closed menu (2), and not
scrolling to the message (2).

## Limitations

- On a phone or with the sidebar collapsed, "You left the workspace", "The workspace was
  deleted" and "You no longer have access" are written next to the chooser, which is hidden
  there until the person opens it. Focus now leads to that button, but nothing visible says
  what happened. This was already so and is not fixed here.
- If the control that opens the menu and the message do not fit on one screen, the message
  wins and the focused button is off the screen until the next Tab.
- The tests ran in Chromium only, and no screen reader was used (FP-009).
- An expired session (401) shows the sign-in page as before.

## Next increment

Show the outcome of leaving or deleting where a phone or a collapsed sidebar can see it.

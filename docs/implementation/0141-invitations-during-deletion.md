# Implementation 0141 — Invitations wait for a deletion or a leave

Fixes FP-092. While **Delete workspace permanently** or **Confirm leaving** waited for the
server, the Invitations panel still took clicks. Accepting an invitation then lost the
outcome: the page kept offering the workspace that was gone, and no message said so.

## Changed behavior

- While **Your data** is deleting, leaving or preparing a download, the Invitations panel does
  not react to clicks or the keyboard, and **Go to invitations** is disabled.
- When the answer arrives, the panel works again. Its invitations are still there.
- No API, permission, label or layout change.

## Example

Ana deletes "Old club" on a slow connection and chooses **Accept invitation** for "Choir"
before the answer arrives. The click does nothing. The page then says "The workspace was
deleted.", "Old club" leaves the list, and she can accept "Choir".

## Request and data path

`workspace-data.js` calls `lockNavigation(true)` before the request, which sets `dataSaving`
in `workspace.js`. Accepting calls `loadWorkspaces()`, which clears **Your data** and raises
its version number, so the late answer is dropped as stale. `syncWorkControls()` already kept
the workspace chooser and other navigation locked while `dataSaving` was true. The
Invitations panel was missing from that list, and now has the same condition.

## Why it is structured this way

Access changes, notes and open editors already make the panel inert, so this uses the same
rule. Handling a late answer after a reload would have needed a second way to report a
removal, and the person could still act on a workspace that was about to disappear.

## Validation evidence

`test_invitations_wait_while_a_workspace_is_deleted_or_left` holds the real request, clicks
where **Accept invitation** is, and checks that no decision is sent. It covers delete and
leave, each with the server's real answer and with a 503. After a confirmed answer the
message is shown, the workspace is gone from the list and the chooser has focus. In every
case the invitation can then be accepted. All four cases fail on the earlier code because the
decision is sent. On that code the server had removed the workspace or membership, the page
still offered the workspace, and both status lines were empty.

## Limitations

- After an unconfirmed deletion or leave (such as a 503), the message is shown but keyboard
  focus is on the page body, because the pressed button was disabled while saving. This was
  already so before this change. Fixed in [0147](0147-removal-focus.md).
- The download uses the same lock, but has no test of its own for the panel.

## Next increment

[0147](0147-removal-focus.md), which decides where focus goes after a failed deletion or leave.

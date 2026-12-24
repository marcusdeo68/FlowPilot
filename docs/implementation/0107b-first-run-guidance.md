# Implementation 0107b — First-run guidance: a notice for waiting invitations

The **Invitations** panel is the last section of the workspace page. A friend
who sent their user ID, came back, and saw **Choose a workspace** with **My
workspace** prefilled had nothing telling them that an invitation was waiting
further down. On a phone it was easy to never scroll that far.

## Changed behavior

- When the person has pending invitations, a notice appears directly under
  **Choose a workspace**: "You have a pending invitation to a shared
  workspace." (or "You have 2 pending invitations to shared workspaces."),
  with a **Go to invitations** button that moves focus to the **Invitations**
  heading and scrolls it into view.
- The notice hides when there are none, when the list cannot load, after
  accepting or declining the last one, and on sign-out. **Go to invitations**
  is disabled whenever the Invitations panel is locked (for example while a
  task editor is open).
- The first-run welcome adds: "For a short guide, choose Help at the top of the
  page."
- When the empty-list check behind an empty **Unfinished** list is refused
  (403 or 404), the status now says "This work list is unavailable. Refresh
  your workspaces or retry." next to **Retry work list**, as other refused list
  loads do (#109 audit follow-up). Before, the line was blank.

## Request and data path

No new request. `workspace-invitations.js` already reads
`GET /api/v2/invitations?limit=20` on page load, **Refresh workspaces**,
**Refresh invitations**, and after a decision. `load()` now passes the count to
`showNotice()`, and `clear()` hides it. `syncWorkControls()` in `workspace.js`
sets `goToInvitations.disabled = invitationsPanel.inert`. The notice shows only
a number, set with `textContent`.

## Why it is structured this way

- **Not a live region.** Every workspace reload re-reads invitations; a
  `role="status"` notice would be announced again and again. Screen-reader
  users meet it in reading order under **Choose a workspace**.
  `#invitation-status` inside the panel stays the live region for loading and
  errors.
- **A button, not a `#invitations-heading` link.** Fragment focus and scroll
  differ between browsers, and a link would change the address. The heading has
  `tabindex="-1"`, like the Work items and Feedback headings.
- **No workspace names in the notice.** They come from another person and the
  panel already shows them.
- **If the notice hides while its button has focus,** focus moves to the
  Invitations heading, not the page body.
- **What was cut from the earlier plan.** Every empty view already offers its
  next action as a button to people who can write (Work items, Today,
  Schedule, Notes, Private inbox), so adding more would duplicate them. Folding
  **Create workspace** into a collapsed section would hide a control that three
  code paths focus.

## Example

Ana signs in, copies her user ID, and sends it to Ben. The next day she opens
FlowPilot and sees "You have a pending invitation to a shared workspace." under
**Choose a workspace**. She chooses **Go to invitations**, lands on the
Invitations heading, and chooses **Accept invitation**. The notice disappears.

## Validation evidence

- `tests/test_invitation_notice_browser.py` (Chromium, real PostgreSQL; a
  synthetic teammate invites the browser's person through `MembershipService`):
  - with and without a workspace, the notice shows the singular text, has no
    `role` or `aria-live`, **Go to invitations** focuses the heading in view,
    and accepting hides it;
  - two invitations give the plural text; declining one gives the singular;
    after the other is revoked, **Refresh invitations** hides it;
  - no invitations: hidden; a 503 from the list: hidden, with the panel's
    error; recovery shows it again;
  - the button is disabled while a task editor is open; if the notice hides
    while its button is focused, the heading gets focus;
  - at 360 px, light and dark: no overflow, tap targets, axe.
- `tests/test_unfinished_default_browser.py::test_denied_empty_list_probe_says_unavailable[403, 404]`.
- `tests/test_login_browser.py::test_first_run_creates_private_workspace_in_one_step`
  also checks the Help sentence.
- The 8 notice cases, the 2 denied-probe cases and the Help assertion
  (11 in all) fail with main's web files (7442997). Making the notice
  `role="status"` fails the first test's two cases.
- No existing assertion changed.

The first CI run also exposed FP-079. With a fast checklist validation
response, the disabled Add step button could retain focus until the code
enabled it again. The handler now checks whether focus needs recovery
before unlocking the controls and focuses the correction field afterward.
`test_fast_checklist_validation_returns_focus_to_new_step` reproduces this
ordering with an immediate 422. It failed on `5fa0a65`.

## Limitations

- Invitations are read on page load and on the refresh actions above, not
  polled, so an invitation sent while FlowPilot is open appears after a
  reload or **Refresh invitations**.
- The API returns up to 20 invitations. When the page is full, the notice
  says **at least 20**. A Chromium regression with 21 real invitations
  verifies that the notice reports this lower bound.
- A read-only session sees the notice, but the panel offers no **Accept
  invitation** there (pilot sign-ins can write).
- If the notice hides while its own button has focus and the Invitations
  panel is inert (a workspace reload is in progress), the heading cannot take
  focus and focus falls to the page. Reaching this needs focus on a button
  that is already disabled in that state.
- Screen-reader and device checks remain under FP-009.

## Next increment

FP-078, clearing the pending reopen when the person picks a view or filter
themselves, was fixed in [0136](0136-reopen-precedence.md).

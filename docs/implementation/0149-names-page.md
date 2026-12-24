# 0149 - Names in shared workspaces: page

**Do not deploy this, or 0140, until everyone in the pilot has received the updated privacy
notice in [PILOT_CHECKLIST](../PILOT_CHECKLIST.md).**

## What changed

People in a shared workspace see each other's names instead of only ID codes. The server part
is [0140](0140-names.md); nothing on the server changed here.

- **Invitations** has an optional form, **Your name (optional)**, with **Save name** and
  **Remove name**. The approved notice is beside it.
- **Workspace access** shows names with IDs in **Members** and **Recent access changes**
  (owners), and in a new **People** list (members and observers). It also shows your own name,
  **Change name**, and the account you signed in with.
- The sidebar says "Signed in as Ana" once a name is set, and the sign-in ID until then.
- Pressing a sidebar button while Invitations is open now always works. Closing the panel used
  to move the button away before the click landed, which the longer panel made easy to hit.

## Who sees what

| | Owner | Member or observer |
| --- | --- | --- |
| Active person | Name and full ID | Name and first 8 characters of the ID |
| No name set | "No name yet" and the ID | The same |
| Left or removed | ID only, marked Inactive | Not listed |
| Pending invitation | ID only | Not listed |

## Request and data path

Saving sends `PUT /api/v2/me/name`. The page then shows the name the server returned, not the
one typed. A refusal shows the server's fixed text and keeps what was typed.

Opening Workspace access calls `GET /workspaces/{id}/people` for every role. Owners also load
members, history and invitations as before. Those still hold only user IDs, and the page looks
each ID up in the people list. Someone who left is not in that list, so no name can appear for
them, even in old history rows.

Names are kept only in memory. They are cleared on sign-out, on a workspace switch and when a
request is refused, and an answer that arrives after that is ignored.

## Why it is built this way

**A name is untrusted text.** Anyone can type any name, including another member's. So:

- It is always plain text (`textContent`) in its own `<bdi>` element. A right-to-left name
  cannot move the ID or the role beside it.
- The ID always follows the name in a separate element. Owners act on people, so they see the
  full ID there.
- Role menus and buttons are named ID first for screen readers: "Remove access for ID 3f2a…,
  Ana". Actions send the full user ID and the server decides, as before.
- "(you)" is added by the page. The server refuses brackets in names, so nobody can type it.
- Stacked accents are cut at the name's own line, so they cannot cover another row.

**The notice is on the page word for word.** The owner approved the text on 2026-12-22.
`tests/test_names_notice.py` compares both the page and PILOT_CHECKLIST with it. The sentence
about who can see a name is always visible, and **About your name** opens the rest. Adding a
name is optional, so saving one is the choice; no separate acceptance is recorded.

## Example

Two people are both called Ana. The owner sees "Ana, ID 3f2a91c4-…" and "Ana, ID 9b07d2e1-…"
and compares the ID with the one the right Ana sent. The owner removes the second Ana. Her row
now shows only her ID, marked Inactive, and history says "ID 9b07d2e1 · Member · Inactive".

## Validation

`tests/test_names_browser.py` covers, in Chromium with PostgreSQL: setting, changing and
removing a name; each role's view; two people with the same name; hostile markup and
right-to-left names; invitation, joining and removal; sign-out, switching and late answers;
failed saves; read-only sessions; and 390, 768 and 1440 px in light and dark with axe,
44 px targets and a 100-character name.

The tests were checked by breaking a copy of the code: no isolation around names, late answers
not ignored, the panel closing before the click, and typed text overwritten by a reload. Each
made a test fail.

One existing test looked for a teammate's bare ID in the members list by exact text. The row now
says "ID …", so the test looks for the ID anywhere in the list, which is stricter.

## Limitations

- Shared tasks still do not say who added them.
- Another person's new name appears after **Refresh access details** or reopening the view.
- `/people` returns at most 100 people. Beyond that the page says so, and an owner sees only
  the ID for the rest.
- The notice's account-removal paragraph does not yet say that the name is deleted too. The
  owner has not approved words for that.

## Next

The owner sends the notice, then this and 0140 can be merged and deployed together.

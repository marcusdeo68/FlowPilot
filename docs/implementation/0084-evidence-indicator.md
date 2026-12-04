# Implementation 0084 — Show View source evidence only when there is evidence to see

The 0079 walkthrough found **View source evidence** on every task, including
tasks typed in by hand. On those tasks it only ever opened "No source evidence
available." (FP-066). This increment hides the button unless the person
looking at the task can see at least one piece of its evidence.

## Changed behavior

- Every work item in an API response now carries `has_evidence`. It is true
  only when `GET /work/{id}/evidence` would return at least one entry for the
  person asking, right now.
- The workspace page shows **View source evidence** only when
  `has_evidence === true`. A missing or false value hides it, so an older
  server fails closed.
- A task accepted from the private inbox links its source as private. Its
  creator sees the button. If they share the task, other members see the
  task but no button, just as the evidence endpoint shows them nothing.
- No migration, setting, dependency or Content Security Policy changed.

## Example

Alex accepts "Book the venue" from their private inbox, then shares it with
the workspace. Alex's row shows View source evidence and opens the excerpt.
Sam, a member, sees "Book the venue" under Shared work with Start task and
Edit task, but no evidence button. Before this change Sam's button opened
"No source evidence available.", which also hinted that something might be
there.

## Request and data path

1. A work route (`/work`, `/work-page`, `/work-page/sorted`, `/work-due-page`,
   `/work-week`, a single item, an edit, a transition, a share, an evidence
   link, a checklist read or write, the share preview) calls `WorkService`.
2. Inside the same transaction, before it returns, the method passes its items
   to `WorkService._with_evidence(connection, member, items)`.
3. That helper runs **one** query for the whole response:
   `SELECT DISTINCT e.work_id, e.visibility, s.owner_id FROM evidence_links e
   JOIN source_items s … WHERE e.workspace_id = :workspace AND e.work_id =
   ANY(:ids)`. The join is the one the evidence endpoint uses, so links to
   erased or purged sources drop out the same way.
4. Each row is decided by `access.may_see_evidence(member, workspace, owner,
   visibility)`: the viewer owns the source, or the link is `summary_shared`
   or `excerpt_shared`. That is exactly when `visible_evidence` returns a
   non-empty projection, and a parity test checks both functions for every
   visibility.
5. The item is copied with `has_evidence` set, and `renderItem` in
   `workspace.js` attaches the button only when it is true.

The My data export sets the same field from the evidence list it already
exports beside each item.

## Why it is structured this way

- **The decision lives in the policy module.** The rule depends on the
  viewer's user ID, not their role, so it keeps "workspace owners do not
  inherit access to private messages". Writing it once in Python, next to
  `visible_evidence`, means the indicator cannot drift from the endpoint
  without the parity test failing. An `EXISTS` subquery copied into every
  `SELECT *` and `RETURNING *` would repeat the rule in about fifteen places.
- **One batched query per response, not one per item.** A test counts the SQL
  statements for a 20-item page and checks that the count does not grow with
  the number of items. The query uses the `evidence_links` primary key
  (`workspace_id, work_id, source_id`), so no index was added.
- **A boolean, not a count.** A count of shared entries would add nothing the
  button needs and would be one more number to keep private.

## Validation evidence

- `tests/test_evidence_indicator.py` (PostgreSQL):
  - `may_see_evidence` matches `visible_evidence` for every visibility, and it
    refuses unknown visibilities and other workspaces.
  - A typed task is false for the owner, member and observer.
  - A private link is true only for its source owner. The workspace owner and
    the observer get false, and the evidence endpoint returns `[]` for them.
  - Summary- and excerpt-shared links are true for every reader. A non-member
    is refused.
  - Deleting the link clears the flag.
  - The flag is correct, per viewer, on `/work`, `/work-page`, search, sorted,
    sorted search, `/work-due`, `/work-due-page`, `/work-week`, an edit, a
    transition by the creator and by the owner, a checklist add and read,
    the share preview and the share response.
  - A 20-item page runs the same number of statements, with one evidence
    query, whether 1 or 12 items have evidence.
- `tests/test_evidence_indicator_browser.py` (Chromium): the owner sees the
  button on an accepted inbox task but not on a typed task, and it survives
  Start task. After the owner shares the inbox task, a member sees the task
  without the button and sees the button on their own accepted inbox task.
  "No source evidence available." still appears if the evidence is gone by
  the time the button is pressed.
- Three existing browser tests changed with the behavior, without weakening:
  the read-only row of a typed task now has no buttons at all, the
  late-response evidence race uses an accepted inbox task, and the saved-task
  test also checks that the button survives Start task.

## Limitations

- The flag is read with the list. If evidence is linked or erased later, the
  button appears or disappears on the next load. Pressing a stale button
  shows "No source evidence available."
- Linking private evidence used to increase the task's version and add an
  `evidence_linked` entry to its history that other readers of a shared task
  could see (FP-068). [0085](0085-private-evidence-history.md) fixes that.

## Next increment

FP-068 ([0085](0085-private-evidence-history.md)), then hiding **View blocked
tasks** in Today when nothing is blocked.

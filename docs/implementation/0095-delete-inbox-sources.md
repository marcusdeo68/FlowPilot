# Implementation 0095 — Delete a Private inbox source permanently

Anything pasted into **Private inbox**, whether typed, sent from a note with
**Review as task**, or produced by AI suggestions, stayed until its owner left
or deleted the workspace. A pilot user who pasted a personal message by mistake
could not remove it. 0091 and 0092 both listed this as the remaining gap.

The same migration also closes FP-070 from the #95 audit: the note deletion
guard now requires a writing role and re-checks that the note is still archived.

## Changed behavior

- In **Private inbox**, open a source. Its details offer **Delete permanently…**
  to its owner when they can write.
- The button is hidden while the source is used as evidence by a task. For a
  suggestion accepted into a task that still exists, the details say "A task
  uses this source. To delete it, cancel and delete that task first; shared
  tasks cannot be deleted." Once that task is deleted
  ([0092](0092-delete-canceled-work.md)), the button returns.
- **Delete permanently…** opens a confirmation below the actions: "Delete this
  source permanently? This cannot be undone." It adds "Its task suggestion is
  deleted too." when there is a suggestion, and "Other suggestions from the same
  text keep their own copy." for an AI suggestion. It offers **Delete source**
  and **Keep source**. Focus starts on **Keep source**, and **Keep source** or
  Escape closes it and returns focus. The source text is never repeated, and the
  rest of the inbox waits until it closes.
- **Delete source** removes the source, its task suggestion and that suggestion's
  history. The list reloads, the status reads "Source deleted.", and focus moves
  to **Refresh inbox**.
- Sources made from notes can be deleted like any other. The note stays, and
  **Review as task** makes a new copy.
- Read-only sessions and observers see no delete button, as before.

## Example

A pilot user pastes a message with a phone number into **Add source**, asks for
a suggestion, and then notices the mistake. They open it, choose **Delete
permanently…**, and then **Delete source**. The source, its pending suggestion,
the suggestion's history and the source's creation record are gone, and their
download no longer contains them. Their other sources are untouched.

## Request and data path

1. `workspace-inbox.js` sends `POST /api/v2/workspaces/{ws}/sources/{id}/delete`
   with the CSRF token and no body. The request counts toward the account-wide
   write limit.
2. `workspace_api.py` checks write access and calls
   `WorkService.delete_source`. That runs in one transaction:
   1. Resolve the caller as an active owner or member with write scope.
   2. Lock the source's suggestion (`FOR UPDATE`), then the caller's own source.
      Another person's source is 404.
   3. Refuse with 409 if any evidence link uses the source, or if a suggestion
      appeared after the first lookup.
   4. Insert a `source` erasure grant. The database checks that the source is
      the grant user's, has no evidence link, and that they are still an active
      owner or member.
   5. Delete the suggestion's `proposal_events` and the suggestion, then the
      source's `source_created` audit row and the source, then release the grant.
3. The route returns 204. The browser reloads the list.

Migration `0025_source_deletion`:

- adds the nullable `erasure_grants.source_id`, the `source` scope, and a check
  that only `source` grants name a source;
- adds a `source` branch to `guard_history_delete()`. It checks the table first,
  then re-checks that the source is still the owner's and unused, and only then
  allows that source's `source_created` row or its own suggestion's events;
- gives the `note` check a writing-role rule and the `note` branch an archived
  re-check (FP-070). The member, workspace and work fragments are copied
  unchanged from 0024, as decision 0013 asks, and the downgrade restores 0024's
  functions exactly (a test compares them).

`link_evidence` and `ProposalService.suggest` now read the source `FOR KEY
SHARE`. If a deletion holds the source, they wait and then find it gone (404),
instead of failing on a foreign key.

## Why it is structured this way

- **Only unused sources.** Removing evidence would change tasks other members
  may read, and their history. Deleting the task first keeps that decision with
  the task's own rules: private and canceled (0092).
- **Delete the suggestion too.** A suggestion means nothing without its source,
  and its foreign key requires the source. Unlike 0092, nothing is left that
  could be suggested again as new.
- **No version.** Sources never change. The one change that matters, becoming
  evidence, is re-checked under the lock and again by the database.
- **Lock order.** Accepting a suggestion locks it and then needs the source.
  Deleting does the same, so the two cannot deadlock. A suggestion made between
  the first two locks is caught by the unlocked re-check and returned as 409.
- **Each AI suggestion is its own source.** Several may share one paste, and
  some may already be evidence, so they are deleted one by one.
- **A catalog test.** `test_source_foreign_keys_are_all_handled` lists every
  table that references `source_items` and `task_proposals`.

See decision 0046.

## Validation evidence

- PostgreSQL (`tests/test_source_deletion.py`, 16 tests):
  - the HTTP lifecycle: 401; 403 for outsiders, read-only sessions and
    observers; 404 for the workspace owner, another workspace and unknown IDs;
    204 with no body. Afterwards the source, suggestion, queue, export and a
    new suggestion request no longer find it, and a sibling with its history is
    untouched;
  - pending, corrected, dismissed, and accepted-then-task-deleted suggestions
    are deleted with their history. A live accepted task, or evidence linked
    through the API, gives 409;
  - note copies: the note and its history stay, and a later review makes a new
    copy; a `deleted-note:` copy is deletable;
  - AI: deleting one candidate keeps its sibling's text and the usage records;
  - the foreign-key catalog;
  - grant guards: evidence in use, another member's source, another workspace,
    an unknown source, another user, an owner who became an observer, a
    deactivated owner and a missing target are refused. Under a valid grant, a
    sibling's history, another suggestion's events, work history, `note_events`,
    an update and a truncate stay append-only, and so do the source's own rows
    after it becomes evidence or changes owner in the same transaction. An
    unreleased grant fails at commit;
  - FP-070: a note grant for an observer is refused, and a note restored after
    its grant keeps its history;
  - races: delete against accept, dismiss, correct, link evidence, a second
    delete and a first suggestion end with no database error and no grant;
  - a deterministic lock test: `link_evidence` waits for a deletion and returns
    `SourceNotFound`;
  - a migration round trip to `0024_work_deletion` and back.
- Mutation checks, each failing a named test: removing the service evidence
  check, the `source` branch re-check, `FOR KEY SHARE` in `link_evidence`, the
  note role rule, or the note archived re-check.
- Five migration-head assertions now name `0025_source_deletion`; nothing else
  in them changed.
- Chromium (`tests/test_source_deletion_browser.py`, 10 tests): the keyboard and
  focus flow with a hostile summary and list locking; a pending suggestion; a
  source used by a task, then deleted after its task; a 409 after acceptance in
  another tab; a lost response; a rate-limited retry; a source deleted
  elsewhere (404); a 403 that focuses **Refresh inbox**; the AI wording and a
  read-only member; a 360 px phone with axe. Removing the 429 branch, the focus
  hand-off, or the rule that hides the button for a source in use fails its
  test.
- Builder runs: 314 related PostgreSQL tests (note and work deletion, inbox,
  suggestions, note suggestions, AI suggestions, my data, evidence privacy,
  storage, request and write limits, feedback); all 228 browser tests; the
  hosted image rehearsal (`alembic heads` shows `0025_source_deletion`, smoke
  checks before and after the migration); ruff, format and pyright 1.1.407
  clean.

## Limitations

- A source used by a shared task cannot be deleted, because shared items cannot
  be deleted. Leaving the workspace redacts it.
- Each AI suggestion keeps the whole pasted text until it is deleted.
- Evidence linked through the bearer API is not visible to the browser, so the
  button shows and the server answers 409.
- There is no undo.

## Next increment

Measure the Railway pilot (FP-044), or the next pilot feedback item.

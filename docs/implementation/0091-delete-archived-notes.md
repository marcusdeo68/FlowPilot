# Implementation 0091 — Delete an archived note permanently

Private notes ([0024](0024-private-sticky-notes.md)) could be archived and
restored, but never removed. A friend who wrote something they no longer wanted
kept could only delete their whole workspace. 0024 and SECURITY both listed
note deletion as future work.

## Changed behavior

- In **Notes**, choose **Archived notes**. Each card you wrote offers **Restore
  note** and **Delete permanently…**. Active notes never offer deletion, so a
  note is always archived first, like a trash can.
- **Delete permanently…** opens a confirmation inside that card: "Delete this
  note permanently? This cannot be undone. Copies already sent to your Private
  inbox stay there." with **Delete note** and **Keep note**. Focus starts on
  **Keep note**. **Keep note** or Escape closes it and returns focus. Only one
  confirmation is open at a time, and it never repeats the note text.
- **Delete note** removes the note and its edit history. The list reloads, the
  status reads "Note deleted.", and focus moves to **Note view**.
- Copies made with **Review as task** stay in **Private inbox** with their
  summary, excerpt, suggestion state and task evidence. They lose only their
  link to the deleted note.
- Read-only sessions and observers see no note buttons, as before.

## Example

A pilot user writes "Gift idea: <surprise>", edits it, archives it, and later
deletes it. The note and its three history rows (created, edited, archived) are
gone, and their export no longer contains it. The task she created from an earlier version
still shows that version's text as evidence.

## Request and data path

1. `workspace-notes.js` sends `POST /api/v2/workspaces/{ws}/notes/{id}/delete`
   with `{"expected_version": n}` and the CSRF token. The request counts toward
   the account-wide write limit.
2. `notes_routes.py` validates the body (`NoteDelete`: a strict integer ≥ 1 and
   nothing else; otherwise 422 `Invalid note request`).
3. `NotesService.delete` runs in one transaction:
   1. Resolve the caller as an active owner or member with write scope.
   2. Lock the caller's own note (`FOR UPDATE`). Another author's note, even
      for the workspace owner, is 404. A stale version or an active note is 409.
   3. Insert a `note` erasure grant naming that note. The database trigger
      checks that the grant's user wrote the note, that it is archived, and
      that they are still an active member.
   4. Detach Private inbox copies: `note_id` and `note_version` become NULL and
      the reference becomes `deleted-note:<random UUID>`. Copies reference
      `note_events`, so this must happen before the history is deleted.
   5. Delete the note's `note_events`, then the note, then release the grant.
4. The route returns 204. The browser reloads the archived list.

Migration `0023_note_deletion` adds the nullable `erasure_grants.note_id`, the
`note` scope, a check that only `note` grants name a note, and a `note` branch
in `check_erasure_grant()` and `guard_history_delete()`. The member and
workspace branches are copied unchanged from 0015, as decision 0013 asks.

## Why it is structured this way

- **Archive first.** Deleting from the active list would be one mis-tap away on
  a phone. The server enforces it as a state rule, not just a hidden button.
- **Hard delete under a per-note grant.** History tables are append-only. The
  0014 grant pattern lets one transaction delete exactly the rows the database
  agrees to, and forces the grant to be released before commit. A member-scope
  grant would have allowed deleting all of the author's note history, and a
  session setting could outlive the transaction (0062a).
- **Detach, don't delete, the inbox copies.** They can be evidence for tasks,
  including excerpts shared with other members. Deleting them needs its own
  source-deletion design. Refusing to delete reviewed notes would make most of
  them undeletable.
- **A random reference.** A manual source may legally be named
  `note:<id>:v1`. A random `deleted-note:` label cannot collide with it and no
  longer names the deleted note.
- **No tombstone.** Only the author could ever read the note, so nothing needs
  to remember it existed. Workspace deletion keeps one because a workspace is
  shared.

While writing the tests, a `note` branch written as one `IF` raised "record
`old` has no field `note_id`" on other history tables, because PL/pgSQL does
not skip the remaining operands. The delete was still refused, but by accident.
The branch now checks the table before reading `note_events` columns, and a
test covers `audit_events` under a `note` grant.

See decision 0044.

## Validation evidence

- PostgreSQL (`tests/test_note_deletion.py`, 7 tests):
  - the HTTP lifecycle: 401, 403 for outsiders, read-only sessions and
    observers, 404 for the workspace owner, other workspaces and unknown IDs,
    422 bodies, 409 for active and stale notes, 204;
  - afterwards the list, export, edit, state and review routes no longer find
    it, and other notes and their history are untouched;
  - inbox copies keep their summary, excerpt, suggestion state and task
    evidence, with distinct `deleted-note:` references, even next to a manual
    source named `note:<id>:v1`;
  - grant guards: an unarchived note, another member's note, another workspace,
    a missing note and a deactivated author are refused; the `note` target
    check; under a valid grant, another note's history, an update, a truncate
    and `audit_events` stay append-only; an unreleased grant fails at commit;
  - races: delete against restore and delete against delete leave exactly one
    winner;
  - a migration round trip to `0022_evidence_event_audience` and back.
- Chromium (`tests/test_note_deletion_browser.py`, 6 tests): the keyboard and
  focus flow with a hostile note body, a stale delete, a lost response that
  keeps navigation locked, a rate-limited retry, a read-only member, and a
  360 px phone with axe. Five of the six fail on the earlier notes code (the
  read-only case already held). Removing the 429 branch or the focus hand-off
  fails its test.
- Three migration-head assertions now name `0023_note_deletion`; nothing else
  in them changed.
- Builder runs: 221 related PostgreSQL tests (notes, note proposals, my data,
  feedback, write limits, evidence privacy, request limits); 17 notes, my-data
  and login browser tests; 24 phone/axe, dark-mode, layout, Firefox/WebKit
  smoke and preview tests; the hosted image rehearsal (`alembic heads` shows
  `0023_note_deletion`, smoke checks before and after the migration); ruff,
  format and pyright 1.1.407 clean.

## Limitations

- Private inbox copies stay, under a `deleted-note:` reference, until the author
  leaves the workspace or deletes it. There is no way yet to delete a single
  source.
- Only archived notes can be deleted, and only by their author.
- There is no undo.

## Next increment

Delete a private task or event made by mistake (0092). It needs the same grant
pattern with a `work` scope, and must handle checklist steps, evidence links,
recurrence links and audit history, and refuse shared items.

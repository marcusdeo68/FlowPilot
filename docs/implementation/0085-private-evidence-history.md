# Implementation 0085 — Private evidence links leave no trace for other readers

FP-068, found while planning [0084](0084-evidence-indicator.md): when a
member linked a **private** source to a task other people could read, nothing
about the evidence leaked, but its traces did:

- `GET /work/{id}/history` showed everyone an `evidence_linked` event;
- the task's `version` and `updated_at` moved, so it jumped to the top of
  "recently updated", invalidated other readers' list cursors, and forced
  their next edit to reload;
- the My data export included that event, and counted other people's private
  links and events toward its row caps, so they could make someone else's
  export fail with 413.

Together they told other members that someone had linked something private.

## Changed behavior

- An `evidence_linked` event is shown to its actor, who always owns the linked
  source, and, for `summary_shared` or `excerpt_shared` links, to everyone who
  can read the work item. Private-link events are shown only to their actor,
  in history and in the export.
- Linking a private source no longer changes the task's `version` or
  `updated_at`. The event is written at the current version, so no reader sees
  a gap in the numbering. Linking a shared source still increments both.
- The export filters evidence and history in SQL before its caps, so only rows
  the member may see count toward `EVIDENCE_LIMIT` and `HISTORY_LIMIT`.
- Events written before this change don't record which kind of link they
  describe. They are treated as private, so only their actor sees them (fail
  closed).
- The linker's own checks are unchanged: the row lock, `expected_version`
  (stale gets 409), source ownership, and one link per source (a repeat gets
  409 and writes no second event).

## Example

Ana owns "Plan the trip", shared with the workspace at version 1. Ben, a
member, links a private note to it. Ben gets version 1 back, with
`has_evidence: true`, and his history shows `created` then `evidence_linked`.
Ana and the observer still see version 1, the same update time, and only
`created`. Their next edit with `expected_version: 1` succeeds. Had Ben linked
with `summary_shared`, everyone would see version 2 and the event, as before.

## Request and data path

1. `POST /work/{id}/evidence` reaches `WorkService.link_evidence`. It locks the
   row, checks the version and source ownership, and inserts the link.
2. For a shared link it bumps the version and update time. For a private link
   it keeps the locked row unchanged.
3. `_audit(..., evidence_visibility=visibility)` writes the event with the new
   `audit_events.evidence_visibility` column (migration
   `0022_evidence_event_audience`). A check constraint allows the column only
   on `evidence_linked` rows and only with the three visibilities.
4. `WorkService.history` and the export's history query add
   `VISIBLE_HISTORY_SQL`: the row is not an evidence event, or its actor is the
   reader, or its recorded visibility (NULL counts as private) is shared. The
   export's evidence query adds `VISIBLE_EVIDENCE_SQL` before its cap.

## Why it is structured this way

- **Only shared links bump the version.** Share review binds to the version so
  an older review can't share newer content. Sharing publishes only the
  shared projection of each link, and a private link has none, so it can't
  change what an earlier review approved. A shared link still bumps the
  version and invalidates an older review, which a test checks.
- **Bumping for private links on private tasks would still leak.** Every other
  version change has a visible event, so after sharing, a jump from version 1
  to 3 would point to a hidden event. The rule depends only on the link's
  visibility, not the task's, so it also has no race with sharing.
- **Record the audience at write time.** An audit event has no `source_id` (a
  constraint forbids it on work events), one actor can hold links with
  different visibilities on one task, and leaving or purging deletes links.
  Joining to `evidence_links` at read time would have nothing reliable to join.
  A column filled when the event is written still works after the link is
  gone.
- **NULL means private.** Old rows can't be backfilled safely (audit rows are
  append-only, and the visibility can't be inferred), so they fail closed. The
  pilot has not started, so few such rows exist.
- **One rule in two languages.** The SQL fragments mirror
  `access.may_see_evidence` with the actor as the source owner. A parity test
  evaluates both for every combination.
- **The downgrade refuses** once any visibility is recorded, like 0017 and
  0018: dropping the column would show private-link events again.

## Validation evidence

`tests/test_evidence_history_privacy.py` (PostgreSQL, 26 cases):

- The SQL rules match `may_see_evidence` for every actor, visibility and
  operation.
- Private link on a shared task: the version and update time are unchanged for
  everyone, other readers' history is only `created`, the linker's shows the
  event, and the owner's `/work-due-page` cursor at version 1 still works.
- A shared link (both kinds) moves the version and shows the event to all.
- Private links before and after a share review don't block sharing. The
  observer sees `created`, `shared` with no gap, and no evidence.
- A shared link after the review still makes the old review fail with 409.
- A stale version still gets 409, and a repeated source gets 409 with one
  event.
- An event recorded without a visibility is hidden from the owner and
  observer in history and the export.
- After the linker leaves, the event stays in the database but hidden.
- The owner's export excludes the member's private evidence and event, and
  passes when caps of 1 would fail the member's export with 413.
- Migration round trip; the constraint rejects a visibility on a `created`
  event and an unknown value; the downgrade is refused (SQLSTATE 23514) once a
  visibility is recorded.

With the history and evidence filters disabled, five of these tests fail.
With the version bump restored for private links, three fail. The schema head
tests in `test_feedback.py` and `test_write_limits.py` now expect revision
0022.

## Limitations

- Old events with no recorded visibility stay hidden from everyone but their
  actor, even if their link was shared. Old version gaps can't be removed from
  append-only history.
- Two different private links sent with the same `expected_version` now both
  succeed, because neither changes the version.
- If a future path links someone else's source, it must also record the
  source owner on the event; a comment in `link_evidence` says so.
- A departed member's private-link events on shared work remain in the
  database, hidden from everyone.

## Next increment

Hide **View blocked tasks** in Today when nothing is blocked.

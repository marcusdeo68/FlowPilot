# Implementation 0062a — Download your data and leave a workspace

A new **Your data** view lets a member:

- download what they can see in a workspace as JSON;
- leave the workspace permanently.

Leaving deletes the member's private notes, private items, and private sources
in that workspace. Shared items they added stay with the workspace, following
the owner's decision of 2026-11-30.

## Example

Sam is a member of "Book club". Under **Your data**, Sam chooses **Download my
data** and gets `flowpilot-export-<workspace id>-<time>.json`. Then Sam chooses
**Leave workspace…**. The confirmation says it deletes two private notes and
one private item, and that one shared task stays. Sam chooses **Confirm
leaving**:

- Book club leaves Sam's workspace list.
- The owner still sees the shared task and its history.
- Sam cannot rejoin.

## Request and data path

- **`GET /api/v2/workspaces/{id}/my-data`.** Returns Sam's role, membership
  version, `can_leave` (false only for the last active owner), and the counts
  leaving would delete and keep. It uses the same rules as the purge.
- **`GET /api/v2/workspaces/{id}/export`.** Returns one JSON document from a
  single REPEATABLE READ snapshot. It contains:
  - account and workspace details;
  - projects;
  - every work item the member can see, with evidence projected through
    `visible_evidence` and the history the member may see (since
    [0085](0085-private-evidence-history.md), other people's private evidence
    links and their events are filtered out before the caps);
  - the member's own sources (with any suggestion) and notes.

  It is an attachment marked `no-store`. A cookie request must carry the tab's
  CSRF token, as reminders do. Each list is capped, and going over a cap
  returns 413 rather than a truncated file.
- **`POST /api/v2/workspaces/{id}/leave`** with `{expected_version}`. In one
  transaction it:
  1. Locks the workspace, then the caller's membership. This is the same lock
     order as owner changes.
  2. Checks the version and the last-owner rule.
  3. Marks the membership inactive with `left_at`.
  4. Writes a `membership_changed` event with the member as both actor and
     target.
  5. Calls `erasure.purge_member`.
- **What `purge_member` changes:**
  - It revokes pending invitations the member sent.
  - It deletes their suggestions, plus any evidence links that do not share
    fields onto workspace-visible work.
  - It deletes their private work and its history.
  - It deletes sources no longer linked to anything.
  - Kept sources lose their note link. Their private reference is replaced with
    a random `removed-source:` label, and their excerpt becomes `(removed)`
    unless a link shares it.
  - It deletes their notes and note history.
- **Reactivation is blocked.** The owner cannot reactivate someone who left
  (409). Invitations already refuse anyone with an existing membership row.

## Why it is structured this way

- **A transaction-scoped erasure grant.** History tables are append-only, and
  notes, sources, and private work all carry history rows. Migration
  `0014_member_erasure` replaces the edit triggers on `audit_events`,
  `note_events`, and `proposal_events` with `guard_history_delete`. It still
  rejects every UPDATE, DELETE, and TRUNCATE unless the current transaction
  holds a row in `erasure_grants`. That row:
  - is keyed to `pg_current_xact_id()`, and a forged ID is rejected;
  - can only name a member the database itself shows has left;
  - allows deleting only that member's rows in that one workspace, and only
    their private work and unlinked sources;
  - must be deleted before commit, or the commit fails.

  Uncommitted rows are invisible to other transactions, so pooled connections
  and other sessions never see an open grant. A session setting (`SET`) was
  rejected because it can outlive the transaction on a pooled connection.
- **Leaving is permanent.** Rejoining would need a way to tell a returning
  member from a removed one, and it is not needed for the pilot.
- **Per-workspace export.** It reuses the exact read rules and stays small.

## Validation evidence

- **PostgreSQL (`tests/test_my_data.py`).**
  - Summary counts and `can_leave`.
  - Export matches the visibility rules:
    - the member sees their private item;
    - the owner sees only shared evidence fields;
    - observers can export with read scope;
    - other workspaces return 403.
  - The 413 cap.
  - The cookie CSRF binding: no token or a wrong token returns 401, a
    cross-site request returns 403, and a correct token returns 200.
  - A full leave with exact deleted and kept rows. Shared work, history, and
    evidence survive for the owner.
  - After leaving, access is lost, a second leave returns 403, reactivation
    returns 409, and the event is recorded.
  - A stale version and a read-only token are rejected.
  - The last owner gets 409. An owner who leaves revokes their pending
    invitation.
  - Two owners leaving at once keep exactly one owner.
  - Guard tests:
    - without a grant, history cannot be deleted, updated, or truncated;
    - a grant is refused for an active member or a foreign transaction ID;
    - an unreleased grant fails the commit;
    - a grant cannot delete another member's history, update rows, or
      truncate;
    - an open grant is invisible to other transactions;
    - the migration round-trips.
- **Chromium (`tests/test_my_data_browser.py`).**
  - Download parses to the expected JSON.
  - Leave goes through confirm, cancel, and confirm again, with managed focus.
    The workspace leaves the list and the database confirms the deletions.
  - The last owner sees why they cannot leave.
  - At 360 px: no overflow, 44 px targets, and zero serious or critical axe
    violations.

## Limitations

- **No rejoining.** People who leave cannot rejoin. Members the owner removed
  (not left) keep their private data until a later increment.
- **No fresh sign-in.** Leaving needs no fresh sign-in, only the confirmation
  step.
- **Backups.** Deleted data may persist in database backups until they expire.
- **Database role.** The guard defends against mistakes and injection, not
  against someone holding the database role, who could disable triggers
  (FP-010).

## Next increment

Delete a workspace when you are its only member (0062b), then retention.

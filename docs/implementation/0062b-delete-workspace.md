# Implementation 0062b — Delete a workspace

An owner who is the only active member can delete the workspace and everything
in it from **Your data**. They must type the workspace's exact name first.
Only a minimal record remains: the workspace ID, who deleted it, and when.

## Example

Ana made "Trip planning" for herself and no longer needs it. Under **Your
data**, she types `Trip planning`. **Delete workspace permanently** becomes
available, and she chooses it. The workspace disappears from her list. If it
was her only workspace, the first-run welcome appears again.

## Request and data path

`POST /api/v2/workspaces/{id}/delete` with `{expected_version, confirm_name}`
runs in one transaction:

1. **Lock and check the owner.** It locks the workspace row, then the caller's
   membership. The caller must be an active owner, and the version must match.
2. **Check the name.** The trimmed `confirm_name` must equal the workspace
   name.
3. **Wait for writers.** It locks every membership row of the workspace, which
   waits for in-flight writers. Invitation acceptance and member adds take the
   same workspace lock first, so they are serialized with deletion. If anyone
   else is active, the request fails with 409.
4. **Purge.** `erasure.purge_workspace` takes a `workspace` erasure grant and
   deletes in foreign-key order: invitation events, invitations, evidence,
   suggestions, history, sources, notes, work, projects, workspace events,
   memberships, and the workspace itself.
5. **Record and release.** It writes the `workspace_erasures` record and
   releases the grant.

`GET /my-data` now also returns `can_delete`.

## Why it is structured this way

- **Database-checked grant.** Migration `0015_workspace_erasure` extends the
  0014 grant with a `workspace` scope. The database itself checks that the
  grantee is an active owner and that nobody else is active. That grant may
  delete history only for that workspace, never UPDATE or TRUNCATE. It must be
  released before commit.
- **Record needs a grant.** The erasure record can only be inserted while
  holding a matching grant. It is append-only.
- **Other members block deletion.** Members must leave, or be removed, first.
  That way no one loses a workspace they still use.
- **Typed name.** Typing the name confirms a destructive action without
  needing script-free CSP exceptions or a fresh sign-in.

## Validation evidence

- **PostgreSQL (`tests/test_my_data.py`):**
  - A member cannot delete (403).
  - An owner cannot delete while others are active (409).
  - A wrong name or stale version gets 409.
  - After the observer is removed and the member leaves, deletion leaves zero
    rows in every table with a `workspace_id` column. The test finds those
    tables from the database catalog, so new tables are caught. Invitation
    events and the workspace row are also gone.
  - Workspace B is unchanged, and the erasure record names the owner.
  - Guard tests:
    - no workspace grant while others are active;
    - no erasure record without a grant;
    - a grant for one workspace cannot delete another workspace's rows,
      update rows, or truncate.
  - Deletion racing an invitation acceptance: exactly one succeeds.
  - The migration round-trips.
- **Chromium (`tests/test_my_data_browser.py`):**
  - The delete button stays disabled until the exact name is typed.
  - Deletion returns to first run, and the database confirms it.
  - axe reports no serious or critical issues.
  - A member sees why they cannot delete.

## Limitations

- **Permanent.** Deletion cannot be undone. Backups may keep data until they
  expire.
- **No fresh sign-in.** Deleting needs no fresh sign-in, only the typed name.
- **Account deletion is manual.** Removing a whole account is an owner runbook,
  not a feature (see the [pilot guide](../PILOT_GUIDE.md)).

## Next increment

Retention for sign-in records and sessions, plus the 0056 low findings.

# Implementation 0063 — Retention for sign-in and session records

Sign-in records and browser sessions no longer pile up forever. They follow the
owner's retention decision of 2026-11-30:

- **Login transactions:** deleted 7 days after they expire.
- **Browser sessions:** deleted, with their audit, 30 days after they end
  (expired or revoked).
- **Workspace history:** kept while the workspace exists.

This increment also fixes the two low findings from
[0056](0056-bounded-sign-in-starts.md).

## Example

A friend signed in on 1 March, and their session expired that evening. On 31
March a later **Sign in** start deletes that session and its audit rows. A
sign-in attempt that expired on 25 March is still kept, because 7 days have not
passed.

## Request and data path

1. **The guard.** Migration `0016_auth_retention` replaces the immutability
   triggers on `login_transaction_audit` and `browser_session_audit` with
   `guard_auth_audit_delete`.
   - UPDATE and TRUNCATE are still always rejected.
   - DELETE succeeds only when the parent record is past retention.
   - The database checks retention itself, so even a buggy query cannot remove
     recent records.
2. **The purge.** `retention.purge_expired` selects a bounded batch of records
   past retention, deletes their audit rows, then deletes the records. An index
   on login `expires_at` bounds the login scan. Retention keeps the session table
   small, so its scan stays cheap.
3. **Automatic runs.** Every **Sign in** start runs a 25-row batch inside a
   savepoint, under the existing start lock. A purge failure never blocks
   signing in.
4. **Manual runs.** The operator command
   `python -m flowpilot_api.purge_expired` purges everything past retention in
   batches. It prints only counts.
5. **The 0056 fixes.**
   - The start lock wait has `lock_timeout = 5s`. A stuck holder now shows the
     "Sign-in unavailable" page (503) instead of hanging.
   - The busy page's `Retry-After` is now the number of seconds until the
     oldest counted start leaves the one-hour window, instead of a fixed 300.

## Why it is structured this way

- **The rule lives in the database.** Retention is enforced by the trigger,
  not only by the cleanup code, so the append-only promise still holds for
  every recent record.
- **Cleanup runs during sign-in starts.** There is no scheduler on the free
  Railway plan. Sign-in starts happen regularly, and batches keep each request
  fast. The operator command covers quiet periods.
- **No continuous-cleanup claim.** Nothing runs when nobody signs in, so the
  docs do not claim cleanup is continuous.

## Validation evidence

`tests/test_retention.py` checks the following.

- **What gets deleted:**
  - only records past retention, including sessions revoked long ago that had
    not yet expired;
  - recent records, recently revoked sessions, and active sessions stay;
  - audit rows are removed with their parents.
- **Batching:** the batch size bounds each purge.
- **Guard:** recent audit cannot be deleted, and UPDATE and TRUNCATE are always
  rejected.
- **Sign-in:** a sign-in start purges a batch, and still succeeds when the
  purge fails.
- **Retry-After:** it matches when the window reopens.
- **Lock timeout:** a held start lock times out as unavailable after about
  5 seconds.
- **Command:** the operator command prints only counts.
- **Migration:** the migration round-trips.

The existing busy-page HTTP and Chromium tests now check the computed
`Retry-After` instead of 300.

## Limitations

- **Cleanup needs activity.** Cleanup only happens when someone starts a
  sign-in or the operator runs the command.
- **Backups.** Backups may keep deleted records until they expire.
- **The guard trusts parent timestamps.** Code that can update a login's
  `expires_at` or a session's `revoked_at` could backdate it and then delete its
  audit. The app never does this. Like the other guards, this one protects
  against mistakes, not against someone holding the database role.
- **Sign-out race.** A sign-out that races a purge rolls that batch back. Sign-in
  ignores it, and the operator command retries once.

## Next increment

Railway operations checks (FP-043, FP-044), then the launch checklist.

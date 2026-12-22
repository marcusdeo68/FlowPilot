# 0130 - Deleting a person's Gmail data deletes their unused emails

## What changed

`python -m flowpilot_api.delete_gmail_data --subject <id>` now also deletes the person's
imported emails that no task uses. It prints a second line, for example
`Deleted 2 imported email(s) that no task uses and kept 1.`

Before, it deleted the import records but kept the emails. The 90-day cleanup finds an
email through its import record, so those emails were never cleaned up, although the Gmail
notice promises it (FP-089). The owner chose this behaviour on 2026-12-21.

## Data path

1. One transaction deletes the connection, pending starts and events. No import can add
   an email after that.
2. The 90-day cleanup's own code runs for this person with an age of zero days. It deletes
   one email at a time, under the same checks and locks as **Delete permanently**.
3. One transaction deletes the import records whose email is gone, and counts the rest.
4. Google is asked to revoke the access, also when step 2 or 3 failed.

## Why it is built this way

- **An email that stays keeps its record.** It stays when a task uses it, when its reply
  may already be in Gmail (FP-084), or when the person is no longer an active owner or
  member of the workspace. Once that changes, the normal cleanup removes it.
- **The cleanup is reused**, so there is one rule for what counts as unused.
- **It can be run again.** If the database fails halfway, a second run finishes the work.

## Example

Three emails were imported and one became a task. The command deletes two emails and
their two records, and keeps the third email with its record. If that task's link to the email
is later deleted, the cleanup removes the email once it is 90 days old.

## Validation

`tests/test_gmail_import.py`: unused emails and records go and another person's record
stays; a kept email is cleaned up later; a person who may not write keeps theirs until
they may; a second run is harmless; the access is still revoked if the cleanup fails.

## Limitations

- An email in a workspace the person has left stays until the workspace is deleted.
- Emails kept by the command before this change have no record. Gmail import has never
  been switched on in the pilot, so there are none there.

## Next

The [live-test runbook](../LIVE_TEST_RUNBOOK.md) uses this command to clean up.

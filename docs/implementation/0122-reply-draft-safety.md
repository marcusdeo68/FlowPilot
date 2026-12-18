# Implementation 0122 — Two reply-draft safety fixes (FP-083, FP-084)

Two cases where [0121a](0121a-gmail-reply-drafts.md) could lose track of a draft that
might already be in Gmail, found by the #131 audit. Reply drafts are still off.

## What changed

- **FP-083. Check Gmail looks beyond the email's thread.** It used to check only
  drafts in the email's thread, so a draft Gmail filed in another thread was reported
  absent, and saving again made a second draft. Now every listed draft can be checked,
  those in the thread first. The search is still bounded: 5 pages of 100 drafts and 30
  checks. Only a search that checked every draft may report it absent; otherwise the
  reply stays uncertain and the person is asked to look in Gmail.
- **FP-084. The 90-day cleanup keeps an email while its reply is unresolved.** The
  cleanup deleted old imported emails, and the reply went with them, even while it
  was saving or uncertain. Now it skips those emails until the reply is saved, failed
  or deleted.

## Request path of the cleanup

```
purge_imported_sources
  1. list old sources with no task and no saving/uncertain reply
  2. per source, one transaction: membership FOR SHARE, source FOR UPDATE,
     re-check the reply, then delete
```

## Why it is structured this way

A save locks the membership, then the source (`FOR KEY SHARE`), then the reply. The
cleanup takes the source with `FOR UPDATE` before reading the reply's state, in the
same order. A save that has not started yet waits for the cleanup and then finds the
email gone. A save that has started is already `saving`, so the cleanup skips the email.

**Example.** Sam's reply to an email imported 89 days ago lost its answer from Gmail.
Two days later the weekly cleanup runs. The email is past 90 days but its reply is
uncertain, so it stays. Sam chooses Check Gmail, the draft is found, and the next
cleanup deletes the email and its reply as usual.

## Validation

`tests/test_gmail_drafts.py`: a draft in another thread is found; a partial search
still never reports absent; the cleanup keeps an email with an uncertain or saving
reply and deletes it once resolved. `tests/test_gmail_import.py`,
`tests/test_retention.py` and `tests/test_slack_import.py` still pass.

## Limitations

- A person with more than 30 drafts, or more than 500, may have to check Gmail
  themselves after a lost answer.
- An email whose reply stays uncertain is kept past 90 days until the person checks
  Gmail or deletes the reply.

## Next increment

0121b: the AI proposes the reply's text.

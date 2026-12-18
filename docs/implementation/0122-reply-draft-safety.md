# Implementation 0122 — Two reply-draft safety fixes (FP-083, FP-084)

Two cases where [0121a](0121a-gmail-reply-drafts.md) could lose track of a draft that
might already be in Gmail, found by the #131 audit. Reply drafts are still off.

## What changed

- **FP-083. Check Gmail looks beyond the email's thread.** It used to check only
  drafts in the email's thread, so a draft Gmail filed in another thread was reported
  absent, and saving again made a second draft. Now every listed draft can be checked,
  those in the thread first. The search is still bounded: 5 pages of 100 drafts and 30
  checks. Only a search that checked every draft, from a single page of Gmail's list,
  may report it absent; otherwise the reply stays uncertain and the person is asked to
  look in Gmail. A list over several pages is never treated as complete, because a
  draft added or deleted between pages can shift a page boundary and hide another.
- **FP-084. The 90-day cleanup keeps an email while its reply is unresolved.** The
  cleanup deleted old imported emails, and the reply went with them, even while it
  was saving or uncertain. Now it skips those emails until the reply is saved, failed
  or deleted.

- **A save searches Gmail first only when it could matter.** Every attempt that might
  have created a draft ends "uncertain", and an uncertain reply cannot be saved again
  until Check Gmail resolves it. So only a reply that Check Gmail once found absent
  can have a draft in Gmail that FlowPilot does not know about. A save searches first
  only then. Before, any retry searched, so in a mailbox with more than 30 drafts a
  reply whose earlier save never reached Gmail (a token outage, say) could never be
  saved again. That a check found nothing is kept on the reply
  (`reply_drafts.checked_absent`, migration 0033), because the yearly cleanup deletes
  events.
- **Trash counts.** The search asks Gmail for drafts in Trash and Spam too
  (`includeSpamTrash`): a draft the person trashed still exists. A listed draft that cannot be read
  (it answers 404) counts as not checked, so the search is then incomplete.

## Request path of the cleanup

```
purge_imported_sources
  1. list old sources with no task and no saving/uncertain reply
  2. per source, one transaction: membership FOR SHARE, then delete_source_rows with
     keep_unresolved_reply: its suggestions FOR UPDATE, the source FOR UPDATE, then
     the in-use check, which now includes a saving or uncertain reply
```

## Why it is structured this way

The reply check sits inside `delete_source_rows`, after its existing locks, so the
cleanup keeps the lock order every source deletion already uses (suggestions, then
the source) and cannot deadlock with accepting a suggestion. A save locks the
membership, then the source (`FOR KEY SHARE`), then the reply. A save that has not
started yet waits for the cleanup and then finds the email gone. A save that has
started is already `saving`, so the cleanup skips the email. A person deleting their
own email is not changed by this.

**Example.** Sam's reply to an email imported 89 days ago lost its answer from Gmail.
Two days later the weekly cleanup runs. The email is past 90 days but its reply is
uncertain, so it stays. Sam chooses Check Gmail, the draft is found, and the next
cleanup deletes the email and its reply as usual.

## Validation

`tests/test_gmail_drafts.py`: a draft in another thread is found; a partial search
still never reports absent, nor does a list over several pages; exactly 30 drafts are
checked fully, and absence is then reported; the cleanup keeps an email with an uncertain or saving reply, including a
save starting on another connection at the same moment, and deletes it once resolved. `tests/test_gmail_import.py`,
`tests/test_retention.py` and `tests/test_slack_import.py` still pass.

## Limitations

- A save that Gmail refused (any 4xx) does not search before the next save. This
  assumes Gmail creates nothing when it answers 4xx, which the live check must
  confirm along with the Message-ID marker.
- If a search before saving finds a draft from an earlier attempt, the reply is
  recorded as saved even though that draft holds the text approved then, which may
  differ from the latest. This needs Check Gmail to have wrongly reported it absent
  first.
- A reply that Check Gmail once found absent searches before every later save. If the
  mailbox then holds more than 30 drafts, that search cannot finish and the save is
  refused; the person checks Gmail, then deletes the reply and writes it again.
- FP-083 is fixed only for mailboxes with at most 30 drafts. With more, a draft Gmail
  filed in another thread may not be among those checked: the reply then stays
  uncertain and the person checks Gmail themselves. A Gmail search for the marker
  could remove this limit, but it has not been tried against real Gmail.
- A save whose process crashed stays "saving" until the reply is next opened, when it
  becomes uncertain. Until then the cleanup keeps its email, past 90 days if need be.
- A person deleting the email itself, or leaving the workspace, still deletes a reply
  that is saving or uncertain ([0121a](0121a-gmail-reply-drafts.md) limitations).
- An email whose reply stays uncertain is kept past 90 days until the person checks
  Gmail or deletes the reply.

## Next increment

0121b: the AI proposes the reply's text.

# Implementation 0113 — Import labelled Gmail messages

A person who connected Gmail ([0111](0111-gmail-connect.md)) can now choose
**Import labelled emails** in **Private inbox**. FlowPilot copies up to 20 new
emails carrying the Gmail label **FlowPilot** into their private sources, as
short plain text. It runs only on that click: there is no background sync,
webhook or schedule. Nothing in Gmail changes, and nothing is sent to an AI
model. The feature stays off unless `FLOWPILOT_GMAIL=1`.

## Example

Alex labels two emails **FlowPilot** in Gmail, opens **Private inbox** and
chooses **Import labelled emails**. The panel says **Imported 2 emails into your
Private inbox.** and the newest email is at the top of the list. Opening it shows:

```
From: Sam <sam@example.com>
Date: 2026-12-14 08:13 UTC
Subject: Budget review

Please send the budget by Friday.
```

Alex chooses **Suggest task**, and the subject becomes the suggested title. Alex
deletes the other source. The confirmation says the email stays in Gmail and
won't be imported again, and the next import says **No new emails labelled
FlowPilot.**

## Request and data path

`POST /api/v2/connections/gmail/import` with `{"workspace_id": "…"}` needs a
browser session with write scope, the CSRF token, and an owner or member role in
that workspace. It counts once against the write limit.

1. **Claim** (one short transaction). Check the role, then set `last_import_at`
   on the active connection only if it is empty or more than 60 seconds old. That
   conditional update is both the cooldown and the guard against two clicks
   running together. `last_import_at` is therefore the last *attempt*.
2. **Read Gmail** (no transaction open). Unseal the refresh token and exchange it
   for an access token, which is never stored. Find the user label named exactly
   `FlowPilot`. List its message IDs, newest first and without Spam or Trash, in
   up to five pages of 500, and drop those already in the ledger. Fetch at most
   20, starting no new fetch after 20 seconds.
3. **Reduce** (`gmail_text.py`, pure functions). Use the first readable
   `text/plain` part, or convert the first `text/html` part to text. Skip
   attachments. Keep the subject, sender, date and body, up to 2,000 characters
   in all. An email over 2 MiB keeps its headers and says its text was too large.
4. **Store** (one transaction). Lock the connection row against a disconnect and
   check that it is still active for the same address, then check the role again.
   Each email gets a ledger row, a private source with reference `gmail:<id>`,
   and a `source_created` audit event, each in its own savepoint.
5. **Clean up.** Delete up to ten of the person's own expired imports (see
   Retention).

The response has `imported`, `skipped`, `more`, `label_found` and `stopped`
(`busy`, `unavailable`, `deadline` or null).

### What each failure does

| What happened | Result |
| --- | --- |
| Google answers `invalid_grant` to the refresh | The connection becomes **expired**, its token is deleted, an `expired` event is recorded, 409 |
| Any other refresh, label or list failure | 503; the connection is unchanged |
| One message is over 2 MiB | Imported with its headers; if those are huge too, as a placeholder. Either way it never blocks the emails behind it |
| One message is gone or malformed | Skipped and counted; tried again next time |
| 401, 403, 429, 5xx or a timeout during the fetches | Stops, keeps what it has read, and says so |
| Disconnected, or reconnected to another account, meanwhile | Nothing is stored, 409 |
| Google refuses the old token after the person reconnected | The new connection stays active, 409 |
| Write access lost meanwhile | Nothing is stored, 403 |
| A hand-made source already uses `gmail:<id>` | That email is skipped; the source is untouched |

## Storage, deletion and retention

Migration `0027_gmail_imports` adds one table, `gmail_imported_messages`: the
account, the Gmail message ID, the source made from it, and when. It holds no
subject, address or text. Deleting a source by any route sets `source_id` to
NULL and leaves the row as a **tombstone**, so the email is not imported again
(decision 0055). The ledger belongs to the account, so the same email is not
imported into a second workspace either.

Retention (decision 0056) deletes imported sources 90 days after import unless a
task uses them as evidence, and tombstones after 365 days. It has no schedule: it
runs when the person next imports and when the operator runs `purge_expired`.

Disconnecting keeps imported sources and the ledger. The workspace export lists
the sources and, under `gmail.imported_messages`, the ledger rows.
`delete_gmail_data` deletes the imported emails that no task uses, and their ledger
rows. An email that has to stay keeps its row, so the 90-day cleanup can still find it
([0130](0130-gmail-deletion.md)).

## Why it is structured this way

- **Text, not sanitized HTML.** A sanitizer must be right about every tag. A
  converter that keeps only visible text has nothing left to render, and the
  page still shows it with `textContent`.
- **A small scanner, not Python's `HTMLParser`.** In many Python patch releases that
  parser takes time that grows with the square of some hostile inputs: 40,000
  characters of unfinished tags took over a minute on 3.13.1. Windows CI runs such
  a release and found it. `html_to_text` scans once: every search moves forward or
  ends the scan, so the cost does not depend on the Python version.
- **No transaction while waiting for Google.** A slow mailbox must not hold locks
  or a database connection. The price is that the world can change meanwhile, so
  the store step re-checks the connection and the role.
- **A ledger, not a unique source.** `source_items` can only prevent duplicates
  that still exist. The ledger also remembers deletions.
- **Only `invalid_grant` expires a connection.** An outage or a wrong client
  secret is the operator's problem and must not make people reconnect.
- **Stop instead of retry.** When Gmail asks for a pause, the request ends with
  what it has. The person chooses when to try again.
- **`delete_source_rows`** was extracted from `delete_source` without changing
  it, so retention uses the same locks and database-checked erasure grant.

The disclosure is now version 2: it says emails are copied, shortened, and
removed after 90 days if unused. The unstyled panel gains one button and one
status line; styling belongs to the UI work.

## Validation evidence

- `tests/test_gmail_text.py`: part selection, HTML reduction, attachments,
  charsets, malformed structures, depth and part limits, hostile inputs and codecs
  within a time limit, control and direction characters, headers and size limits.
- `tests/test_google_client.py`: exact refresh, label, list and get requests;
  failures classified by status; malformed, oversized and slow answers.
- `tests/test_gmail_import.py` on PostgreSQL: the happy path and its privacy,
  one import per email across deletion, disconnect and workspaces, batches and
  paging, label matching, expiry and its race with a reconnect, every row of the
  failure table, the cooldown with parallel clicks, access rules, export,
  retention, operator deletion and the refused downgrade.
- `tests/test_gmail_browser.py` in Chromium: import with a hostile subject and
  body shown as text, deletion, a missing label, an expired connection, an
  unsaved suggestion that an import must not discard, and axe, overflow and
  tap-target checks at 360 px in light and dark.

## Limitations

- **Not yet tried against real Gmail.** These come from Google's documentation or
  common behaviour, and need one check with a test account before the feature is
  offered: the message ID format, newest-first listing, how body text and headers
  arrive encoded, and the scope in the refresh response.
- Retention needs the person to be an active owner or member of the workspace, because
  the cleanup erases a source in its owner's name. Unused imports of someone who was
  removed or became an observer stay until they regain access or the workspace is
  deleted.
- Text hidden with CSS is imported as if it were visible. The person reads it as plain
  text, but it matters once an email is sent to a model (0114).
- Disconnecting and connecting again resets the one-minute wait.
- A click looks at the newest 2,500 labelled emails. An older one that was never
  imported is not found.
- Malformed emails are retried each time and use up places in the batch of 20.
- Every labelled message of a thread is imported separately; attachments never are.
- An email over 2,000 characters loses its end.
- Retention depends on a click or the operator's command. An inactive person's
  imports stay until then.
- Importing again requires a one-minute wait, even after a failed attempt.

## Next increment

0114 lets a person ask for AI task suggestions from an imported email, with its
own consent wording because the text was written by someone else. 0115 adds key
rotation. The connection code is then shared with Google Calendar and Slack.

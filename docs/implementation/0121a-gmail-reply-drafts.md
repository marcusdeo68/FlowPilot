# Implementation 0121a — Save an approved reply as a Gmail draft

The first action FlowPilot takes outside itself. A person writes a reply to an email
they imported, approves its exact content, and FlowPilot saves it as a **draft** in their
Gmail. FlowPilot never sends, changes or deletes email; the person sends the draft from
Gmail.

It is off unless both `FLOWPILOT_GMAIL=1` and `FLOWPILOT_GMAIL_DRAFTS=1`, and needs a
second Google connection, **Gmail drafts**, from its own Google Cloud project (decision
0064, migration 0032). This increment is the server and its API; the page is [0127](0127-reply-page.md).
Part 0121b will let the AI propose the reply's text.

## What the person does

| Step | Route | What happens |
| --- | --- | --- |
| Prepare | `POST …/sources/{id}/reply` | FlowPilot reads the email's headers from Gmail again and fills in who the reply goes to and its subject |
| Write | `PUT …/reply` | Each change makes a new version |
| Approve | `POST …/reply/approve` | Binds this version and a hash of everything Gmail would receive, for 15 minutes |
| Save | `POST …/reply/save` | Creates the draft, once |
| Check | `POST …/reply/verify` | After a lost answer, looks for the draft in Gmail |
| Delete | `DELETE …/reply` | Forgets FlowPilot's copy; a saved draft stays in Gmail. Allowed for an uncertain reply only after the two-minute wait |

## Request path of a save

```
POST …/reply/save {version, payload_sha256, request_id}
  1. transaction: write access; the email is this person's import; lock the reply;
     the approval matches the version and hash and has not expired; the drafts
     connection is still the same account; state → saving
  2. no transaction: refresh the token; after an earlier attempt, look for the
     draft first; otherwise users.drafts.create
     (a create never starts more than 30 seconds into the attempt; its request is
     bounded by the HTTP client's timeouts, so it ends well inside the two minutes
     before anyone may check Gmail, though it can outlast the 60-second lease)
  3. transaction: record saved, failed or uncertain, only if this request still owns it
```

## Why it is structured this way

- **The recipient comes from Gmail, never from text.** Reply-To, otherwise From, read
  from Gmail at the moment of preparing. Exactly one plain address; anything else is
  refused. The person can only change the body, and Gmail shows everything again before
  sending.
- **A separate Google project and grant.** Google revokes per project. Sharing one with
  reading would mean removing either removes both (decision 0057). Startup refuses a
  shared project since [0129](0129-drafts-startup-guards.md).
- **`gmail.compose` is the narrowest scope that can make a draft.** Google calls it
  restricted, and it would also allow sending. FlowPilot's code has no call that sends,
  and the client tests check every request it makes.
- **An approval is a row, not a flag.** It records who approved which version and hash,
  and when it expires. Editing makes a new version, so the old approval matches nothing.
- **Gmail has no idempotency key for drafts.** Three things stand in for one:
  - the browser's `request_id`: the same request again returns the recorded outcome;
  - the reply row's lock: a second save while one runs gets 409;
  - a fixed `Message-ID` marker in each draft: after a lost answer the reply is
    `uncertain`, and **Check Gmail** looks for the marker after two minutes. A later
    attempt also looks first.

| What happened | State |
| --- | --- |
| 2xx with a draft ID | saved |
| Any 4xx, even one too large to read | failed, approve again to retry |
| Refreshing the access token failed, or access ended, before any create | failed |
| The earlier-draft search could not finish, or the attempt was too slow to start a create | failed, nothing created |
| 5xx, a timeout, an unreadable 2xx, or an unexpected error | uncertain |
| Still "saving" after 60 seconds | uncertain |

The search for a marker is bounded (5 pages of 100 drafts, and 30 checks since
[0122](0122-reply-draft-safety.md)).
When it stops early without a match, FlowPilot never reports "absent": Check Gmail
answers 409 and asks the person to look in Gmail, and a new save refuses to create.

**Example.** Ana's email asks for a plan. Sam prepares a reply, writes "Here is the plan",
and approves it. Saving times out. The reply shows "uncertain". Two minutes later Sam
chooses Check Gmail; FlowPilot finds a draft carrying this reply's marker and records it
as saved. Nothing was created twice.

## Data

- `reply_drafts`: the recipient, subject, body and state, deleted with the email's
  source.
- `reply_draft_approvals`: who approved which version and hash. Rows cannot be
  changed; they are deleted with their reply.
- `reply_draft_events`: what happened in which workspace, without content. Rows cannot
  be changed; they are deleted after 365 days, when the person leaves the workspace,
  when the workspace is deleted, or by `delete_gmail_draft_data`.
- Leaving a workspace deletes the person's replies there, even when the email's source
  stays because a shared task uses it.
- The download has a `gmail_drafts` object: the connection and its `events`, and the
  `replies`, `approvals` and `reply_events`. `delete_gmail_draft_data` removes all of
  it for one person.

## Validation

`tests/test_reply_mime.py` (recipients, hostile headers, the hash),
`tests/test_gmail_draft_client.py` (every request and how each answer is classified) and
`tests/test_gmail_drafts.py` (PostgreSQL: the whole flow, edits after approval, expiry,
replays, two saves at once, lost answers, crash recovery, permissions, export and
deletion).

## Limitations

- It has never run against real Gmail. The live check must confirm that Gmail keeps
  the draft's `Message-ID`, which the check for lost answers relies on.
- A lost request that Google finishes more than two minutes later could still make a
  second draft. The person would see both in Gmail.
- Deleting an uncertain reply without Check Gmail, then writing it again, can leave two
  drafts in Gmail if the first one was saved. The page must offer Check Gmail first.
- The search looked only at drafts in the email's thread (FP-083, fixed in
  [0122](0122-reply-draft-safety.md)).
- If the email is deleted, by the person or by the 90-day cleanup, while its reply is
  saving, the draft may still be created in Gmail but nothing is recorded, and the
  request answers 404. The 90-day cleanup used to delete a reply that was uncertain
  (FP-084, fixed in [0122](0122-reply-draft-safety.md)).
- With more drafts than the search covers, a lost answer cannot be resolved in
  FlowPilot; the person checks Gmail and deletes the reply here.
- `FLOWPILOT_GMAIL_DRAFTS=1` without `FLOWPILOT_GMAIL=1` stops start-up with an error
  rather than staying off, so a half configuration is noticed.
- The owner has not approved the connection notice. Hosted mode refuses to start with the
  feature on until they do ([0129](0129-drafts-startup-guards.md)).
- The reply body is limited to 5,000 characters so the request fits the 64 KB cap
  (0069).
- In Google's testing mode, both Gmail connections expire after 7 days.
- The page came later, in [0127](0127-reply-page.md).

## Next increment

[0121b](0121b-ai-reply-drafts.md): the AI proposes the reply's text, which still needs the same approval.

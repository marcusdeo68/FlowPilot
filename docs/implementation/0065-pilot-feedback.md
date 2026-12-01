# Implementation 0065 — In-app pilot feedback

Pilot friends can now tell the owner what broke or what they want from inside
the app. A **Feedback** button in the header, shown whenever someone is signed
in (also on first run, before any workspace exists), opens a panel with:

- a **Feedback type** selector (Something is broken, Idea or request, Other);
- a **Feedback message** box (up to 2,000 characters, with a live count);
- an unchecked box, **Include the screen I'm on: Notes** (or Start, Today, Work
  items, Private inbox, Workspace access, Your data);
- the hint "Only the pilot operator reads this. Workspace members never see
  it. Don't include anything sensitive.";
- **Your feedback**: the person's own messages, newest first, each with
  **Delete feedback**.

The owner reads every message with a command inside the container. Nothing
sends email or alerts.

## Example

Alex opens **Notes**, chooses **Feedback**, picks **Something is broken**,
ticks the screen box, and writes "The archive button did nothing". **Send
feedback** returns 201, the panel shows "Thanks — your feedback was sent.", the
draft clears, and the message appears first under **Your feedback** as
"Something is broken · 12/1/2026, 9:14:03 AM · Screen: Notes".

The owner runs, in `railway ssh`:

```
python -m flowpilot_api.list_feedback --since 2026-12-01
```

and sees one line:

```
{"created_at": "2026-12-01T17:14:03.120000+00:00", "id": "…", "user_id": "…", "subject": "auth0|…", "category": "bug", "screen": "notes", "message": "The archive button did nothing"}
```

## Request and data path

1. **Storage.** Migration `0019_pilot_feedback` adds `pilot_feedback`
   (`id`, `user_id` → `users`, `category`, `screen`, `message`, `created_at`)
   with CHECKs that mirror the API rules and two indexes, one per person and
   one for the operator's newest-first read. There is no workspace column.
   The downgrade locks the table and is refused (SQLSTATE 23514) while any
   row exists. The column is `screen` because `view` is a SQL keyword.
2. **Validation** (`FeedbackCreate`). Unknown fields are refused. `category` is
   `bug`, `idea`, or `other` (default). `message` is 1–2,000 code points, must
   have text after trimming, and may contain tab, line feed, and carriage
   return but no other C0 control, DEL, C1 control (U+0080–U+009F), or lone
   surrogate. `screen` is one of the seven names or absent. The route class
   turns every validation error, including malformed JSON and a bad path ID,
   into 422 `Invalid feedback request`, so the response never echoes text.
3. **Send** (`FeedbackService.create`), in one transaction:
   1. `SET LOCAL lock_timeout = '5s'`.
   2. Create the `users` row if needed (`INSERT … ON CONFLICT DO NOTHING`, as
      onboarding does), so someone with no workspace can still send.
   3. Lock that row with `FOR NO KEY UPDATE`.
   4. Count the person's sends in the last 24 hours. At 10, return 429 with
      `Retry-After`: the seconds until the oldest counted send leaves the
      window, computed as the sign-in start cap does.
   5. Count everything they have stored. At 50, return 409.
   6. Insert and return the row.
   A lock wait over 5 seconds (SQLSTATE 55P03) becomes 503.
4. **List and delete.** `GET /api/v2/feedback` joins `users` on the verified
   issuer and subject, so it returns only the caller's rows (at most 50) and
   `[]` before any profile exists, without creating one. A cookie read must
   send the tab's `X-CSRF-Token` (401 otherwise), like the export.
   `POST /api/v2/feedback/{id}/delete` deletes only a row owned by the caller;
   any other ID is 404. Cookie writes need Origin and CSRF through the
   existing `BrowserAuth`.
5. **Your data.** Each workspace export has `feedback`: the caller's own rows,
   oldest first. Leaving or deleting a workspace does not touch feedback.
6. **Operator commands.** `list_feedback [--limit 1–500] [--since YYYY-MM-DD]`
   reads in a `READ ONLY` transaction and prints one `ensure_ascii` JSON
   object per line, or `No feedback.`. `delete_feedback --subject …` deletes
   every message for the configured issuer and that subject and prints only
   `Deleted N feedback message(s).`. Both exit 2 for a bad argument or missing
   settings and 1 when the database is unavailable, and never print the
   database settings. `delete_feedback` reuses `revoke_sessions.valid_subject`.
7. **Browser.** `workspace-feedback.js` owns the panel. Opening it loads the
   list and focuses the heading; **Close feedback** returns focus to the
   button. **Send feedback** is disabled while a send is pending and for a
   read-only session, which sees an explanation and no delete buttons. Each
   error keeps the draft and shows its own message; a lost response shows
   "Could not confirm sending. Check Your feedback before resending." and
   reloads the list. Delete asks `window.confirm` first, and a 404 (already
   deleted in another tab) removes the row quietly. Messages render with
   `textContent` in `<p dir="auto">`. Switching workspace or view keeps the
   draft; signing out or an expired session clears it.

## Why it is structured this way

- **Account-owned, not workspace-owned.** Feedback is about the app, not a
  workspace. Tying it to a workspace would let co-members see it, delete it
  when someone leaves, and block people with no workspace.
- **Command line only for the operator.** One operator does not justify an
  operator role, a privileged route, and its authorization tests. `railway
  ssh` already gates the other operator commands.
- **No audit.** The audit rule protects shared workspace state. A deletion
  audit would keep metadata about a message the person chose to delete
  (decision 0031).
- **A row lock for the limits.** Counting and inserting without a lock lets
  two concurrent sends both see 9 and both insert. Locking the person's
  `users` row serializes only that person's sends; `NO KEY UPDATE` does not
  block foreign-key checks from their other writes.
- **Escaping at the output.** Bidirectional marks are legitimate text in some
  languages, so the API keeps them, and the command escapes everything
  non-ASCII instead.

## Validation evidence

- `tests/test_feedback.py` (PostgreSQL): send, list (own only, newest first),
  delete, another person's ID (404, row kept), a repeated delete; 16 invalid
  bodies plus lone surrogates, malformed JSON, and a bad ID, all 422 without
  the input; code-point length (2,000 emoji accepted, 2,001 refused); read
  scope (403 to send or delete, 200 to list); profile creation on send but not
  on read; the daily limit with `Retry-After`, old sends not counting, the
  stored limit, four concurrent sends at 9 of 10 (exactly one succeeds), and a
  held lock (503); cookie Origin and CSRF; the export (own feedback only);
  leave and workspace delete keeping feedback; the database CHECKs; the
  migration round trip and refused downgrade; both commands' output, scoping,
  argument checks, and error handling.
- `tests/test_my_data.py`: the export has `feedback` with only the caller's
  messages.
- `tests/test_feedback_browser.py` (Chromium): keyboard focus on open and
  close; first run with no workspace; an HTML and U+202E message rendered as
  literal text with no image element; the stored `screen` and the table's
  columns; delete through the confirm dialog (dismiss keeps it); a lost
  response and a 429 both keeping the draft; the draft surviving workspace and
  view changes and clearing on sign-out; a read-only session; no CSP errors;
  layout, tap-target, and axe checks at 360 and 414 px.

## Limitations

- **Churn.** Deleting and resending gets around the daily limit. Storage
  stays capped at 50 per person, so this only adds churn.
- **No alerting.** The owner must run `list_feedback` to see new messages.
- **Drafts.** A draft is lost when the session ends or the person signs out,
  by design for shared computers.
- **Duplicates.** There is no idempotency key, so a resend after a lost
  response can duplicate a message; the person can delete it.
- **Request size.** Feedback bodies are limited to 32 KiB since
  [0069](0069-request-body-limits.md).
- **Length counting.** The browser's `maxlength` counts UTF-16 units and the
  server counts code points, so the browser is the stricter of the two.

## Next increment

Continue the pilot roadmap in [STATUS](../STATUS.md).

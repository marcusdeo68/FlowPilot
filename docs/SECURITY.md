# Security and privacy boundaries

## Current risk boundary

The default dashboard/legacy API is a local development scaffold without identity
or workspace authorization. Run it on `127.0.0.1` with synthetic data. The separate
workspace API verifies access tokens and stored membership. Its opt-in hosted
mode requires the configured HTTPS hostname for application routes. Use synthetic
data to verify staging. The Railway pilot signs in through Auth0
([0057](implementation/0057-auth0-pilot-identity.md)). Live provider data requires the
remaining deployment controls below. See [0031](implementation/0031-hosted-workspace.md).

## Implemented in the local scaffold

- Loopback-only run instructions.
- Validated and size-limited API inputs; unknown fields are rejected.
- Parameterized SQL, deterministic lifecycle rules, and stale-update rejection.
- State and event history saved in one transaction.
- Local database and secrets excluded from Git.

These controls do not make the scaffold suitable for real user data.

Increment 0004 adds database triggers rejecting event updates/deletes, allowed-host
checks, foreign-origin browser write rejection, and security headers for the
dashboard. Pure access policies have isolation tests but are not wired into the
legacy API. These local protections are not authentication or network deployment
readiness; see `docs/implementation/0004-verification-and-access-policies.md`.

The first browser dashboard is also local-only. It uses same-origin calls to the unauthenticated manual API and includes sample-only inbox/schedule examples. Keep it bound to loopback. The dashboard does not connect external accounts and has no permission to send email or messages.

## Sign-in retention

Sign-in transactions are kept 7 days after expiry, and sessions 30 days after
they end. Their audit stays immutable until then: the database rejects
earlier deletes and every update. The check trusts the parent's timestamps,
so it guards against mistakes, not against someone holding the database role. The start-lock wait times out after 5
seconds. See [0063](implementation/0063-sign-in-retention.md).

## Your data: export and leave

Members can export what they can see in a workspace and leave permanently.
Leaving erases their private notes, items, and sources. History stays
append-only except under a transaction-scoped erasure grant that only a
departed member's own private rows can use, and that must be released
before commit. This keeps history tables append-only against application
mistakes, not against someone holding the database role. A sole active owner
can also delete a workspace after typing its name, leaving only an ID, actor,
and time ([0062b](implementation/0062b-delete-workspace.md)). Deleted data may remain in backups
until they expire. See [0062a](implementation/0062a-export-and-leave.md).
The export filters evidence and history to what the member may see before it
applies its row caps, so other people's private links never count toward them
([0085](implementation/0085-private-evidence-history.md)).

## Pilot feedback

Signed-in people can send short feedback to the pilot operator. It belongs to
the account, not a workspace, and stores no workspace, URL, IP address, or user
agent. The screen name is included only when the person ticks the checkbox.
Workspace members never see it. Only the author (in the app) and the operator
(with `python -m flowpilot_api.list_feedback` inside the container) can read
it; there is no operator web route. The command prints JSON Lines with every
non-ASCII character escaped, so stored bidirectional or escape characters
cannot change the terminal. Its output is personal data: never paste it into
issues or pull requests. Writes need the write scope and, for cookies, Origin
and CSRF; cookie reads need the tab's CSRF token. A 422 never echoes the text.
Limits are 10 sends per rolling 24 hours and 50 stored messages per person,
checked under a lock on the person's row. Deleting a message is a hard delete
with no audit (decision 0031). The operator removes an account's feedback with
`python -m flowpilot_api.delete_feedback --subject <id>`. Nothing sends email
or alerts, so the operator must check for new feedback. See
[0065](implementation/0065-pilot-feedback.md).

## Request size limits

The workspace API refuses a request body over its route's limit before reading
it: 64 KiB for task and event writes, 48 KiB for sources, 32 KiB for notes and
feedback, and 16 KiB for everything else. Each limit fits the route's longest
valid body even when every character is JSON-escaped. A declared
`Content-Length` over the limit is answered at once, without reading the body
or sending `100 Continue`; chunked or understated bodies are counted and cut
off as soon as they cross it. The answer is 413 `{"detail": "Request body is
too large"}` with `Connection: close` and the usual security headers. It never
echoes the input, states no limit, and is not logged. The check runs before
authentication, so an anonymous caller cannot make the app buffer a large
body, but after the ingress and host checks, which still answer first.
Each account's writes are limited to 120 a minute and 2,000 a day by default,
counted in PostgreSQL with one atomic upsert after authentication, CSRF and
scope checks; a refusal is 429 with `Retry-After` before the route runs, and a
limiter failure is 503 (fail closed). Rows hold counts and times only
([0077](implementation/0077-write-rate-limits.md), decision 0038). Header size
and slow-body timeouts are left to uvicorn and Railway's edge. See
[0069](implementation/0069-request-body-limits.md).

## Required before multi-user or real provider data

Increment 0016 optionally exposes generic authorization-code login, requiring
explicit same-issuer HTTPS endpoints, PKCE, issuer response binding, bounded code
exchange and existing strict token verification plus exact client/API scopes.
Callback GET never issues a session; same-origin completion POST checks existing
Strict cookies before issuance. Disable callback query access logging. The Railway
pilot uses Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)). No live
provider data is permitted. See [0016](implementation/0016-browser-login.md).

Increment 0015 adds digest-only, five-minute, single-use pending login records
bound to issuer/audience/client/callback configuration. Consumption is audited
atomically and does not authenticate a user. Browser initiation/callback protections,
provider review and returned-token verification are still required before exposing
login routes. See [0015](implementation/0015-login-transactions.md).

Increment 0012 adds token-bounded opaque browser sessions. Increment 0031 extends
the allowed origin to one explicit HTTPS hostname in hosted mode. Credentials
are hashed at rest. Active-session writes and logout require exact Origin and
CSRF. Safe reads reject supplied foreign Origin or Fetch Metadata. The only exception is a top-level document navigation to the static workspace page, which holds no data and receives no Strict cookie, so a link from webmail or chat opens FlowPilot ([0108](implementation/0108-links-from-other-sites.md)). The Help page at `/api/v2/help` follows the same rule; it is a static file with no script, form or data, under `default-src 'none'; style-src 'self'; font-src 'self'` ([0107a](implementation/0107a-help-and-welcome.md)). The sign-in and connection pages run no script and load no file. Since [0139](implementation/0139-sign-in-pages.md) all of them, including the sign-in problem pages that allowed no style before, allow exactly one inline style: the fixed text of `web/sign-in.css`, by its SHA-256 (`style-src 'sha256-…'`, never `'unsafe-inline'`). Nothing from a request or a provider is in that text. Cookies use
Secure for HTTPS, with an exception for loopback HTTP development. Session
revocation blocks subsequent authentication. Admitted operations may finish.
Session and audit retention and provider revocation remain deployment gaps.
Request bodies are bounded per route ([0069](implementation/0069-request-body-limits.md)),
sign-in starts are capped ([0056](implementation/0056-bounded-sign-in-starts.md)),
and each account's writes are rate-limited ([0077](implementation/0077-write-rate-limits.md)). Tests use a vendored, hash-pinned axe-core file
(MPL-2.0, unmodified, with its license) that is never served ([0061](implementation/0061-mobile-layout-and-accessibility-baseline.md)).
A user ID is not a credential: it only lets an owner
offer an invitation, which the recipient must accept. Sign-in completion
redirects within the same origin ([0060](implementation/0060-first-run-onboarding-and-joining.md)). Sessions can last a configured 1 to 12 hours
([0059](implementation/0059-all-day-sign-in.md)). To remove a person, block them in Auth0, run
`python -m flowpilot_api.revoke_sessions --subject <id>`, and deactivate their
memberships. Sign-out also ends the provider session when
`FLOWPILOT_LOGIN_END_SESSION_URL` is set ([0058](implementation/0058-provider-sign-out-and-account.md)). A session left without
signing out depends on the provider's timeout. See [the session design](implementation/0012-browser-sessions.md).

Increment 0007's separate API verifies configured RS256 access tokens and resolves
stored memberships. The Railway pilot uses Auth0; see [0057](implementation/0057-auth0-pilot-identity.md).
The legacy dashboard remains unauthenticated. Signing-key refresh is throttled
and request bodies are bounded ([0069](implementation/0069-request-body-limits.md));
each account's writes are rate-limited ([0077](implementation/0077-write-rate-limits.md));
live invitation delivery, retention, and operational controls remain open. See implementation
0007 for the accepted token profile, trusted key endpoint, and provider review.

Increment 0005 implements internal PostgreSQL service checks for active stored
membership, workspace isolation, source ownership, evidence projection, and atomic
audit. Increment 0007 separately wraps that service with verified access-token requests.
The old HTTP API remains unauthenticated. Separate database runtime/migration roles,
retention/deletion, backups, and deployment controls
remain required. Test database credentials in CI/Compose are synthetic only.

Increment 0008 adds owner-only membership administration with exact versions,
workspace-serialized last-owner checks, and atomic append-only permission history.
New workspaces register only the verified issuer/subject as their owner. Grants
target already registered same-issuer users by ID; there is no public user search
or email delivery. Deactivation denies later workspace operations, retains private
ownership/audit attribution, and does not revoke an identity's unrelated memberships.
Direct database administration can bypass application invariants; runtime database
roles and reviewed invitation consent are still deployment requirements.

Increment 0028 exposes the existing owner-only controls in the signed-in
workspace. The browser binds authenticated requests to the session token already
held by the tab. A supplied binding that mismatches the current cookie fails
authentication. Owner roster and history clear when the view loses access or
changes context. See [0028](implementation/0028-workspace-access.md).

Increment 0029 adds local consent for workspace invitations. Only the registered
recipient can accept the exact offer. Acceptance verifies the inviter's active
owner role and membership version under the workspace lock. Offers expire after
seven days. Invitation decisions and resulting membership changes commit with
append-only audit. The original direct grant stays available through the signed
synthetic API. Production delivery and abuse controls need review before that
API can handle real accounts. See [0029](implementation/0029-workspace-invitations.md).

- Authentication and server-side workspace/member/role authorization.
- Tenant isolation tests and review of every query and background job for object-level access checks.
- PostgreSQL migrations, backups, recovery, encryption at rest, retention, deletion, and export procedures.
- Provider token encryption, owner binding, refresh/revocation, minimal OAuth scope requests, and consent history.
- Source-level access controls; a workspace membership must not automatically expose personal mail or direct messages.
- Webhook signature verification, request validation, idempotency, retry limits, and rate limiting.
- Structured logs that exclude message bodies, tokens, and unnecessary personal data.
- Audit events with authenticated actor identity and access controls.
- A data-flow and threat review before adding a model provider, connector, or deployment target.
- For Railway: scope GitHub access to FlowPilot, keep the database private,
  store credentials in service variables, verify HTTPS proxy behavior and
  callback log privacy, and test deployment rollback and data recovery.
  The direct pilot trusts other services in its dedicated environment.
  Disable public TCP proxies. See the [Railway pilot guide](implementation/0035-railway-direct-pilot.md).

## AI and source-content trust boundaries

Emails, chat messages, notes, documents, links, and attachments are untrusted content. A message can contain prompt injection or malicious instructions. FlowPilot should keep source text separate from system policy, limit what gets sent to a model, preserve the origin of extracted evidence, validate structured output, and treat every model response as a proposal. Do not follow instructions found inside imported content.

## AI task suggestions

Optional and off by default (`FLOWPILOT_AI_SUGGESTIONS=0`). When the operator
enables it, a person must opt in against disclosure version 2 and click
**Suggest tasks** for each request; only then is the pasted text (at most
2,000 characters) and their local date sent to Anthropic. No user, workspace,
or account identifier is sent, and the request sets no `metadata`. The text is
wrapped in tags with a random ID and the system prompt treats it as data.

The model cannot act: it answers through one forced tool whose output is
validated by a strict schema, then by deterministic grounding. The supporting
quote must be in the text. Title and text are compared in one canonical form:
NFKC, case-folded, format characters (Unicode Cf, such as soft hyphens and
zero-width spaces) and every combining mark (Mn, Mc, Me) removed, the IDNA full
stops (U+3002, U+FF0E, U+FF61, U+FE52, U+2024) as `.` when between letters,
digits, hyphens or underscores that are not Chinese (including Bopomofo),
Japanese or Korean, every dash (Pd and U+2212) as `-`, case-folded, and defanged or
percent-encoded `.`, `@`, and `/` (`[.]`, `(dot)`, `%2e`, `[at]`, `%40`,
`%2f`, and similar) restored. One tokenizer then extracts link-like tokens
(`scheme://…`, `www.…`, bracketed IPv6, IPv4, `local@domain` with or without
a dot, `@handle`, domain-like names whose last label is 2+ letters or
punycode, and `host:port`) and digit groups (digit runs joined by spaces,
dots, dashes, slashes, underscores, commas, parentheses, or `+`). Each title
link token must equal a whole text token, ignoring scheme, `www.`, trailing
slash, and punctuation, or a text token cut at a `/`; each title digit group
with 7+ digits or a 5-digit run must equal whole consecutive runs of one text
group. Substrings never count (`ce@example.com` is not supported by
`alice@example.com`). A title that fails is dropped.
A due date needs a quoted phrase in the text and a three-year bound; the
phrase is checked for presence, not meaning, so the person must check the
date. Other invented wording is not detected. Kept
candidates become private sources with ordinary pending proposals. Nothing is a
task until the person accepts that exact proposal version, and no email,
message, or other side effect exists on this path.

Authorization: owners and members with a write-scoped session (Origin and CSRF
for cookies); observers, read-only sessions, and outsiders get 403 before any
call, and membership is rechecked after the call. Cost caps: 20 calls per
person per rolling 24 hours and a monthly deployment budget, checked under a
PostgreSQL advisory lock with the worst-case cost of two attempts (the SDK
retries at most once) reserved before the call; a retried attempt is charged
at its worst case when the request settles.
A reused `request_id` is 409 with no second call. Usage rows keep only
metadata (no text, titles, or workspace) for 90 days and appear in the export;
since 0123b that includes four counts of how many candidates were proposed or skipped.
Logs record the outcome, tokens, and latency only. `ANTHROPIC_LOG` is refused
at startup, and a filter on every `anthropic`, `httpx2`, and `httpcore2`
logger drops records below INFO even if a child logger is set to DEBUG.
`ANTHROPIC_CUSTOM_HEADERS` is refused at startup because it can replace the
`Authorization` header. The SDK gets an explicit key and base URL and its own
HTTP client with `trust_env=False` and no redirects, so proxy, CA-bundle,
netrc, `ANTHROPIC_BASE_URL`, and ambient key variables have no effect.
Provider error messages are never copied. A 422 never echoes the text. Tests
never touch the network. When an account is removed, `python -m
flowpilot_api.delete_ai_data --subject <id>` deletes its consent and usage
rows. See [0068](implementation/0068-ai-task-suggestions.md).

**Imported email ([0114](implementation/0114-email-suggestions.md)).** The same rules
apply to an email the person imported and chose. The server reads the stored text, so
the browser cannot substitute another, and only a source in the caller's own import
ledger qualifies. The stored text is sent: sender, date, subject and body, at most 2,000
characters. The email was written by someone else, who has not agreed to this, and it
may try to instruct the model. The limits above hold: no tools that act, grounded
titles only, and a person accepts each task. A convincing request in an email can still
become a suggestion, so the person must judge it, as they would the email itself.

**Reply text ([0121b](implementation/0121b-ai-reply-drafts.md)).** Off unless
`FLOWPILOT_AI_REPLIES=1`. Hosted mode refuses it unless the owner approved the notice shown,
which a test pins by hash (approved 2026-12-19, version 2).
The person accepts a separate notice (`ai_reply_consents`) and asks for each draft. The
stored email is sent as above; nothing else. The model answers with one tool holding only
`abstain` and `body`; the text is refused if it holds a line starting with a header name
no sentence starts with (`Bcc`, `Cc`, `Reply-To`, `Content-*` and the like), a control,
format, private-use, separator or blank-looking character (Hangul fillers, the braille
blank), the prompt's tags, more than 5,000 characters, a link, address, handle or
phone-length number that is not in the email, or a `javascript:` or `vbscript:` link, or a
`data:`, `file:` or `blob:` one (checked on text with compatibility forms folded and
combining marks removed; look-alike letters from any script are a known gap, harmless in
a plain-text body). The text is the plain-text body, so no line can become a header. It is written
only into an empty reply in `editing`, at the version the person saw, rechecked after the
call; anything else drops the answer. Recipient, subject and thread never come from the
model, and the person approves the exact text before it can reach Gmail (0121a). Usage
rows, caps, logging and deletion are the same as above; the reply's text lives with the
reply.

The AI quality report (0123) is read-only and returns only the signed-in person's own
counts and money: no text, titles, identifiers, other people's use or the deployment's
total spend. Suggestion and reply counts also require active membership of the workspace.

## External action approval

Sending email or messages, changing events, and editing provider data are external side effects. Each action proposal must identify the connected account, provider, exact target, content/payload version, requested operation, and expiry. Approval is recorded against that exact payload. Any edit invalidates approval. The executor must re-check authorization immediately before execution, use an idempotency key, record the provider response, and verify the final state. A model-generated draft or tool call is never approval.

For email, show sender account, recipients, subject, body, and attachments in a clear review step. A convenient send button is appropriate after the user sees and approves those details; do not silently send generated text.

The intended Slack messaging flow must show the sending account, exact channel
or conversation, and content. It uses the same version, expiry, permission
recheck, idempotency, and result verification rules.

## Private native notes

Notes use server-enforced author and workspace scoping. A workspace owner has
access to their own notes. Archiving retains the text. Each mutation records its
actor, operation, time, and version without copying the note body into audit.
Since [0091](implementation/0091-delete-archived-notes.md), the author can
permanently delete an archived note and its history under a per-note erasure
grant that the database checks (archived, own note, active membership) and that
must be released before commit. Since [0095](implementation/0095-delete-inbox-sources.md)
the grant also requires a writing role, and the database re-checks that the
note is still archived when its history is deleted (FP-070). See [0024](implementation/0024-private-sticky-notes.md).

Reviewing a note as a task copies that exact version's text into a private
source owned by the author. The copy stays after the note is edited or
archived, so task evidence does not change. Other members see it only through
the existing owner-approved evidence sharing. Deleting the note keeps these
copies but detaches them: the note link is cleared and the reference becomes a
random `deleted-note:` label (0091). See [0055](implementation/0055-review-private-note-as-task.md).

## Manual workspace events

The signed-in event editor creates private work. Browsing applies active
membership and work visibility before pagination. Only the creator can edit a
scheduled event's fields. The existing versioned cancellation policy permits
active writers to cancel events visible to them, including shared events.
Cookie writes require CSRF. Changes and metadata-only audit events commit together.
See [0025](implementation/0025-manual-workspace-events.md).

## Sorted work pages

Sorted cursors carry only the sort values of a row already returned to the
caller, and every page re-applies membership and visibility, so a forged
cursor only repositions the reader within the rows they are authorized to see.
The fingerprint in a cursor binds it to its workspace, sort, and filters to
catch mistakes; it is not a secret or a MAC. See
[0070](implementation/0070-tidy-work-items.md).

## Deleting your own work and sources

Since [0092](implementation/0092-delete-canceled-work.md), the creator can
permanently delete a canceled private task or event with its checklist,
evidence links and history. The server refuses shared items, unfinished items
and commitments. The deletion runs under a per-item erasure grant that the
database checks (canceled, private, task or event, own item, active
membership), that allows deleting only that item's `audit_events`, and that must
be released before commit. Linked sources stay with their owner, and an
accepted suggestion keeps its decision with its task link cleared.

Since [0095](implementation/0095-delete-inbox-sources.md), a source's owner can
permanently delete a Private inbox source that no task uses as evidence, with
its task suggestion, that suggestion's history and the source's creation audit
row. Evidence is never removed from a task to make a source deletable. The
deletion runs under a per-source erasure grant that the database checks (own
source, no evidence link, active owner or member), that allows deleting only
that source's `source_created` row and its suggestion's `proposal_events`,
re-checks the source when they are deleted, and must be released before commit.

## Workspace sharing

Authors with write capability can review a private work item and the exact
evidence projection visible to other members. Confirmation binds to the
reviewed work version. Linking shared evidence increments that version and
requires a fresh review. A private link changes neither the version nor any
history other members see, because sharing never publishes it
([0085](implementation/0085-private-evidence-history.md)). Sharing publishes the canonical fields and history to the
workspace and retains the separate source and evidence authorization rules.
See [0030](implementation/0030-workspace-sharing.md).

Each work item's `has_evidence` flag follows the same evidence projection: it
is true only when the evidence endpoint would show the viewer an entry, so it
never reveals that someone else's private evidence exists. See
[0084](implementation/0084-evidence-indicator.md).

The review also lists the task's checklist steps, and any checklist change
bumps the version, so an older review cannot share newer steps. Checking a
step follows the status rule (any owner or member who can see the task); only
the creator adds, renames, or deletes steps. See
[0064a](implementation/0064a-task-checklists.md).

The review shows a task's repeat rule, and a rule change bumps the version.
Completing a repeating task creates the next occurrence with the original
creator, owner, and visibility, so a private series stays private even when
another member completes a shared one. The series link is never returned by the
API or the export. See [0064b](implementation/0064b-recurring-tasks.md).

Reopening a completed or canceled task follows the status-change rule: any
owner or member who can see the task, never observers or read-only sessions.
On a shared repeating task whose next occurrence exists, that member's reopen
also clears the reopened occurrence's rule, although only the creator can set
one; the series continues on the next occurrence.
See [0066](implementation/0066-reopen-finished-tasks.md).

## Names in shared workspaces

A person may type a name for their account. Only active members of the same workspace can
read it. People who left, were removed or only have an invitation cannot, and members no
longer see the names of people who are gone. Names are not in work, history, invitation or membership
responses, other people's exports, error texts, logs or AI requests, and changes are not
recorded ([decision 0070](DECISIONS.md)).

A name is not proof of identity: it is not checked, and two people may use the same one or
letters that look alike, or differ only in an invisible character. A page must show the real
ID code beside it, in its own labelled element that is isolated from the name's text
direction, so nothing typed as a name can pass for the ID or move it. It must render the name
as plain text and send full user IDs to the server. See [0140](implementation/0140-names.md)
and the page, [0149](implementation/0149-names-page.md).

## Reminder privacy

Popup reminders must respect the viewer's source/work visibility. Permission to
see a deadline in FlowPilot does not justify exposing private email or note text
in a lock-screen notification. Review notification permissions and preview content,
plus browser/OS delivery and closed-app behavior, before implementation. Timing,
snoozing, dismissal and duplicate-alert suppression should reduce interruption
overload. Increment 0026 displays reminders only on a visible signed-in
workspace page after opt-in. It requests visible item IDs, titles, and timing,
and keeps snooze and dismissal keys in tab memory. Cookie reminder reads require
the tab's existing session token to prevent a replacement cookie in another tab
from authorizing the old page. See [0026](implementation/0026-in-app-reminders.md).
Since [0089](implementation/0089-persistent-reminder-choices.md), reminder
on/off, settings, snoozes and dismissals are saved in this browser's
`localStorage` under the FlowPilot user ID: workspace IDs, opaque occurrence
keys, allowed setting values and times, never titles, the sign-in subject or
tokens. Every read treats the entry as untrusted: unknown values fall back to
defaults, keys must have the expected shape and still matter, snoozes are capped
at 30 minutes, and oversized entries are ignored. The entry can only hide
reminders the server authorized. Sign out and Reset session remove it. A
script injected into the page could read it, but it holds no secrets. Since
[0103](implementation/0103-background-reminder-notifications.md), a person can
opt in to **Background notifications** (decision 0047). The text is constant
("You have a reminder. Open FlowPilot to see it."), with no title, count,
workspace, icon or ID, because lock screens and OS notification history
outlive sign-out. The notification is shown locally by the browser: no push
service (Google, Mozilla, Apple, Microsoft) is contacted and nothing is stored
on the server. A same-origin service worker scoped to `/api/v2/workspace`
shows it. The worker has no fetch handler and keeps no stored copies, so it
cannot see or serve private responses; its script is sent with
`Content-Security-Policy: default-src 'none'`, and Sign out and Reset session
unregister it and close FlowPilot's notifications. A hidden tab makes one
reminder request at the next moment a reminder can appear, never a periodic
poll, and every request is still authorized by the server. Browser permission
is requested only from the person's click and can be withdrawn in the
browser's site settings; the in-app toggle turns notifications off without
it. Closed-app delivery (Web Push) would add a third-party push service,
capability-URL endpoints, a server-side sender and a scheduler; it needs its
own review. Since
[0090](implementation/0090-advance-task-reminders.md), due-task reminders can
cover up to seven days ahead. They return only tasks the viewer can already see
in Work items, and a heads-up's stored key adds only a `:before` suffix, so no
title or new kind of data is stored.

Since [0105b](implementation/0105b-remember-where-i-was.md), the browser also
keeps `flowpilot.place.v1.<user ID>` in `localStorage`: the last workspace ID,
view and Work items option values, never titles. It is read as untrusted, used
only for a workspace the server just listed (so it causes no request), and
removed by Sign out and Reset session. It grants no access.

The chosen color palette is kept in `localStorage` as `flowpilot.appearance.palette`
([0110g](implementation/0110g-workspace-palettes.md)). It holds one of four fixed names,
is ignored if it is anything else, and stays after sign-out because it names no person.

## Provider-specific review notes

- Gmail read scopes for message bodies are restricted. Google states that storing or transmitting restricted-scope data on servers requires a security assessment; verify current OAuth verification and policy obligations before a live integration ([scope reference](https://developers.google.com/workspace/gmail/api/auth/scopes), [Workspace user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)).
- Slack permissions are scope-based and can grant access to conversation content or message posting. Request only the scopes required for an explicitly selected workflow ([Slack scopes](https://api.slack.com/scopes)).
- Microsoft Graph has delegated and application Teams message permissions with materially different reach; broad application permissions may require administrator consent ([permissions reference](https://learn.microsoft.com/graph/permissions-reference?view=graph-rest-1.0)).
- Future note imports require their own review of account support, authorization scopes, and retention before a connector is added.

### Google Gmail API (read-only connection, 0111)

Importing labelled email (0113) adds the
[rules below](#gmail-import-0113).

- **API support.** OAuth 2.0 for web server apps with PKCE
  ([guide](https://developers.google.com/identity/protocols/oauth2/web-server)),
  the token and revoke endpoints at `oauth2.googleapis.com`, and the Gmail API
  `users.getProfile` call. 0113 adds `users.labels.list`, `users.messages.list`
  and `users.messages.get`. Calls use `httpx2` directly (no Google SDK), with no
  redirects, no proxy settings from the environment, a 10-second timeout and
  response size caps.
- **New dependencies.** `cryptography` 50.x (Apache-2.0 OR BSD-3-Clause) and
  `httpx2` 2.16.x (BSD-3-Clause) were already locked as transitive
  dependencies; they are now declared directly because FlowPilot calls them.
- **Minimum scope.** `https://www.googleapis.com/auth/gmail.readonly` only.
  `gmail.metadata` is also restricted and cannot read message bodies, so it
  would not reduce review obligations. Google classifies `gmail.readonly` as
  restricted ([scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)):
  the pilot keeps its Google project in **Testing** with at most 100 named test
  users, where refresh tokens expire after seven days. A public launch would
  need Google's verification and a restricted-scope security assessment.
- **Data stored.** The Gmail address, granted scope, status, timestamps and an
  AES-256-GCM sealed refresh token (decision 0054). The access token, the
  authorization code and the PKCE verifier are never stored; pending starts keep
  only SHA-256 digests and expire after ten minutes.
- **Threats and mitigations.** Login CSRF that attaches an attacker's mailbox
  (a GET that changes nothing, then a same-origin POST under the Strict session
  cookie, decision 0053); a stolen pending cookie (bound to the browser session
  digest and the account); replayed or swapped `state` (single use, hashed,
  newer starts invalidate older ones); scope creep or a grant without a refresh
  token (discarded); a leaked database (sealed tokens, keys only in Railway); a
  ciphertext moved between rows (row-bound associated data); Google outages
  (fixed error pages, no retry loop); tokens or codes in logs (production runs
  without access logs; FlowPilot logs none of them, which a test checks).
- **Revocation.** Disconnecting deletes the stored token, then revokes it at
  Google. If Google cannot be reached, FlowPilot says so and the person can
  remove access in their Google Account. Reconnecting never revokes. If a person
  switches to a different Google account without disconnecting first, the old
  account's grant stays at Google until they remove it there.
- **Owner setup (done 2026-12-14, not switched on).** A Google Cloud project with the Gmail API, an
  External app in Testing with the friends as test users, a Web client whose only
  redirect is `<origin>/api/v2/connections/gmail/callback`, and the Railway
  variables `FLOWPILOT_GMAIL=1`, `FLOWPILOT_GOOGLE_CLIENT_ID`,
  `FLOWPILOT_GOOGLE_CLIENT_SECRET` and `FLOWPILOT_TOKEN_KEYS`.

- **Replacing the encryption key.** `reseal_tokens` moves every provider's stored
  tokens to a new key without showing them (decision 0059). Plaintext exists only in
  the command's memory, as during an import. If a key and a copy of the database may
  both have leaked, re-sealing is not enough: the people affected must disconnect and
  connect again.

#### Gmail import (0113)

- **What is read.** Only on the person's click: the label list, the IDs of
  messages with their `FlowPilot` label, and up to 20 of those messages. The
  grant itself still covers the whole mailbox; the label rule is enforced by
  FlowPilot's server, not by Google.
- **Data stored.** For each email: its Gmail message ID, sender, subject, date and
  text, at most 2,000 characters, as a source only that person can see. No
  attachments, HTML, links behind text, or other recipients. The email was
  written by someone else, so it is third-party personal data: unused imports are
  deleted after 90 days (decision 0056), except those of someone who can no longer
  write in the workspace.
- **Sharing.** An imported email reaches other members only if the person links
  it to a task and chooses to share its summary or excerpt, as with any source.
- **Hostile content.** Email is untrusted. It is reduced to text, never rendered
  as HTML, and shown with `textContent`. Control characters, NUL, lone surrogates and
  direction overrides are removed. Response size, time, MIME depth, part count,
  header count and HTML length are all capped.
- **Prompt injection.** Import makes no model call. An email becomes model input only
  if the person turns on AI suggestions and asks for tasks from that email (0114).
- **Google's Limited Use rules.** Google's
  [user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)
  restricts passing Gmail data to others. FlowPilot passes an email to Anthropic only
  for a feature the person can see, after their consent, and Anthropic's commercial
  terms rule out training on it. Re-check both documents before any launch beyond the
  invited test users.
- **Expired access.** Only Google's `invalid_grant` deletes the stored token and
  marks the connection expired. Google's error text is never stored or returned.
- **Races.** Nothing is stored if the person disconnected, switched account or
  lost write access while Gmail was being read.

### Google Calendar API (read-only import, 0117)

Connecting follows the [Gmail rules](#google-gmail-api-read-only-connection-0111): the
same consent return, sealed tokens, expiry and disconnect. What differs:

- **Minimum scope.** `https://www.googleapis.com/auth/calendar.events.owned.readonly`
  only: events on calendars the person owns, not calendars shared with them. Google
  lists it as sensitive, not restricted. The grant covers every calendar they own;
  FlowPilot's server limits reading to the primary one.
- **Own Google Cloud project.** Google revokes per project, so a shared one would make
  disconnecting Calendar also end Gmail access (decision 0057). FlowPilot refuses to
  start when both clients come from the same project.
- **What is read.** Only on the person's click: the next 14 days of the primary
  calendar, and earlier imports missing from that list. The request names its fields
  and leaves out descriptions, guests' names and addresses, organizers and meeting
  links. It asks for the person's own reply to an invitation, to skip declined events.
- **Data stored.** Title, times, time zone and location as a private event; the Google
  event ID in a ledger; and the calendar's title, which is usually the person's email
  address. Titles can name other people, so events start private and are shared only
  by the person.
- **Hostile content.** Anyone can send an invitation, so titles and locations are
  untrusted. They are reduced to one line of bounded text, shown with `textContent`,
  and never sent to a model. Response size, page count, lookups, changes and time are
  all capped.
- **Overwriting.** An import never changes an event the person edited, shared,
  canceled or deleted (decision 0058), and nothing is stored if they disconnected,
  reconnected or lost write access meanwhile.
- **Retention.** Imported events are the person's work and stay until deleted. Ledger
  rows for deleted events are removed after 365 days by `purge_expired`.

### Slack API (read-only import, 0118)

Connecting follows the [Gmail rules](#google-gmail-api-read-only-connection-0111): the
same consent return, sealed tokens, expiry and disconnect. What differs:

- **Minimum scope.** The user scope `reactions:read`, to which Slack adds `identify`. Any
  other scope, a bot token or an organization-wide install is refused. The scope covers
  every message the person reacted to, with text, in channels and direct messages;
  FlowPilot's server keeps only those this person marked 📥.
- **One workspace.** The grant and every import must name the workspace in
  `FLOWPILOT_SLACK_TEAM_ID`.
- **No PKCE, no token rotation.** Both are one-way settings in Slack. The long-lived token
  is read-only, sealed like the others and revocable. The single-use state, the session
  binding and the cookie still protect the return from consent. Unlike PKCE, they would not
  stop someone who stole an unused code from using it in their own account.
- **Data stored.** The message's text, date and link, at most 2,000 characters, as a source
  only that person can see, and its channel and message IDs in a ledger. No author, no
  names of mentioned people, no files. Messages are third-party personal data.
- **Deletion.** Ending the access from either side deletes the imported messages (decision
  0062). A removal in Slack is noticed at the next import or `purge_expired`, which must
  run at least every two weeks (see the scheduled cleanup below). Only Slack's codes for a removed app or a
  closed account count; any other failure keeps the data. Otherwise the Gmail retention rules
  apply: 90 days unused, 365 days for the record.
- **Hostile content.** Message text is untrusted: bounded, cleaned, shown with
  `textContent`, and never sent to a model. A link's real address is shown beside
  its label, which is cut at 100 characters, unless the message itself is shortened there. Slack's error text is never stored, returned or logged.

### Gmail reply drafts (increment 0121a)

- **API and scope.** Gmail API `users.drafts.create`, `users.drafts.list` and
  `users.drafts.get`, with `https://www.googleapis.com/auth/gmail.compose` only, from a
  separate Google Cloud project. Google lists the scope as restricted
  ([scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)), so outside
  testing mode (listed test users) it needs Google's restricted-scope verification.
- **Startup guards ([0129](implementation/0129-drafts-startup-guards.md)).** FlowPilot refuses
  to start when drafts share a Google project with Gmail or an enabled Calendar. Hosted mode
  also refuses drafts until the owner approves the connection notice, which a test pins by
  hash (not approved yet).
- **What it could do.** The scope also allows sending and changing email. FlowPilot's
  client has no such call. Every draft follows a human approval of its exact recipient,
  subject, body and thread, bound to a version and a hash, and expiring after 15 minutes.
- **Recipients.** Taken from the email's Reply-To or From header in Gmail, never from
  imported text, the person's input or a model. Only one plain address is accepted. The
  page must show when Reply-To differs from From, because a sender can set it.
- **Injection.** The body is set as text with the SMTP policy, so it cannot add headers.
  Subject and threading headers are rebuilt from validated parts.
- **Data.** Recipient addresses and reply text are third-party personal data. They go
  with the email's source (90 days unused at most) or when the person leaves the
  workspace, are in the download, and are deleted by `delete_gmail_draft_data`. Approvals hold a hash, events no content.
- **Revocation.** Disconnecting deletes the token and revokes only the drafting grant.
  Drafts already in Gmail stay.

### Scheduled cleanup (increment 0120)

- **The key.** `FLOWPILOT_CLEANUP_KEY` is in Railway and in GitHub's secrets. It can start
  the retention cleanup and read one result word, nothing else. Startup refuses a weak one,
  it is compared in constant time, and it is never logged.
- **What GitHub learns.** Only the outcome of each run. The job logs are public, so the job
  discards the answer's body, and the site's address is a secret too.
- **The job.** It has no repository permissions, uses no third-party actions, runs only from
  `main` and never for a pull request. It sends the key over HTTPS to one Railway address
  and follows no redirect.
- **Abuse.** One run at a time, 60 seconds apart. Deletion follows the same retention rules
  whoever starts it, so a leaked key cannot delete anything early.

### Anthropic (model provider for AI task suggestions, 0068)

- **API support.** The [Messages API](https://platform.claude.com/docs/en/api/messages)
  with client [tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview)
  and a forced `tool_choice`, through the official Python SDK `anthropic`
  2.20.x (pinned to one minor version and hash-locked). No server tools,
  Files API, batches, or caching.
- **New dependencies (licences from the installed package metadata).**
  `anthropic` 2.15.0 (Apache-2.0), `docstring-parser` 0.18.0 (MIT), `jiter`
  0.19.0 (MIT; a compiled Rust extension), and `sniffio` 1.3.1 (MIT OR
  Apache-2.0). `anyio`, `httpx2`, `opentelemetry-api`, and `pydantic` were
  already locked. The SDK moved to 2.20.0 (published 2026-12-10) in
  [0134](implementation/0134-dependency-updates.md), with no new dependency.
  Check its changelog before enabling, and review each later minor version
  the same way.
- **Minimum scope.** One API key in a dedicated Console workspace with a
  monthly spend limit; never an Admin key. It is stored only in the Railway
  variable `FLOWPILOT_ANTHROPIC_API_KEY`. Rotate it in the Console if exposed.
- **Data sent.** The pasted text or the chosen imported email (sender, date, subject
  and text, also to draft a reply in 0121b), the local date, the fixed system prompt and tool schema. No FlowPilot
  identifiers.
- **Retention and training (fetched 2026-12-01; the owner must re-check before
  enabling).** Anthropic's privacy center says that for its commercial
  products it automatically deletes API inputs and outputs within 30 days of
  receipt or generation, except where a longer-retention service is used, a
  different agreement applies, inputs are flagged for Usage Policy violations
  (kept up to 2 years, classification scores up to 7 years), or law requires
  otherwise ([How long do you store my organization's data?](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)).
  The [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)
  (effective 17 June 2025) state "Anthropic may not train models on Customer
  Content from Services."
- **Price (fetched 2026-12-01).** Claude Haiku 5.5 is listed at $0.10 per
  million input tokens and $0.50 per million output tokens for prompts up to
  100,000 tokens ([pricing](https://platform.claude.com/docs/en/about-claude/pricing)).
  FlowPilot does not hard-code prices: the operator copies them into the two
  price variables, and the budget is only as accurate as those values.
- **Threats and mitigations.** Prompt injection in the pasted text (data-only
  prompt, random tags, forced tool, strict schema, grounding, human review);
  a hijacked or wrong model reply (502 and nothing saved, or candidates
  dropped); cost abuse (per-person cap, monthly budget with reservations,
  `request_id` replay protection, Console spend limit as backstop); leakage of
  pasted text into logs or errors (metadata-only logs, fixed error labels,
  `ANTHROPIC_LOG` refused, a below-INFO filter on every SDK logger); key
  leakage or redirection (environment only, `repr=False`, never logged;
  `ANTHROPIC_CUSTOM_HEADERS` refused; explicit base URL; `trust_env=False`, so
  no proxy or CA override; tests remove provider variables and block sockets).
- **Privacy.** Pasted text leaves FlowPilot only after opt-in and a click next
  to the disclosure. The privacy notice in the
  [pilot checklist](PILOT_CHECKLIST.md) explains what is sent, to whom,
  retention, and how to turn it off.

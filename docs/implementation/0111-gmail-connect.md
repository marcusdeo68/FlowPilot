# Implementation 0111 — Connect Gmail read-only

**Private inbox** can now connect one Gmail account per person, read-only. The
feature is **off unless the operator turns it on** (`FLOWPILOT_GMAIL=1` with a
Google client and token keys, see [SECURITY](../SECURITY.md#google-gmail-api-read-only-connection-0111)).
This increment covers connecting, reconnecting, disconnecting, export, operator
deletion and retention. It stores a sealed refresh token and the Gmail address
but **reads no email yet**: importing messages labelled **FlowPilot** is
[0113](../ROADMAP.md#stage-4--one-read-only-provider-pilot). The panel shows:

> Connecting lets FlowPilot read your Gmail. Google grants read access to the
> whole mailbox; FlowPilot only imports emails you give the label FlowPilot, and
> never changes, sends or deletes anything in Gmail. You can disconnect at any
> time.

## Example

Alex opens **Private inbox** and chooses **Connect Gmail**. FlowPilot records a
pending start and sends the browser to Google's consent page for the single
scope `gmail.readonly`. Alex allows access; Google returns to
`/api/v2/connections/gmail/callback?state=…&code=…`. That page changes nothing:
it shows **Finish connecting Gmail**. Alex chooses it, FlowPilot exchanges the
code, checks the grant, reads the address from Gmail's profile, seals the
refresh token and returns to the workspace, where the panel says **Connected as
alex@example.com.** Later, **Disconnect Gmail** deletes the token and asks
Google to revoke it: **Gmail disconnected. Google no longer gives FlowPilot
access.**

## Request and data path

1. **Status.** `GET /api/v2/connections/gmail` returns
   `available`, `connected`, the disclosure and its version and, when connected,
   `account_email`, `status`, `connected_at` and `last_import_at`, for the
   signed-in account only. It is 404 when the feature is off, so the
   panel stays hidden. A cookie read needs the tab's CSRF token, as for AI
   settings.
2. **Start.** `POST …/start` with `{"disclosure_version": 1}` requires a browser
   session with write scope and the CSRF token, counts against the write limit,
   and rejects a stale disclosure with 409. In one transaction it locks the user
   row, marks earlier pending starts as used, and stores the SHA-256 digests of
   a new `state` and PKCE verifier, the session digest, the redirect URI and the
   client ID, expiring in ten minutes. The verifier goes to the browser in the
   `flowpilot_gmail` cookie (HttpOnly, `SameSite=Lax`, path-scoped to the Gmail
   routes, 600 seconds); `state` goes in the Google URL with the S256 challenge,
   `access_type=offline` and `prompt=consent`.
3. **Return.** `GET …/callback` checks the host, that there is exactly one
   pending cookie, at most 16 query fields, a well-formed `state`, exactly one of
   `code` or `error`, and that `iss` (when present) is Google's issuer. It
   answers with a static page that carries only `state` and either `code` or a
   fixed `provider_error`. The page's CSP allows a same-origin form post and
   nothing else; `Referrer-Policy: strict-origin` keeps the code out of any
   referrer while still letting Chromium send the `Origin` header the next step
   requires (`no-referrer` makes it send `Origin: null`).
4. **Finish.** `POST …/complete` needs the FlowPilot `Origin`, a form body of at
   most 8 KiB, the Strict session cookie and write scope. It consumes the
   pending row for this account and this browser session (`SELECT … FOR UPDATE`,
   then a conditional update), so a replay, an expired start, another session or
   another account all get the same "expired or was already used" page. Then it
   exchanges the code with the verifier and requires a bearer token, exactly the
   `gmail.readonly` scope and a refresh token; otherwise it stores nothing and
   revokes nothing. Finally it reads the profile address, locks the user row,
   seals the refresh token with AES-256-GCM under associated data naming the
   connection, user and provider, and inserts or updates the one
   `provider_connections` row with a `connected` or `reconnected` event; a
   reconnect never revokes the replaced token. Every `complete` response that
   passes the `Origin` check, including a write-limit refusal, is a page that
   clears the pending cookie;
   on other failures it expires within ten minutes and is useless without the
   matching state, session and account.
5. **Disconnect.** `POST …/disconnect` deletes the row and records
   `disconnected` in one transaction, then unseals the token and calls Google's
   revoke endpoint outside the transaction, and records `revoked` or
   `revoke_failed`.
6. **Export, deletion and retention.** The workspace export gains a `gmail`
   object with the connection metadata and recent events, never a token or key
   ID. `python -m flowpilot_api.delete_gmail_data --subject <id>` deletes the
   account's connection, pending starts and events, then revokes the token when
   Gmail is configured ([PILOT_GUIDE](../PILOT_GUIDE.md)). Since
   [0130](0130-gmail-deletion.md) it also deletes imported emails that no task uses. `purge_expired` drops
   pending starts older than a day and events older than 365 days.

## Why it is structured this way

- **A confirmation page, not a mutating GET.** The OAuth return arrives as a
  cross-site top-level GET. If that GET attached the mailbox, an attacker could
  send a victim through their own consent flow and attach the attacker's
  mailbox to the victim's FlowPilot (login CSRF). The sign-in flow already solved
  this (decision 0019); Gmail reuses its page style and model (decision 0053).
- **Bind the start to the session, not just the account.** The pending cookie is
  `Lax` so it survives the return from Google, which makes it the weaker of the
  two cookies. Requiring the Strict session cookie at `complete`, with the
  session digest stored at `start`, means a leaked verifier is useless in
  another browser.
- **Never revoke on reconnect or on a refused grant.** Google keeps one grant per
  account and project; revoking any token from it revokes the newest one too.
  An address change does not prove a different account, because Google accounts
  can be renamed, so FlowPilot never revokes on reconnect.
- **Delete first, then revoke.** If revocation fails or times out, the token is
  already gone from FlowPilot, and the person is told to check their Google
  Account.
- **Row-bound sealing** (decision 0054): a database writer cannot move another
  person's ciphertext into their own connection row and have it open.
- **A Protocol with a fake.** `GoogleClient` has an HTTP implementation and a
  `FakeGoogleClient`; tests inject the fake, and the HTTP adapter is tested
  against `httpx2.MockTransport` with sockets disabled.

## Validation evidence

- `tests/test_token_crypto.py` (sealing, tampering, row binding, rotation, bad
  key settings) and `tests/test_google_client.py` (exact request forms, failure
  mapping without Google's text, no redirects, size caps, timeouts, malformed
  JSON, best-effort revoke, proxies ignored): 32 tests, no network.
- `tests/test_gmail_connections.py` on PostgreSQL: the full connect and
  disconnect path, off by default, startup validation, session and scope
  requirements, origin, session, account and time binding, malformed returns,
  denied consent, unusable grants, Google outages, reconnect without revoke,
  failed revoke, privacy between accounts and in export, append-only events,
  operator deletion and retention, and the migration's refused downgrade.
- `tests/test_gmail_browser.py` in Chromium: hidden when off; connect through a
  routed stand-in for Google, finish, see the address as text, disconnect; a
  denied consent; and axe plus overflow and tap-target checks at 360 px in light
  and dark.
- Full suite, lint, format, pyright, build, JavaScript syntax and the edge
  worker test run before merge; CI records the revision.

## Limitations

- No email is imported yet (0113), and nothing refreshes the access token yet.
- While the Google project is in Testing, refresh tokens expire after seven
  days. FlowPilot will mark the connection **expired** when a refresh fails
  (0113); until then the panel can show "Connected" for a token Google has
  already expired.
- The panel hides **Connect Gmail** while a connection is active, so switching
  accounts there means **Disconnect Gmail** (which revokes) and then connecting.
  A reconnect through the API, or after the connection expires, that switches to
  a different Google account leaves the old account's grant at Google, although
  FlowPilot no longer holds its token. The person removes it
  under their Google Account's third-party connections. A stable account ID
  (from an OpenID scope) could make this safe to automate later.
- Key rotation needs re-sealing (0115); today a removed key makes its tokens
  unreadable, and disconnecting then cannot revoke them.
- The panel has only functional markup; its styling belongs to the UI work.
- A public launch needs Google's restricted-scope verification.

## Next increment

0113 imports messages labelled **FlowPilot** on a button click: refresh the
access token, list and fetch at most a small batch, reduce each message to
plain text, store it as a Private inbox source, and mark the connection expired
when Google refuses the refresh token.

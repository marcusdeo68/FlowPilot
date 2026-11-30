# Implementation 0059 — All-day sign-in

One sign-in now lasts a configured number of hours instead of the provider
token's 15 minutes (FP-058). The operator can also end every session for one
person immediately.

## Example

With `FLOWPILOT_SESSION_HOURS=12`, a friend signs in at 9:00. Auth0's access
token expires at 9:15, but the FlowPilot session lasts until 21:00, so the
workspace stays open and drafts are kept. At 21:00 the session ends and the
friend signs in again.

To remove someone, the owner blocks them in Auth0 and then runs this in the
Railway service shell:

```
python -m flowpilot_api.revoke_sessions --subject 'auth0|<user id>'
```

The command prints `Revoked 2 session(s).` The person's open tabs are signed
out on their next action.

## Request and data path

- **Issuance.** Login completion and `POST /api/v2/session` both call
  `BrowserSessions.start`.
  - It still requires a currently valid, verified token from the configured
    issuer.
  - It sets the expiry to issue time plus the configured lifetime, or to the
    token's expiry when no lifetime is configured.
  - The response `expires_at` is the stored expiry. The cookie `Max-Age` is
    derived from it, so the cookie can end up to a second earlier, never later.
- **Fixed expiry.** The expiry is absolute: requests never renew a session. The
  browser's expiry timer already uses `expires_at`, so the page needed no change.
- **Live authorization.** Every request still checks stored membership.
  Removing someone from a workspace takes effect at once, even inside a long
  session.
- **Revoke command.** `revoke_subject_sessions` revokes all unexpired, unrevoked sessions for
  the configured issuer and one subject in one transaction, with one `revoked`
  audit row each. The command prints only the count. It never prints the
  subject or the database settings.
- **Configuration.** `FLOWPILOT_SESSION_HOURS` accepts ASCII `1` to `12` only.
  Any other value, or setting it without a browser origin, stops startup.

## Why it is structured this way

- **Separate session and token lifetimes.** The access token proves who
  signed in. It stays short so a leaked token is useful only briefly. The
  FlowPilot session is a separate, server-revocable credential with its own
  limit, so the two can differ safely.
- **No sliding renewal.** A stolen cookie still stops working at a fixed time.
- **Explicit revocation.** Blocking a user in Auth0 does not reach FlowPilot's
  sessions, so the operator needs the command.
- **Opt-in.** Without the variable, behavior is unchanged.

## Validation evidence

- **Unit:** parsing accepts `1`, `8`, and `12`. It rejects empty strings,
  zero, 13, leading zeros, spaces, decimals, signs, and non-ASCII digits. It
  also covers lifetime bounds, the origin requirement, and command input and
  error handling.
- **PostgreSQL:**
  - The session outlives the token and still ends at its own expiry.
  - Issuance still rejects expired or foreign tokens.
  - Subject revocation is scoped to one issuer and subject, audited, safe to
    run concurrently, idempotent, and rolled back if auditing fails.
  - Over HTTP, login completion and `POST /api/v2/session` set the configured
    `Max-Age`, writes keep working after the token's lifetime, a deactivated membership gets 403, and revocation gives 401.
- **Chromium:** a 3-second token signs the user out without the setting
  (FP-058 reproduction). With it, the page stays signed in, creates a
  workspace, survives a reload, and signs out.

## Limitations

- **Walking away.** A signed-in, unattended computer stays usable until the
  session ends.
- **Audit detail.** The audit does not record who ran the revoke command.
- **Railway shell.** The command needs shell access to the Railway service.

## Next increment

First-run onboarding and joining: a guided empty state, a copy-ID button, and
a pilot guide.

# Implementation 0058 — Provider sign-out and signed-in account

**Sign out** now ends the identity provider's session as well as FlowPilot's,
so the next **Sign in** in the same browser asks for a password again (FP-056).
The workspace header also shows which account is signed in (FP-057).

## Example

With `FLOWPILOT_LOGIN_END_SESSION_URL=https://flowpilot-pilot.us.auth0.com/oidc/logout`,
choosing **Sign out** does this:

1. `DELETE /api/v2/session` ends the FlowPilot session (204), as before.
2. The browser navigates to
   `https://flowpilot-pilot.us.auth0.com/oidc/logout?client_id=<client id>&post_logout_redirect_uri=https%3A%2F%2Fflowpilot-production-c03bef64.up.railway.app%2Fapi%2Fv2%2Flogin%2Fsigned-out`.
3. Auth0 ends its session and returns to **Signed out of FlowPilot**, which has
   a **Sign in** button.

While signed in, the header reads "Signed in as auth0|…". This is the Auth0
`user_id` shown in the Auth0 dashboard under **User Management → Users**.

## Request and data path

- **Configuration.** `LoginConfig` accepts an optional `end_session_url`.
  - It is validated like the other login endpoints: explicit HTTPS, no query,
    fragment, or credentials.
  - It must share the issuer's host.
  - It may be set only together with the three other login settings.
- **Fixed sign-out URL.** At startup, `LoginFlow.provider_logout` builds one
  fixed URL from configuration: the end-session URL plus `client_id` and
  `post_logout_redirect_uri`.
  - The return address is the configured browser origin plus
    `/api/v2/login/signed-out`.
  - No request data reaches it, so it cannot become an open redirect.
- **Workspace page.** The page carries the URL in `data-provider-logout`.
  `workspace.js` navigates to it only after the local `DELETE` returns 204. If
  the `DELETE` fails, the browser stays on FlowPilot and shows **Retry**.
- **Expired sessions.** When the FlowPilot session has expired or been revoked,
  the signed-out state still shows **Sign out**.
  - It clears the stale cookie (204, no revocation row) and then ends the
    provider session.
  - Sessions last at most 15 minutes while Auth0's lasts much longer, so this
    is the common case on a shared computer.
- **Signed-out page.** `GET /api/v2/login/signed-out` is static, uses the
  sign-in pages' strict headers, and checks only the Host. Auth0 redirects to
  it cross-site, so Fetch Metadata cannot be required. It never reflects the
  query string.
- **Signed-in account.** `GET` and `POST /api/v2/session` now return
  `subject`, the verified token subject FlowPilot already stores. The header
  renders it with `textContent` inside `<bdi>`.

## Why it is structured this way

- **No ID token.** FlowPilot requests no `openid` scope, so it has no ID token
  for `id_token_hint`. OpenID RP-Initiated Logout allows `client_id` instead,
  and Auth0 only returns to an address listed in **Allowed Logout URLs**.
- **The browser navigates; the server calls nothing.** The provider session
  lives in the user's browser, so a browser navigation is what ends it.
  FlowPilot makes no outbound request and keeps no new secret.
- **No new audit event.** FlowPilot cannot see whether the provider logout
  succeeded. The existing `revoked` row records the FlowPilot side, and Auth0's
  tenant logs record the provider side. The audit operation set is unchanged,
  so no migration is needed.
- **Showing the subject.** It is the only account identifier FlowPilot holds.
  Showing an email would require new profile scopes. The subject matches the
  Auth0 dashboard, so the owner can confirm which test user is active.
- **`prompt=login` was rejected.** Adding it to every sign-in would also force
  a password, but at least every 15 minutes, and it would not end the provider
  session.

## Provider review

Auth0 publishes `end_session_endpoint` in the tenant's discovery document. It
accepts `client_id` with `post_logout_redirect_uri` and needs no ID token.
Scopes are unchanged. Logout carries only public configuration.

Threats:

- **Cancelled logout.** Auth0 may ask the user to confirm the logout. If the
  user cancels, the Auth0 session remains.
- **Walking away.** If someone leaves without choosing **Sign out**, the Auth0
  session lasts until the tenant's session timeout. The owner can shorten it in
  Auth0's session settings.

Privacy: the subject is a pseudonymous provider ID, not an email or name.

## Validation evidence

- **Unit:** `tests/test_login_flow.py` covers unsafe end-session URLs,
  environment pairing, empty values, and a host that differs from the issuer.
- **PostgreSQL HTTP:** `tests/test_login_flow.py` checks the following.
  - The workspace page publishes the exact fixed URL, and query manipulation
    does not change it.
  - The signed-out page is static, accepts a cross-site return, and rejects a
    foreign Host.
  - Origin and CSRF still guard `DELETE` when provider logout is configured.
  - An expired session clears without a revocation row.
  - Session responses include `subject`.
- **Chromium:** `tests/test_login_browser.py` models a provider session cookie.
  - It reproduces FP-056: a second sign-in returns without credentials.
  - **Sign out** ends both sessions, and the next sign-in prompts for
    credentials.
  - An expired session can still end the provider session.
  - A failed local sign-out never leaves FlowPilot.
  - A hostile subject renders literally and is cleared on sign-out.
- See [STATUS](../STATUS.md) for results and the live Railway check.
- **Live (2026-11-30):** Auth0 returned to the signed-out page. The next
  sign-in asked for a password, and the header showed each test user's ID.

## Limitations

- FlowPilot cannot confirm that the provider session ended. Auth0's logs are
  the evidence.
- A session left without **Sign out** depends on Auth0's timeout.
- The subject is an opaque ID, not a friendly name.

## Next increment

Complete the live Railway check of provider sign-out, then invite friends.

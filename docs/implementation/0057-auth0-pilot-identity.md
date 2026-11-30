# Implementation 0057 — Auth0 identity for the Railway pilot

The Railway pilot now signs people in through an Auth0 tenant. FlowPilot keeps
no passwords. Auth0 checks the email and password, then FlowPilot verifies the
signed access token Auth0 returns and opens a browser session for that subject.
This increment changes configuration and documentation only. The login code is
unchanged from [0016](0016-browser-login.md).

## Example

A friend chooses **Sign in** on
`https://flowpilot-production-c03bef64.up.railway.app`. FlowPilot redirects to
`https://flowpilot-pilot.us.auth0.com/authorize` with PKCE `S256`, a single-use
state, and the scopes `flowpilot:read flowpilot:write`. After they enter the
password of an account the owner created, Auth0 returns to
`/api/v2/login/callback` with `code`, `state`, and
`iss=https://flowpilot-pilot.us.auth0.com/`. They choose **Continue sign-in**,
FlowPilot exchanges the code and verifies the token, and the workspace opens.

## Provider review

**API support.** The tenant's published OpenID configuration (checked
2026-11-29) lists:

- `authorization_response_iss_parameter_supported: true` (RFC 9207). The live
  callback carried `iss`. Without it, [0016](0016-browser-login.md) rejects
  every callback.
- `code_challenge_methods_supported` includes `S256`.
- `token_endpoint_auth_methods_supported` includes `none`. FlowPilot is a
  public client and holds no client secret.
- `jwks_uri` publishes RS256 signing keys.

The Auth0 API uses the RFC 9068 token profile, so access tokens carry
`typ: at+jwt`, `iss`, `aud`, `sub`, `exp`, `iat`, `jti`, `client_id`, and
`scope`. A successful live sign-in shows that the strict verifier from
[0007](0007-verified-workspace-api.md) accepted them unchanged.

**Minimum scopes.** FlowPilot requests only `flowpilot:read` and
`flowpilot:write`. It does not request `openid`, `profile`, `email`, or
`offline_access`. It receives no ID token, no refresh token, and no profile
claims. Sessions store the issuer, subject, audience, scopes, and expiry, but no profile claims.

**Tenant settings.**

| Setting | Value | Reason |
| --- | --- | --- |
| API identifier (audience) | `https://flowpilot-production-c03bef64.up.railway.app/api` | Binds tokens to this deployment. |
| Token profile, signing | RFC 9068, RS256 | Matches the verifier. |
| Maximum token lifetime | 900 seconds | Required: the verifier rejects longer tokens. Auth0's default is 86400. |
| Offline access | Off | No refresh tokens. |
| Permissions | `flowpilot:read`, `flowpilot:write` | The only scopes requested. |
| Default Audience (tenant) | The API identifier | The authorize request does not name an audience. |
| Application type | Native, no secret | Public client. |
| Grant types | Authorization Code only | No implicit, refresh, password, or device grants. |
| Allowed callback URL | `https://flowpilot-production-c03bef64.up.railway.app/api/v2/login/callback` | Exact match only. |
| API user access | FlowPilot Web authorized for both permissions | Newer tenants deny apps by default. |
| Database connection | Sign-ups disabled | The owner creates every account. |
| Social connections | Disabled for FlowPilot Web | Prevents sign-in with any Google account. |

**Railway variables.** `FLOWPILOT_OIDC_ISSUER` (with trailing slash),
`FLOWPILOT_OIDC_AUDIENCE`, `FLOWPILOT_OIDC_JWKS_URL`,
`FLOWPILOT_LOGIN_CLIENT_ID`, `FLOWPILOT_LOGIN_AUTHORIZATION_URL`, and
`FLOWPILOT_LOGIN_TOKEN_URL`. Every value is public configuration. None is a
secret.

**Threats.**

- *Tenant takeover.* Whoever controls the tenant controls who can sign in. The
  owner's Auth0 login uses multi-factor authentication.
- *Open sign-up.* A stranger could create an account and get an empty
  workspace. Sign-ups are disabled, and the only enabled connection is the
  owner-managed database.
- *Mix-up and code injection.* Issuer response binding, PKCE, and single-use
  state from [0015](0015-login-transactions.md) and
  [0016](0016-browser-login.md) apply unchanged.
- *Another tenant app.* The bearer API does not check `client_id`, so any other
  app authorized for this API could mint usable tokens. Keep FlowPilot Web the
  only authorized app.
- *Shared browser.* Auth0 keeps its own sign-in cookie, and FlowPilot sign-out
  does not end it (FP-056).

**Privacy.** Auth0 stores each invited person's email and password hash, plus
its own sign-in logs. FlowPilot receives none of these and sends Auth0 no
workspace data. Use made-up emails for test accounts. Before inviting friends,
tell them that Auth0 holds their email address.

## Validation evidence

On 2026-11-29, against `main` at `ff87550`:

- The owner signed in as two synthetic test users, one in a private window.
  Each user created a uniquely titled task. Neither task was visible to the
  other user.
- The first attempt returned `invalid_request` ("Client … is not authorized to
  access resource server"). FlowPilot showed **Sign-in cancelled** and created
  no session. Authorizing FlowPilot Web for user access on the API fixed it.
- Railway application and HTTP logs for the deployment were searched for
  `code=`, `state=`, `eyJ`, `access_token`, and `code_verifier`. Nothing
  matched. HTTP logs record only method, path, status, and duration.
- `python -m flowpilot_api.check_railway https://flowpilot-production-c03bef64.up.railway.app` passed all 5 public HTTPS checks.

## Limitations

- FP-056 and FP-057 (sign-out kept the Auth0 session, and no signed-in
  account was shown) are addressed in
  [0058](0058-provider-sign-out-and-account.md), which adds an Allowed Logout
  URL and `FLOWPILOT_LOGIN_END_SESSION_URL`.
- Sleep, cold-start latency, and usage are still unmeasured (FP-044).
- Auth0 Free plan limits can change. Check them before inviting more people.

## Next increment

End the Auth0 session when someone signs out, and show which account is
signed in. Then invite friends.

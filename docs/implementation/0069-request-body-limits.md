# Implementation 0069 — Request body limits

Before this increment, anyone could send a request body of any size to any
POST or PATCH route on the signed-in workspace API. FastAPI reads the whole
body into memory before it checks who is asking, so an anonymous caller could
make the pilot buffer megabytes per request. Only sign-in completion had a cap
(8,192 bytes, [0016](0016-browser-login.md)).

Now every request body has a per-route ceiling, checked before the
application reads it:

| Routes | Limit |
| --- | --- |
| Create a task; edit a task; create an event; edit an event | 65,536 bytes |
| Save a source | 49,152 bytes |
| Create a note; edit a note; send feedback | 32,768 bytes |
| Everything else | 16,384 bytes |

A body over its route's limit gets:

```
HTTP/1.1 413 Request Entity Too Large
connection: close
content-type: application/json
cache-control: no-store
x-content-type-options: nosniff
...

{"detail":"Request body is too large"}
```

The response never repeats any of the input and does not say what the limit
is. Nothing is logged.

## Example

A script sends 70,000 bytes to the feedback route without signing in:

```
curl -i -X POST https://<app>.up.railway.app/api/v2/feedback \
  -H 'Content-Type: application/json' --data-binary @seventy-kilobytes.json
```

The server sees `Content-Length: 70000`, which is over the feedback limit of
32,768, and answers 413 at once. It never reads the body, never runs the
route, and never checks the missing sign-in. A body of exactly 32,768 bytes
would be read and then refused with 401, because the caller is not signed in.

## Request and data path

`services/api/src/flowpilot_api/request_limits.py` holds the whole feature:
the limit table `BODY_LIMITS`, `body_limit_for(method, path)`, and the ASGI
middleware `RequestBodyLimit`. `create_workspace_app` adds the middleware
immediately after creating the app, which makes it the innermost of our
middleware:

```text
uvicorn
└─ RailwayIngress (Railway mode)          wrong host or no HTTPS header → 404
   └─ AuthenticatedIngress (proxy mode)   wrong upstream or secret → 404
      └─ private_response_headers         hosted wrong host → 400; adds no-store, nosniff, ...
         └─ TrustedHostMiddleware (loopback only)   bad Host → 400
            └─ RequestBodyLimit           declared too large → 413; otherwise counts
               └─ FastAPI exception handling → router → route reads the body
```

1. **Pick the limit.** `body_limit_for` compares the method and the decoded
   path (`scope["path"]`, the same path the router uses) with each
   `BODY_LIMITS` entry. Each entry is a FastAPI path template, such as
   `/api/v2/workspaces/{workspace_id}/notes/{note_id}`, compiled to an anchored
   pattern in which `{name}` matches one path segment. Anything that does not
   match exactly, including a trailing slash or an extra segment, gets the
   16,384-byte default. Every method is limited, not only POST and PATCH.
2. **Check the declared length.** If the request has exactly one
   `Content-Length` header made only of ASCII digits, and it is over the
   limit, the middleware sends the 413 itself and returns. It does not call
   the application or `receive`. A value with more than 18 digits counts as
   over the limit, so a huge number cannot overflow anything.
3. **Count everything else.** For chunked bodies, a missing, malformed or
   repeated `Content-Length`, or a declared length that is too small, the
   middleware wraps `receive` and adds up the bytes in each `http.request`
   message. When the total passes the limit it raises
   `starlette.exceptions.HTTPException(413, ..., headers={"Connection": "close"})`.
   Every later call raises again without reading more. `http.disconnect`
   messages pass through uncounted.
4. **Turn the exception into a response.** The route is in the middle of
   reading the body when `receive` raises. FastAPI re-raises Starlette's
   `HTTPException` from body parsing (other errors there become a generic 400),
   and its exception handler sends `{"detail": "Request body is too large"}`
   with status 413 and `Connection: close`. The notes and feedback route
   classes catch only `RequestValidationError`, so the 413 passes through them.
5. **Add the usual headers.** Either way, the 413 travels back out through
   `private_response_headers`, which adds `Cache-Control: no-store`,
   `X-Content-Type-Options: nosniff`, `Referrer-Policy` and `X-Frame-Options`.

## Why it is structured this way

- **Our own middleware, not Starlette's `max_body_size`.** Starlette's option
  answers in plain text, sits outside our middleware (so the 413 would miss the
  security headers), is not passed through by FastAPI's `APIRoute`, and would
  tie us to a library we only depend on through FastAPI. About 70 lines of our
  own code avoid all four problems.
- **Innermost, so the earlier checks still win.** A request for the wrong host
  is turned away by the ingress (404) or host checks (400) before its size
  matters, exactly as before. The size check still runs before any route
  code, including authentication, which is the point: an anonymous caller
  cannot make the app buffer a large body.
- **Reject from the header when we can.** uvicorn sends `100 Continue` to a
  client that asked for it only when the application first calls `receive`.
  Answering from `Content-Length` without calling `receive` means a polite
  client never sends the body at all.
- **Count when we cannot trust the header.** A chunked body has no length,
  and a client can declare a small length and keep sending. Counting the bytes
  actually delivered covers both.
- **`Connection: close`.** After a 413 the rest of the body may still be on
  its way. Closing the connection discards it, instead of trying to read it
  and reuse the connection.
- **The 12-byte rule.** `json.dumps` escapes every non-ASCII character by
  default, and an emoji outside the Basic Multilingual Plane becomes a
  surrogate pair such as `\ud83d\ude00`: 12 bytes for one character. So each
  limit is at least 12 × (the sum of the route's maximum text lengths) + 4,096
  bytes for field names and other structure. A test checks this rule against
  every request body in the OpenAPI schema, so a new text field that would no
  longer fit fails the build. The task and event routes (200 + 4,000
  characters) need 65,296 bytes, just under the 64 KiB ceiling.
- **Constants, not settings.** The limits follow from the validation rules in
  the code, so they live next to them. There is no new environment variable.
- **No per-user rate limit yet (FP-061, since added by
  [0077](0077-write-rate-limits.md)).** Sign-up is closed, so everyone is
  invited and can be revoked, and per-object caps already bound storage
  (50 checklist steps, 50 stored feedback messages, 10 sends a day). An
  in-memory counter would reset every time the app wakes from sleep. Revisit
  this if sign-up opens, a route starts costing money per call, people outside
  the invited group get access, or abuse is seen.

## Validation evidence

`tests/test_request_limits.py` (56 tests):

- **Middleware alone**, with a scripted `receive`: a declared length over the
  limit gets the 413 JSON with neither the app nor `receive` called; a body at
  the limit passes whole and one byte over fails; a too-small declared length
  is counted and stops at the crossing chunk without reading the next; a
  too-large declared length with a tiny body is rejected from the header;
  chunked bodies up to the limit pass and one byte over fails, including as a
  1-byte chunk; malformed, signed, padded, empty, non-ASCII-digit and
  duplicate lengths fall back to counting; a 30-digit length gets 413 without
  an error; disconnects pass through uncounted; lifespan and websocket scopes
  pass through untouched; `body_limit_for` matches every template and rejects
  other methods, trailing slashes, extra segments, encoded literals and
  parameters spanning segments.
- **Limit table**: every entry names a mounted route with that method; every
  limit is between the default and 64 KiB; every request body in the OpenAPI
  schema fits its route under the 12-byte rule.
- **Whole app** (SQLite, no database access): oversized anonymous POSTs to
  feedback, notes, projects and an unknown path get 413 with the security
  headers and no trace of a planted `SYNTHETIC-SECRET-MARK`; at the limit they
  get 401 (404 for the unknown path); chunked oversized bodies get 413, not
  400 or 422; Railway mode answers 404 to a wrong host or a missing HTTPS
  header even for an oversized body, and 413 otherwise; hosted mode answers
  400 to a wrong host; loopback answers 400 from the trusted-host check;
  sign-in completion keeps its 400 page at 8,193 and 16,384 bytes and gets
  413 at 16,385.
- **Real uvicorn server** on a loopback port, with both the h11 and httptools
  parsers: a header-only request declaring 70,000 bytes with
  `Expect: 100-continue` gets `413` with no `100 Continue` first, then the
  connection closes; a 23,100-byte chunked body gets 413 and the connection closes;
  a chunked body of exactly 16,384 bytes gets 401.
- **PostgreSQL**: every text route accepts its worst-case valid body (every
  text field at its maximum length, all emoji, default `json.dumps`), which is
  over 16 KiB, and the text round-trips. A valid body padded with spaces to
  exactly the route limit is saved (201); one byte more gets 413 and writes no
  row.
- **Hosted image smoke check** (`tests/hosted_image_smoke.py`, both phases):
  a header-only 70,000-byte POST to `/api/v2/feedback` through the Railway
  host gets 413 with `Cache-Control: no-store` and `Connection: close`.

No existing test was changed. See [STATUS](../STATUS.md) for the suite results.

## Limitations

- **Per-user write rates** were not limited here (FP-061, decision 0034);
  [0077](0077-write-rate-limits.md) adds them (decision 0038).
- **The legacy loopback API** (`flowpilot_api.main`) is unchanged. It is
  loopback-only with synthetic data.
- **Headers and slow senders.** Header size and how long a slow client may
  take to send its body are left to uvicorn and Railway's edge. This increment
  changes no uvicorn flags.
- **Sign-in completion above 16 KiB.** Completion still answers its own 400
  page for 8,193 to 16,384 bytes, but a larger body now gets the JSON 413
  instead. A browser never sends a completion form that large.
- **Limits are per request, not per connection or per client.** Many requests
  at the limit are still possible; that is the rate-limit question above.

## Next increment

When increment 0068 adds its write route, it registers that route's limit in
`BODY_LIMITS` (the schema budget test fails until it does, if its body would
not fit the default) and its own quota. Then continue the pilot roadmap in
[STATUS](../STATUS.md).

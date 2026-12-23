# 0137 - Cut the tie to the window that opened FlowPilot

Closes the two follow-ups in [0108](0108-links-from-other-sites.md#limitations).

## What changed

When a site opens another page in a new window, it normally keeps a handle to that window. It
cannot read FlowPilot through it, but it could later send the window to a page of its own, such
as a fake sign-in page, while the person thinks they are still in FlowPilot. That worked before
this change.

FlowPilot now sends `Cross-Origin-Opener-Policy: same-origin`. The browser then puts FlowPilot in
a group of windows of its own: `window.opener` is empty, the window's name is cleared, and the
other site sees its handle as a closed window. Links to FlowPilot still work as before.

## Request and data path

`private_response_headers` in `workspace_api.py` already adds `nosniff`, `X-Frame-Options` and
`no-store` to FlowPilot's responses. It now adds this header there too. No API, page script,
migration or setting changed.

The older local dashboard in `main.py` is not changed. It runs only on the owner's computer with
synthetic data, has no sign-in, and is not deployed.

## Every flow that leaves FlowPilot

The strictest value is right because no flow uses an opener. FlowPilot never calls
`window.open`, and no page reads `window.opener` or uses `postMessage`.

| Flow | How it moves | Needs an opener? |
| --- | --- | --- |
| Auth0 sign-in and callback | Same tab: a form POST, redirects, then a button | No |
| Auth0 sign-out | Same tab: `location.assign`, then a redirect back | No |
| Connecting Gmail, Calendar and Slack | Same tab: `location.assign`, a callback page, then a button | No |
| Gmail drafts | The same `provider_routes.py`; it has no page yet | No |
| Notification click | The service worker focuses an open tab or opens a new one, which has no opener | No |
| Help, the only link to a new tab | `target="_blank" rel="noopener"` | No, already cut |

The policy does not touch cookies, `localStorage` or service workers, so the pending sign-in and
connection cookies still arrive after the trip to the provider.

## Why it is built this way

- **`same-origin`, not `same-origin-allow-popups`.** The second value exists for sites that open
  a sign-in or payment popup and wait for its answer. FlowPilot has none. If it ever does, that
  flow needs its own review.
- **In the shared middleware, not a list of pages.** The sign-in, callback, Help and error pages can
  all be opened by another site. One place cannot forget a page. Browsers ignore the header on
  scripts, images and API replies.
- **Not the cross-origin isolation pair.** `Cross-Origin-Embedder-Policy` is for pages that need
  `SharedArrayBuffer`. FlowPilot does not.

## Where browsers honor it

Browsers ignore the header on origins they do not trust, meaning plain HTTP. Loopback is an
exception: `http://127.0.0.1` and `http://localhost` count as trustworthy, so the header **does**
work in local development. Checked on Windows on 2026-12-21 with a small two-origin page:

| Engine | `http://127.0.0.1`, `http://localhost` | Another plain HTTP host name |
| --- | --- | --- |
| Chromium 159 | Tie cut | Ignored; the opener keeps its handle |
| Firefox 159 | Tie cut | Not checked |
| WebKit 27.2 (Playwright build) | Tie cut | Not checked |

FlowPilot cannot run on that last kind of address: `BrowserConfig` accepts only HTTPS host names
when hosted, and only loopback otherwise.

## Example

A page in a chat app opens FlowPilot with `window.open`. Ten minutes later it runs
`opened.location = "https://fake.example/sign-in"`. Before, the FlowPilot tab moved there. Now the
chat page's handle says `closed` and the FlowPilot tab stays where it is.

## Validation

- `tests/test_cross_site_links_browser.py` uses real Chromium, with the other site on `localhost`
  and FlowPilot on `127.0.0.1`:
  - `test_a_link_on_another_site_opens_the_page_but_cannot_embed_it`: a link click opens the page,
    and a frame, an object and an image of the same address get 403. It checks the Fetch
    Metadata Chromium really sends. It passes before this change, because it covers 0108. It
    fails if 0108's exception is removed, and if that exception stops checking for a document
    navigation.
  - `test_a_window_another_site_opens_does_not_keep_its_opener`: for the workspace, Help and
    sign-in pages, the opener is gone, and the other site can neither move nor close the window.
    On a316e50 it fails because the opener is still there. It also passed once in Firefox and
    WebKit on Windows; CI runs it in Chromium only.
- `tests/test_hosted_workspace.py::test_pages_redirects_and_errors_drop_the_window_that_opened_them` checks the
  header on pages, redirects and errors in hosted mode. It fails on a316e50.
- The existing sign-in, sign-out, connection, Help and notification browser tests cover the flows
  above with synthetic providers in Chromium. The two WebKit sign-in tests in CI need Playwright
  1.66 or later. With 1.65.2 they failed both times: Playwright's own driver stopped on the way
  back from the provider ([Playwright 44254](https://github.com/microsoft/playwright/issues/44254)).

## Limitations

- A related WebKit bug, [325840](https://bugs.webkit.org/show_bug.cgi?id=325840), was still open on
  2026-12-22: a navigation to a page with this header can, rarely, never finish. The reports come
  from busy Linux machines (about 1 in 340 to 1 in 1,000 loads). No report names Safari, but the
  faulty code is shared with it. In FlowPilot it would look like a sign-in return that hangs, and
  loading the page again should get past it.
- Not checked against the real Auth0, Google or Slack, or on the live site.
- No test clicks a real notification, because Playwright cannot. A separate check in Chromium
  showed that the service worker still finds the open FlowPilot tab, which is what the click uses.
- An unexpected server error (a plain "Internal Server Error") and a request refused at the
  hosted entrance are sent outside this middleware, so they carry none of these headers, as
  before. They show nothing of FlowPilot, and the tie is cut as soon as that window loads a
  FlowPilot page.
- Until FlowPilot's reply arrives, the other site still controls the window it just opened, as it
  would with any site.
- The header does not stop another site from opening its own copy of a page. People should still
  check the address before signing in.

## Next increment

None planned. Check the header on the live site after the next deployment.

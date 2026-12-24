# Implementation 0134 — December dependency updates

Four waiting Dependabot updates (#113 to #116) are reviewed and combined. Each has its own
commit, so any one can be reverted alone. Playwright (#112) is separate.

| Package | From | To |
| --- | --- | --- |
| `fastapi` | 0.165.0 | 0.167.0 |
| `httpx2` and `httpcore2` | 2.16.2 | 2.18.1 |
| `sqlalchemy` | 2.1.9 | 2.1.10 |
| `anthropic` | 2.15.0 | 2.20.0 |

`httpcore2` is the transport inside `httpx2` and always has the same version. No package is
added or removed. Starlette stays on 1.10.0.

## What changes for FlowPilot

- **SQLAlchemy** fixes a high-severity SQL injection
  ([GHSA-r8f3-r58r-x62g](https://github.com/sqlalchemy/sqlalchemy/security/advisories/GHSA-r8f3-r58r-x62g))
  in untrusted identifiers and inlined values. FlowPilot sends user text as bound
  parameters, which the advisory says are not affected.
- **httpx2** fixes three advisories, in `iter_lines()`, WebSockets and proxy credentials on
  redirects. FlowPilot uses none of the three: it reads with `iter_bytes()` under its own
  size limits, uses no proxy and follows no redirect. Idle connections that the server
  closed are now noticed when they are reused, not on every request.
- **anthropic** keeps API version `2026-10-21` and sends the same request. A dropped
  response is no longer retried when the response said not to retry. `_no_long_waits` (`_limit_retries` since 0145) says
  so when Anthropic asks for a long wait, so that case now costs one request, not two.
- **FastAPI** adds lifespan dependencies and `Annotated` items in `dependencies=`.
  FlowPilot uses neither.

`pyproject.toml` allows one minor version of `anthropic` at a time
([SECURITY](../SECURITY.md)). Its bound moves to `>=2.20,<2.21`, not to Dependabot's
`<2.21` with the old lower bound, which would have accepted six minor versions.

## Request and data path

Nothing moves. The provider clients still build their own HTTP client with
`trust_env=False`, no redirects and a fixed timeout. The adapter still turns every SDK error
into a fixed label. For example, when Anthropic answers 500 and the connection drops before
the body ends, the label is now `status_500` instead of `connection`. Both are
`ModelUnavailable`, so the person sees the same message.

## Python 3.13

From 2.18.0, `httpx2` checks certificates more strictly on Linux with Python 3.13 or later.
The image uses Python 3.12, so nothing changes today. Check the provider connections when
the image moves to 3.13.

## Validation

All four updates together, on Windows with Python 3.12, installed from `uv.lock`:

- Every file hash in the new lock entries matches PyPI, and no package was added.
- Ruff, the format check, Pyright 1.1.407 (79 files, 0 errors) and the build pass.
- All 2,019 non-browser tests with PostgreSQL: 2,006 passed and 13 were skipped because they
  need a Linux shell. `tests/test_session_browser.py`: 4 passed.
- A throwaway script ran FlowPilot's own Anthropic, Google and Slack clients against a
  loopback server on the old and new versions: dropped bodies, timeouts, redirects, retries,
  reused and closed connections. Only the two `anthropic` differences above appeared, and no
  key or message text was logged.
- Each update reverts cleanly alone and leaves a consistent lock file.

## Limits and next step

No live provider was called. The hosted image, Linux, Python 3.11 and the full browser suite
run in CI. Newer releases of `fastapi` (0.168.4) and `anthropic` (2.24.0) exist and were not
reviewed; Dependabot will propose them.

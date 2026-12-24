# Implementation 0068 — Suggest tasks from text (AI)

**Private inbox** can now suggest tasks from pasted text with a language model
(Anthropic's Claude Haiku 5.5 by default). The feature is **off unless the
operator turns it on**, each person must opt in, and every request needs a
click on **Suggest tasks** next to this disclosure:

> Sends this text to Anthropic, the AI provider, to suggest tasks. Nothing
> becomes a task until you accept it. Suggestions can be wrong.

Each suggestion lands in Private inbox as an ordinary pending suggestion. The
person edits, accepts, or dismisses it exactly as for a typed source. The model
never writes canonical state, and nothing acts on its output except that
existing version-bound acceptance.

## Example

Alex opens **Private inbox**, chooses **Turn on AI suggestions**, pastes

```
Thanks for the call. I'll send the Q4 report by Friday. Maybe we should
repaint the office. Can you book the room?
```

and chooses **Suggest tasks** on Tuesday 1 December 2026. The model answers
through the `record_task_suggestions` tool with three candidates: a commitment
("Send the Q4 report", quote "I'll send the Q4 report", due 2026-12-04, quote
"by Friday"), a suggestion ("Repaint the office"), and a request ("Book the
room", quote "Can you book the room?"). Post-processing drops the suggestion
and keeps the two grounded candidates. The response is

```json
{"proposed": 2, "skipped_duplicate": 0, "skipped_ungrounded": 0, "skipped_not_task": 1, "abstained": false}
```

and the panel says "2 suggestions added to your inbox. Review each before it
becomes a task." The inbox lists "I'll send the Q4 report" and "Can you book
the room?". Opening the first shows the title "Send the Q4 report" and the due
date 4 December; **Accept and create task** creates a private task as before.

## Request and data path

1. **Settings** (`AiSettings.from_environment`, read once at startup).
   `FLOWPILOT_AI_SUGGESTIONS` defaults to `0`. With `1`, startup fails with a
   `ValueError` unless `FLOWPILOT_ANTHROPIC_API_KEY`, both prices
   (`FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK`,
   `FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK`, no defaults in code) are set and
   valid. `FLOWPILOT_AI_MONTHLY_BUDGET_USD` defaults to 5,
   `FLOWPILOT_AI_DAILY_LIMIT` to 20, `FLOWPILOT_AI_MODEL` to
   `claude-haiku-5-5` (must match `^claude-[a-z0-9.-]{1,60}$`). Numbers must
   be ASCII digits (`20`, `0.10`; not `２0`, `1e-1` or `Infinity`), and a
   budget smaller than one request's reservation is refused. Setting
   `ANTHROPIC_LOG` is refused, because the SDK's debug log prints request
   bodies, and so is `ANTHROPIC_CUSTOM_HEADERS`, because the SDK adds those
   headers to every request and they can replace `Authorization`. The key is
   held in a `repr=False` field. The fake model client can
   only be injected in code (`create_workspace_app(ai=...)`), never chosen by a
   setting.
2. **Consent.** `PUT /api/v2/ai/consent {"disclosure_version": 1}` stores
   `ai_consents(user_id, disclosure_version, granted_at)`; any other version is
   409. `POST /api/v2/ai/consent/withdraw` deletes it (204). A request
   without consent for the current version is 409.
3. **T1 — reserve** (`_reserve`, one transaction, `lock_timeout` 5 s):
   1. resolve write membership (owner or member; observers, read-only
      sessions, and outsiders get 403 before anything else);
   2. require consent for the current disclosure version;
   3. take `pg_advisory_xact_lock` on one deployment-wide key, the pattern from
      `login_transactions.begin` (a wait over 5 s is 503);
   4. refuse a repeated `request_id` for this person (409, no second call);
   5. purge up to 25 usage rows older than 90 days (in a savepoint);
   6. count this person's calls in the rolling 24 hours; at the limit, 429 with
      `Retry-After` (seconds until the oldest counted call leaves the window);
   7. sum this UTC month's spend, counting unsettled rows at their reserved
      worst case. If adding another reservation would pass the budget, 503
      with `Retry-After` until the next UTC month. The month starts at
      `date_trunc('month', statement_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'`,
      so the session time zone cannot move it;
   8. insert the reserved `ai_usage` row, stamped with the budget query's own
      `statement_timestamp()`, so the month it was checked against is the month
      it is recorded in. The reservation is the worst case for two attempts
      (the first call and the SDK's single retry): per attempt, 10,000 input
      tokens (about 1,500 for the prompt, schema, and tool overhead plus 4
      tokens for each of the 2,000 code points, rounded up) and 1,024 output
      tokens.
4. **Model call, outside any transaction.** `build_request` wraps the text in
   `<untrusted_text id=RANDOM16HEX> … </untrusted_text id=RANDOM16HEX>`, with
   the person's local date outside the tags and no user or workspace
   identifiers. The Anthropic adapter (`ai_anthropic.py`) uses the official
   SDK with an explicit key, `base_url="https://api.anthropic.com"`,
   `timeout=20`, `max_retries=1` (so at most two billed attempts, matching the
   reservation; the reply reports how many retries were taken, and settlement
   charges each retried attempt at its worst case because its usage is
   unknown), OpenTelemetry off, and its own HTTP client
   with `trust_env=False` and no redirects, so `ANTHROPIC_BASE_URL`,
   `HTTPS_PROXY`, `ALL_PROXY`, CA-bundle, and netrc variables have no effect. A
   logging filter on every `anthropic`, `httpx2`, and `httpcore2` logger drops
   records below INFO, even if a child logger is later set to DEBUG. The call
   uses `max_tokens` 1024 and one
   forced tool (`tool_choice {"type": "tool", "name": "record_task_suggestions"}`).
   Its `input_schema` is generated from the pydantic output model with `$ref`s
   inlined and `additionalProperties: false` on every object.
5. **Strict parsing** (`parse_reply`). Nothing is saved and the route returns
   502 when the reply stopped at `max_tokens` or was refused, when there is not
   exactly one call to the tool, when the input fails the strict pydantic model
   (extra fields, more than 5 candidates, wrong types), or when `abstain` is
   true with candidates.
6. **Deterministic post-processing** (`postprocess`, a pure function the
   evaluation harness also uses):
   - keep only `commitment` and `request` candidates (`skipped_not_task`);
   - `title_quote` must appear in the text after collapsing whitespace, and the
     title must pass the typed-title rules (1–200 code points after trimming,
     no control characters) (`skipped_ungrounded` otherwise);
   - the title must not add a detail the text lacks (`skipped_ungrounded`).
     Title and text are first put in one canonical form: NFKC (so fullwidth
     `＠`, `．`, and digits become ASCII), the IDNA full stops U+3002, U+FF0E,
     U+FF61, U+FE52, and U+2024 become `.`, format characters (category Cf,
     such as soft hyphens and zero-width spaces) are removed, every dash
     (category Pd and U+2212) becomes `-`, everything is case-folded, and
     defanged or percent-encoded separators (`[.]`, `(.)`, `{.}`, `[dot]`,
     `(dot)`, `{dot}`, `%2e`; `[@]`, `(@)`, `[at]`, `(at)`, `%40`; `%2f`)
     become `.`, `@`, and `/`. The same tokenizer then reads both:
     - **link-like tokens:** `scheme://…`, `www.…`, a bracketed IPv6 address,
       an email-like `local@domain` (with or without a dot), an `@handle`, an
       IPv4 dotted quad, a domain-like name (dot-separated labels whose last
       label is 2+ letters or punycode `xn--…`), and `host:port` (host
       starting with a letter, 2–5 digit port), each with an optional port and
       `/path`. A title token is compared without its scheme, `www.`, trailing
       slash, and trailing punctuation, and must equal a text token, or equal
       a text token up to a `/` (`example.org` is supported by
       `example.org/docs`; `ample.org` is not). An email address in the text
       also supports its domain. `evil.example/reset`, `Node.js`, and
       `README.md` count as tokens; `v2.1`, `e.g.`, `3 p.m.`, `10:30`, and
       `3.50` do not;
     - **digit groups:** digit runs joined by spaces, dots, dashes, slashes,
       underscores, commas, parentheses, or `+`. A title group with 7 or more
       digits in total, or a run of 5 or more, must equal the digits of whole
       consecutive runs of one text group: `555 867 5309` matches
       `555–867–5309`, but `555-867-530`, `86753`, or `555` and `8675309` from
       different places do not. A date such as `2026-12-04` written into a
       title therefore needs the same date in the text.
     Anything else the model invents in a title (wording, names without a
     link form) is not detected;
   - drop duplicates of the caller's visible unfinished tasks and of earlier
     candidates, comparing NFKC + casefold + punctuation removed + collapsed
     whitespace (`skipped_duplicate`);
   - keep `due_date` only when `due_quote` appears in the text and the date is
     within `[local_date, local_date + 3 years]`; otherwise the task is kept
     without a date. The quote is only checked for presence, not for whether
     it actually means that date: "by Friday" with a wrong Friday passes, and
     the person sees and can correct the date before accepting.
   The route requires `local_date` within one day of the server's UTC date.
7. **T2 — store** (one transaction): recheck write membership; load visible
   unfinished task titles; for each kept candidate insert a private source with
   `WorkService.insert_source` (`reference` `ai-suggestion:<request_id>:<n>`,
   `summary` the supporting quote, `excerpt` the pasted text) and its single
   proposal with `proposals.propose` (title and due date); settle the usage
   row (tokens, cost, latency, outcome) in the same transaction.
8. **Failures.** A model error, invalid output, or T2 error settles the row in
   a best-effort transaction with its outcome (`unavailable`,
   `misconfigured`, `provider_error`, `invalid_output`, `failed`). When usage is
   unknown the reservation stays as the cost. If even that settle fails, the
   unsettled reservation keeps counting against the budget. If membership was
   revoked during the call, T2 inserts nothing, the row is settled as
   `discarded`, and the route returns 403.
9. **Data rights and retention.** `ai_usage` stores the model, prompt version,
   tokens, reserved and actual cost (micro-USD), latency, outcome,
   `request_id`, `user_id`, and timestamps: no text, no titles, no workspace.
   Rows are deleted 90 days after creation by each request's small batch and by
   `python -m flowpilot_api.purge_expired`, which prints an extra line
   "Deleted N AI usage record(s)." only when it deleted some. Each workspace
   export has a top-level `ai` entry with the consent and up to 1,000 usage
   rows. Logs carry metadata only. When an account is removed, the operator
   runs `python -m flowpilot_api.delete_ai_data --subject <id>`, which deletes
   that identity's consent and every usage row and prints only
   "Deleted N AI consent(s) and M AI usage record(s)."; suggestions already in
   an inbox are sources and go with the workspace leave or delete.
10. **Browser** (`web/workspace-ai.js`, built by `workspace-inbox.js`). The panel
    is hidden unless `GET /api/v2/ai/settings` (cookie reads send the tab's
    CSRF token) reports `available`. It shows the disclosure, **Turn on AI
    suggestions** / **Turn off AI suggestions**, a 2,000-character text box with
    a count, the requests used in the last 24 hours, and **Suggest tasks**.
    Navigation is locked while a request is pending. Every status has its own
    message. After a lost response the draft and its `request_id` are kept, so
    a retry returns 409 ("This text was already sent…") instead of a second
    batch; any answered request gets a new ID next time. Model strings appear
    only as `textContent` or form values, and inbox rows use `dir="auto"`.

## Why it is structured this way

- **Reuse the review pipeline unchanged.** One source per candidate keeps the
  one-proposal-per-source rule, so Today, the export, leave/delete, and the
  version-checked acceptance all work with no change. The cost is that the
  pasted text is stored once per candidate (at most 5 × 2,000 characters) and
  an AI source is recognizable only by its reference label.
- **Two transactions.** Holding a transaction or lock during a 20-second call
  would block other writers and pool connections. The reservation makes the
  caps hold anyway: concurrent requests see each other's reserved worst case.
- **Grounding over trust.** A model can be steered by the text it reads. The
  server accepts only candidates whose supporting words are in the text, and
  refuses titles that add a link, domain, address, handle, phone number, or
  other long digit group the text does not contain (step 6 lists the exact
  rules). Other invented wording is not detected; a person still reviews every
  suggestion.
- **Fixed error labels.** SDK and provider messages can echo request content,
  so the adapter maps errors by status and type only and suppresses exception
  chaining.

## Deviations from the plan

- **No `temperature`.** The SDK (anthropic 2.15 then, 2.20 since 0134) sends API version
  `2026-10-21`, which rejects any sampling parameter, and Claude Haiku 5.5
  rejects non-default sampling values on every API version. The forced tool,
  strict schema, and deterministic post-processing provide the repeatability.
- **API key header.** This SDK version sends the key as
  `Authorization: Bearer …`, not `x-api-key`; the adapter test asserts the key
  appears only in that header and never in the body.
- **Reference label** is `ai-suggestion:<request_id>:<n>`, because references
  are unique per person and workspace and one request can create up to five
  sources.
- **Purge entry points.** `retention.purge_expired` keeps its sign-in-only
  return value (existing tests pin it); AI usage has `purge_ai_usage`, run by
  each AI request and by the `purge_expired` command.
- **Consent and duplicate requests both return 409**; the browser re-reads the
  settings to tell them apart.

## Validation evidence

- `tests/test_ai_suggestions_unit.py`: prompt-version hash pin, closed and
  inlined tool schema, random tags, 11 malformed or hijacked outputs (extra
  `action` field, 6 candidates, wrong types, abstain with candidates), tool-call
  count and stop reasons, grounding, links/contacts/numbers, title rules, date
  bounds (including a leap day), duplicates, injection texts, request
  validation, and every settings failure.
- `tests/test_ai_anthropic.py` (socket guard on; `httpx2.MockTransport`
  passed as the adapter's `transport=`, inside the adapter's own
  `trust_env=False` client): exact request body (model, `max_tokens`, system,
  tags, tool, forced `tool_choice`, no `metadata` or `temperature`), key only in
  the authorization header, error mapping for 400/401/403/404/413/429/500/529,
  timeouts and connection errors, SDK retry, no text in DEBUG logs even with
  `anthropic._base_client` set to DEBUG, `ANTHROPIC_BASE_URL`, proxy, CA, and
  ambient key variables ignored, and `ANTHROPIC_CUSTOM_HEADERS` refused.
- Re-audit follow-ups: 26 bypass titles (look-alike dots, invisible
  characters, punycode, `host:port`, IPv6/IPv4, defanged and percent-encoded
  separators, `evil@example`, fullwidth `＠`, Unicode dashes, and `/ _ ,`
  separators) dropped; the same details kept when the text has them in another
  form; whole-token matching (`ce@example.com`, `ample.org`, `555-867-530`,
  `86753` refused against a fuller text token); accented, German, Chinese, and
  Japanese titles kept; the real HTTP client (no mock transport) has no proxy
  mounts, `trust_env` and redirects off, the pinned base URL, no ambient auth
  token, and one retry; a retried attempt is charged at its worst case.
- Audit follow-ups: scheme-less links and separated phone numbers rejected,
  benign titles (`v2.1`, `e.g.`, `$3.50`, `10:30`, `README.md` from the text)
  kept, digits from two numbers not combined, ASCII-only numeric settings, a
  budget smaller than one reservation refused, the HTML disclosure equal to
  `DISCLOSURE`, and `delete_ai_data` scoped to issuer and subject.
- `tests/test_ai_suggestions.py` (PostgreSQL): the full flow into the inbox and
  through acceptance; abstention; consent missing, stale, withdrawn; feature
  off with the client constructor patched to raise; startup errors; observer,
  read-only session, outsider, anonymous; membership revoked mid-call; generic
  422s; the ±1-day local date; repeated `request_id`; 503/502 paths with the
  reservation kept; invalid output; a failed insert; four concurrent requests
  at 19 of 20 (exactly one succeeds); the monthly budget in UTC, +14 and −11
  session time zones; a held advisory lock (503); the export; the 90-day purge
  and command output; database CHECKs; migration round trip and refused
  downgrade; logs without the planted text.
- `tests/test_eval_suggestions.py`: two fake runs byte-identical, `--check`
  exit codes, live-mode guards, and a subprocess check that a fake run never
  imports `anthropic`.
- `tests/test_ai_suggestions_browser.py` (Chromium, fake model injected):
  hidden when off; cookie settings read needs CSRF; consent on and off; suggest,
  review, accept, and the task in Work items; hostile titles rendered literally;
  429, budget 503, temporary 503, and 502 messages keeping the draft; a lost
  response retried with the same `request_id` (409, one model call);
  navigation locked while pending; 360/414 px layout, tap targets, and axe.
- Fake evaluation: see [docs/evals/task-suggestions.md](../evals/task-suggestions.md).

## Limitations

- One candidate per source row; the model fills only title and due date.
- No circuit breaker and no cap on concurrent in-flight calls beyond the
  budget reservation; a provider outage costs each request up to two
  attempts (20 s timeout, one retry).
- Detail grounding is deliberately strict: a title that writes a dotted name
  (`Node.js`), a `host:port`, or a long number the text does not contain in
  the same tokens is dropped, even when harmless, and an over-joined title
  group such as `555-867-5309, 2` no longer matches the text's number. The
  model is told to copy such details exactly.
- A title link with any scheme other than `http://` or `https://` is treated
  as invented, because the comparison drops the scheme (`evil.example://x.org`
  would otherwise ground against `x.org`).
- Detail grounding is defence in depth, not a complete filter. Forms it does
  not recognise still pass: dot look-alikes outside NFKC and the IDNA full
  stops (for example U+00B7, U+30FB, U+2E3C), invisible characters that are
  not format characters (U+034F, variation selectors), digits split by letters
  or by separators it does not list, spelled-out forms ("evil dot com"), bare
  short IPv6 and hex-dotted IPv4. The real boundaries are that titles render
  as plain text and every suggestion needs the person's acceptance. In the
  safe direction it drops some harmless titles: a phone written differently
  from the text (`+44 20` vs `+44 (0)20`), a domain written next to CJK
  characters, `Mr.Smith`, or ASCII digits when the text uses Arabic-Indic
  digits.
- When the provider fails without reporting usage, the full reservation is
  charged against the budget; the budget is therefore conservative.
- A call still in flight at a UTC month boundary is counted in the month it
  was reserved, even if it settles in the next.
- Due quotes are checked for presence, not meaning (step 6).
- `anthropic` 2.15.0 was published on 2026-11-30, the day before this work;
  watch its changelog for fixes before enabling.
- Fake-mode evaluation checks our validation and metric code, not model
  quality. A live run is needed before relying on suggestion quality.
- The budget is FlowPilot's own estimate from the configured prices. Set a
  spend limit in the Anthropic Console as the hard backstop.
- Request body size: the route is capped at 32 KiB in `request_limits.py`
  ([0069](0069-request-body-limits.md)): 12 bytes × 2,000 code points plus
  the date, request ID, and JSON structure.

## Next increment

Run the live evaluation once with the owner's key and record it in
[docs/evals/task-suggestions.md](../evals/task-suggestions.md); then continue
the pilot roadmap in [STATUS](../STATUS.md).

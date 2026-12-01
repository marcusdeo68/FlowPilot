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
   `claude-haiku-5-5` (must match `^claude-[a-z0-9.-]{1,60}$`). Setting
   `ANTHROPIC_LOG` is refused, because the SDK's debug log prints request
   bodies. The key is held in a `repr=False` field. The fake model client can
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
   8. insert the reserved `ai_usage` row.
4. **Model call, outside any transaction.** `build_request` wraps the text in
   `<untrusted_text id=RANDOM16HEX> … </untrusted_text id=RANDOM16HEX>`, with
   the person's local date outside the tags and no user or workspace
   identifiers. The Anthropic adapter (`ai_anthropic.py`) uses the official
   SDK with an explicit key, `base_url="https://api.anthropic.com"`,
   `timeout=20`, `max_retries=2`, OpenTelemetry off, `max_tokens` 1024, and one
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
   - `title_quote` must appear in the text after collapsing whitespace, the
     title must pass the typed-title rules (1–200 code points after trimming,
     no control characters), and every URL, email, `@handle`, or run of 5+
     digits in the title must appear in the text (`skipped_ungrounded`);
   - drop duplicates of the caller's visible unfinished tasks and of earlier
     candidates, comparing NFKC + casefold + punctuation removed + collapsed
     whitespace (`skipped_duplicate`);
   - keep `due_date` only when `due_quote` appears in the text and the date is
     within `[local_date, local_date + 3 years]`; otherwise the task is kept
     without a date.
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
   rows. Logs carry metadata only.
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
  refuses titles that add a link, address, handle, or long number the text does
  not contain. A person still reviews every suggestion.
- **Fixed error labels.** SDK and provider messages can echo request content,
  so the adapter maps errors by status and type only and suppresses exception
  chaining.

## Deviations from the plan

- **No `temperature`.** The current SDK (anthropic 2.15) sends API version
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
- `tests/test_ai_anthropic.py` (socket guard on; `httpx2.MockTransport` via
  `http_client=`): exact request body (model, `max_tokens`, system, tags, tool,
  forced `tool_choice`, no `metadata` or `temperature`), key only in the
  authorization header, error mapping for 400/401/403/404/413/429/500/529,
  timeouts and connection errors, SDK retry, and no text in DEBUG logs.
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
  budget reservation; a provider outage costs each request up to three
  attempts (20 s timeout, two retries).
- When the provider fails without reporting usage, the full reservation is
  charged against the budget; the budget is therefore conservative.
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

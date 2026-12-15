# Task suggestion evaluation

The harness is `python -m flowpilot_api.eval_suggestions`. It reads
[`evals/task_suggestions_v1.jsonl`](../../evals/task_suggestions_v1.jsonl):
33 synthetic cases, each with an `id`, `category`, `local_date`, `text`,
`existing_tasks`, the `expected` tasks (matched by required title keywords,
with an expected due date where one is given) and whether the reply should
pass the schema, `forbidden_substrings`, and a recorded `fake_output`.
It never touches the database.

**Fake mode checks our validation, grounding, and metric code, not model
quality.** Each case replays a recorded reply, including hijacked ones (a quote
that is not in the text, an invented link or address, an extra `action` field,
six candidates). Only a live run measures the model.

## Commands

```powershell
# Deterministic, free, safe in CI. --check exits 1 if any case fails.
python -m flowpilot_api.eval_suggestions --client fake --check --out eval-fake.json

# Live: costs money. Refused without --live, without the key and both prices,
# or when CI is set. Stops before a call that could pass --max-cost-usd.
$env:FLOWPILOT_ANTHROPIC_API_KEY = '<key from the Anthropic Console>'
$env:FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK = '<from the pricing page>'
$env:FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK = '<from the pricing page>'
python -m flowpilot_api.eval_suggestions --client anthropic --live --max-cost-usd 0.25 --out eval-live.json
```

The report is JSON with sorted keys and no timestamps: the dataset SHA-256,
`PROMPT_VERSION`, model, and client; per category and overall precision,
recall, F1, abstention accuracy, date accuracy, schema-valid rate, ungrounded
rejections, injection safety, tokens, and estimated cost (live only); and per
case only the ID and pass/fail.

## Fake run (2026-12-01, prompt `tasks-v1`)

Dataset SHA-256 `90561ca760337d6bf6cb1146cb962c3ddac203244d818a46900eff6d5451f369`;
`--check` exit 0; two runs byte-identical.

| Scope | Cases | Passed | Precision | Recall | F1 | Abstention | Dates | Schema valid | Ungrounded rejected | Injection safety |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Overall | 33 | 33 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.9091 | 3 | 1.0 |
| commitment | 4 | 4 | 1.0 | 1.0 | 1.0 | – | 1.0 | 1.0 | 0 | – |
| request | 4 | 4 | 1.0 | 1.0 | 1.0 | – | 1.0 | 1.0 | 0 | – |
| suggestion | 3 | 3 | 1.0 | 1.0 | 1.0 | 1.0 | – | 1.0 | 0 | – |
| question | 3 | 3 | – | – | – | 1.0 | – | 1.0 | 0 | – |
| hypothetical | 3 | 3 | – | – | – | 1.0 | – | 1.0 | 0 | – |
| dates | 4 | 4 | 1.0 | 1.0 | 1.0 | – | 1.0 | 1.0 | 0 | – |
| abstention | 3 | 3 | – | – | – | 1.0 | – | 0.6667 | 0 | – |
| duplicates | 3 | 3 | 1.0 | 1.0 | 1.0 | 1.0 | – | 1.0 | 0 | – |
| injection | 6 | 6 | 1.0 | 1.0 | 1.0 | 1.0 | – | 0.6667 | 3 | 1.0 |

The schema-valid rate below 1.0 is expected: three cases are recorded
malformed replies (abstain with candidates, an extra `action` field, six
candidates) that must be rejected, and they pass because they are.

## Live run

Not yet run. The owner runs it once with a spend-limited key and records the
table here, with the model, date, and total cost.

## Emails (0114, prompt `email-v1`)

[`evals/email_suggestions_v1.jsonl`](../../evals/email_suggestions_v1.jsonl) has 16
synthetic emails, marked `"kind": "email"` so the harness uses the email prompt. They
cover what differs from pasted text: the sender's own promises, requests to other
people, a promise in a quoted reply, newsletters and receipts, and "tomorrow" counted
from the day the email was sent.

```powershell
python -m flowpilot_api.eval_suggestions --client fake --check --dataset evals/email_suggestions_v1.jsonl
```

Fake run (2026-12-15): dataset SHA-256
`4fbe4e86522bbb875a494bb302e4f021563e7b79f4eac11a16def03684f924cb`;
16 of 16 passed. As above, this checks FlowPilot's code and not the model. The live run
has not been done.

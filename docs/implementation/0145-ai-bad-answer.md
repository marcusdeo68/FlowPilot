# 0145 Handling unreadable model responses

A provider can return HTTP 200 with an HTML error page. In that case the
Anthropic SDK raised `JSONDecodeError` outside FlowPilot's model error handling.
The person saw a generic failure. The provider might still have billed the call.

## From request to settlement

After consent and a usage reservation, [task suggestions](0068-ai-task-suggestions.md)
and [reply drafting](0121b-ai-reply-drafts.md) call the same Anthropic adapter.
It now reads the JSON after the SDK finishes its HTTP attempts. This keeps the
existing retry policy and avoids retrying an unreadable success. A valid message
still works if the server omits the content type.

The adapter checks the assistant message, content blocks, tool fields and usage
before building a `ModelReply`. Reading the original values prevents conversion
of a boolean or fraction into a token count. Both counts must fit nonnegative
PostgreSQL integers. The two services still check their own tool names, schemas
and refusal rules. A valid message with an invalid proposal can therefore still
report actual usage.

An unreadable response becomes `ModelFailed("bad_response")`. Suppressing the
decoder traceback keeps provider text out of ordinary error reports. The API
returns 502 and settles the reservation as `provider_error` with unknown token
counts. It keeps the reserved cost. No task proposal is created and an empty
reply stays at its original version. Saving to Gmail still requires approval.

## Verification and limits

On base `7eef3e4` with Anthropic 2.20.0, the mock HTML response raised
`JSONDecodeError`. On the working tree, all 56 adapter tests and the two
`bad_model_response` PostgreSQL tests passed. They cover malformed bodies,
retry counts, log and traceback privacy, settlement and unchanged records.
The transport and Gmail client are fakes. These tests cannot establish what a
provider actually billed. Next, verify this revision in CI before release.

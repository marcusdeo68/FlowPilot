# 0128 - AI quality in Your data

## What changed

**Settings > Your data** ends with **AI quality**: the signed-in person's own report from
[0123](0123-ai-quality-report.md) and [0123b](0123b-skipped-suggestion-counts.md) for the
last 7, 30 or 90 days. It shows AI requests by outcome, what happened to suggestions, what
FlowPilot skipped, AI-written replies, estimated spend and response time. There is no API,
migration, permission or dependency change.

## Request and data path

Opening **Your data** calls `createWorkspaceData.show()`, which loads the workspace summary
and, separately, `createWorkspaceQuality.show()`. That sends
`GET /api/v2/ai/quality-report?days=30` with the session cookie and CSRF token. Changing the
period sends a new request. Nothing is stored in the browser.

## Why it is built this way

- **It loads on its own.** The section sits outside `#data-actions`, which waits for the
  workspace summary, so either request can fail while the other still works. It is last, so
  a late report never moves the Leave and Delete buttons.
- **Missing is not zero, and zero is not missing.** Counts show 0. A rate with no candidates reads "Not enough data". When the only
  requests are older than 0123b's counts it reads "Unknown". Rates show their size, such as
  "25% (1 of 4)", because a percentage of four means little.
- **All or nothing.** The whole report is built before any of it is shown, and every number
  is checked, so an unexpected answer becomes an error with **Retry AI quality**.
- **Late answers are ignored.** Each load takes a new generation. Changing the period, view
  or workspace, or signing out, makes an older answer stale.
- **AI off still shows history.** The report answers from past records when AI is off. Only
  a 404 hides the section. The page does not know whether AI is on, so the budget line says
  "when AI is on".

## Example

Sam pasted a note. The AI found four possible tasks: two became suggestions, one repeated an
open task and one was not backed by the text. **Repeated an open task** reads "25% (1 of 4)"
and **Not a task** reads "0% (0 of 4)". Sam's email request from before 0123b reads "Unknown".

## Validation

`tests/test_ai_quality_browser.py` (Chromium and PostgreSQL): real rows, an empty account, the
period, late answers, 503 and Retry, malformed answers, 404, 401, a failed workspace summary,
every outcome label, exact dollar amounts and reply counts, clearing on sign-out,
and phone layout with axe in light and dark.

## Limitations

- Counts leave out requests made with a retired prompt version, but spend includes them, so
  the two can disagree.
- With few requests, percentages and the 95% time mean little.
- A deployment that never used AI still shows the section, with "No AI requests".
- **Your data** needs an open workspace, so the report does too.
- Not checked with a screen reader or a real phone (FP-009).

## Next

Use the report with real pilot activity before changing prompts.

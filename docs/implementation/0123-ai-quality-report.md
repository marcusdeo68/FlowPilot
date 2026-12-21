# 0123 - AI quality report

## What changed

A signed-in person can ask how well the AI has worked for them:
`GET /api/v2/ai/quality-report?days=30` (1 to 90 days). The answer is counts and money only:

- **Model requests** for notes (0068), imported email (0114) and replies (0121b), by outcome:
  proposed, abstained, nothing found, invalid output, provider error, and so on. A request
  that never finished is counted as `unsettled`.
- **Suggestions** made in the window from pasted text (`from_notes`, 0068) and from email: how many were accepted,
  dismissed or still waiting, how many the person corrected before deciding, and the median
  time from suggestion to decision.
- **AI-written replies** filled in the window, and how many the person then edited, approved
  and saved to Gmail.
- **Cost**: the person's own spend in the window and this UTC month, next to the monthly
  budget. The budget is shared by everyone on the deployment, so the report says so, and it
  never shows the total or anyone else's spend.
- **Latency**: how long the model took (median and 95th percentile).

It is on whether or not AI is turned on: with AI off it shows past use, or zeros. There is
no page yet (UI work); the route is ready for one.

## Request and data path

The route sits next to `/api/v2/ai/settings` in `ai_routes.py` and uses the same rule: read
scope, and a cookie request must send its CSRF token. `ai_quality.quality_report` opens a
read-only transaction (`SET TRANSACTION READ ONLY`), finds the person's user row from the
verified token, and runs four queries:

1. `ai_usage` grouped by prompt version and outcome.
2. `ai_usage` again for money (a running request counts at its reservation, as the budget
   check does) and latency percentiles.
3. `proposal_events` (`suggested`) joined to `task_proposals` and `source_items`, with a
   lateral lookup of the first accept or dismiss.
4. `reply_draft_events`, grouped by draft, starting from the first `ai_filled`.

Every query is limited to `user_id = me`. Suggestion and reply rows must also be in a
workspace where the person is still an active member.

## Why it is built this way

- **Only data that already exists.** Each request already writes `ai_usage`; each decision
  already writes `proposal_events`; replies already write `reply_draft_events`. No new
  table, column, setting or tracking was added, so there is nothing new to protect, export
  or delete (decision 0066).
- **Counts, never content.** The report never needs a title or text to be useful, so none is
  returned: no titles, quotes, identifiers or workspace names.
- **One person's own data.** `ai_usage` has no workspace, so the report is per account, like
  the AI settings. Counting other members would turn a quality report into monitoring.
- **A suggestion from notes is attributed by a real request.** Its source reference reads
  `ai-suggestion:<request id>:<n>`, but a person can type any reference on a source they add
  by hand. The query counts it only if that person's `ai_usage` has a row for that request
  id (compared as text, so a malformed reference cannot make the cast fail).
- **90 days at most**, because `ai_usage` rows are deleted after 90 days; a longer window would
  count suggestions whose requests are already gone.

## Example

A person pastes a note, the AI suggests two tasks, they correct one title and accept it, and
dismiss the other. The report then shows `requests.notes.proposed = 1`,
`suggestions.from_notes` with `created 2, accepted 1, dismissed 1, edited_before_decision 1`,
`cost.window_microusd = 165` (the fake model's 900 input and 150 output tokens), and one
latency sample.

## Validation

`tests/test_ai_quality_report.py` (17, PostgreSQL, fake model):

- an empty account and a person with no user row get zeros;
- the full path above, with no text, title or identifier in the response and no row changed;
- other people in the same workspace and in another workspace are never counted, while their
  own report shows the rows were real;
- a hand-typed `ai-suggestion:` reference, a malformed one and a `note:` one are not counted;
  one matching a real request is;
- outcomes per prompt, an unsettled request at its reservation, a retired prompt left out of
  the counts but in the money, and the window edge;
- this month follows UTC months;
- AI-filled replies and what happened next, ignoring replies without AI text and older ones;
- a workspace the person left stops counting;
- suggestions older than the window are left out;
- with AI off, a signed-in tab still sees its history, and a cookie request without the
  tab's CSRF token is refused;
- a bad window (`0`, `91`, `x`, `1.5`, `-3`) is the generic 422, and no sign-in is 401.

Removing the person filter, the membership check or the request match makes three of these
tests fail.

## Limitations

- The report shows current data, not a permanent history: leaving a workspace or erasing
  data removes the events it counts, while `ai_usage` stays for its 90 days.
- It cannot measure suggestions the AI missed; that needs labelled examples (the offline
  evaluation in `docs/evals`).
- Skipped suggestions (duplicate, ungrounded, not a task) are returned to the caller but not
  stored, so they are not in the report. Storing them would touch the billing path; it is a
  possible follow-up (three nullable counts on `ai_usage`).
- Email requests and email suggestions are separate counts; an email suggestion does not
  record which request made it.
- A person can make a suggestion they typed by hand count as an AI one, by giving its source
  a reference that names one of their own earlier AI requests. This only changes their own
  counts.
- Tested with synthetic data and a fake model only.

## Next

A page for the report (UI work), then, if the pilot wants it, storing skipped counts.

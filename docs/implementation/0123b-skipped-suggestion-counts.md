# 0123b - Skipped-suggestion counts

## What changed

When a note or email AI request settles, its `ai_usage` row now also records what became
of the model's candidates: how many became suggestions (`proposed`) and how many were
skipped as a duplicate of an unfinished task (`skipped_duplicate`), as not backed by the
text (`skipped_ungrounded`), or as not a task (`skipped_not_task`). Before this, those
counts were returned to the browser and then lost.

The AI quality report (0123) gains a `candidates` block for notes and email: requests with
counts, requests without them, the four totals and three rates. ROADMAP Stage 7 asks for
the duplicate rate; this is it.

## Request and data path

`postprocess` already sorts every candidate into exactly one of the four groups. In
`_run`, on the success path only, the counts are passed to `_settle`, which writes them in
the same `UPDATE` that records the cost. That `UPDATE` runs in the transaction that saves
the suggestions, so the counts and the suggestions are committed together or not at all.

Every other path leaves the four columns NULL: a provider error, invalid output, a
discarded or failed request (the model's answer was never sorted, or the save was rolled
back), and every AI reply, which has no candidates. The report reads NULL as "unknown",
never as zero.

## Why it is built this way

- **The billing write is unchanged.** The cost expression, the reservation, the retry
  charge and the `settled_at IS NULL` guard are the same; only four bound values were
  added to the statement. The existing cost assertions (165 micro-USD for the fake model's
  tokens) still pass with counts present.
- **Four columns, not three.** A rate needs the number of candidates, which needs the
  proposed count too; the suggestions table cannot supply it, because suggestions can be
  deleted.
- **The database refuses impossible rows.** CHECK constraints keep each count between 0
  and 5 (the most candidates a request may return), all four set or all four NULL, their
  sum at most 5, counts only on `proposed`, `none` or `abstained`, and `proposed` exactly
  when at least one suggestion was made. A write on the wrong path fails loudly.
- **NULL means unknown.** Requests made before this release have no counts; reporting
  them as zeros would lower every rate. They are counted separately as
  `requests_unknown`.
- **No new personal data of a new kind.** The counts are integers about the person's own
  requests, like the token counts beside them. They appear in the export, go with the
  usage row on deletion, and are purged with it after 90 days (decision 0067).

## Example

A pasted note produces four candidates: two good tasks, one suggestion ("Repaint") and one
with an invented address. Two suggestions are saved; the row records
`proposed 2, skipped_duplicate 0, skipped_ungrounded 1, skipped_not_task 1`. The report's
`candidates.from_notes` then shows 4 candidates, an ungrounded rate of 0.25 and a duplicate
rate of 0.

## Migration

`0035_ai_usage_candidates` adds four nullable `smallint` columns and the CHECKs above.
Adding nullable columns does not rewrite the table, but the checks scan it once under an
exclusive lock. With 90 days of pilot requests that takes well under a second; an AI
request arriving during it waits, and after 5 seconds gets the usual "try again" (503).

Deploy order: the migration must run before the new code serves requests, as for every
FlowPilot migration (0032). New code on the old schema would fail to settle a request,
leaving its reservation counted. Old code on the new schema is safe: it writes no counts,
which the checks allow, and `/readyz` reports the revision mismatch.

The downgrade refuses while any row holds counts (rows are purged after 90 days), as
earlier AI migrations refuse while their data exists.

## Validation

- `tests/test_ai_usage_candidates.py` (12): nine impossible rows are each refused by a CHECK
  constraint, and so is a running (unsettled) request carrying counts; possible rows are kept; the downgrade passes while no row has counts and is
  refused once one does.
- `tests/test_ai_suggestions.py`: the full path stores `(2, 0, 1, 1)` with the unchanged
  cost; an abstention stores zeros and a "none" request its real counts; provider errors,
  invalid output and a failed insert leave NULL; the export includes the four counts.
- `tests/test_ai_reply_draft.py`: an AI reply leaves NULL.
- `tests/test_ai_quality_report.py`: counted, unknown and unrelated rows (running, failed,
  replies, another person's, outside the window) are told apart, and the rates are right.
- `tests/test_ai_email_suggestions.py`: its downgrade test now clears the counts first,
  because they block downgrading past 0035 by design, and its refusal check now names
  0030's own message ("email suggestions exist"), so it still proves that refusal.

## Limitations

- Requests made before this release stay "unknown" until they are purged.
- The counts say what the checks skipped, not whether the checks were right: a skipped
  duplicate might have been a real new task. Labelled examples (`docs/evals`) answer that.
- Synthetic data and a fake model only.

## Next

The page is [0128](0128-ai-quality-view.md).

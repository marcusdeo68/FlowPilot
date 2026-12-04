# Implementation 0055 — Review a private note as a task

Choose **Review as task** on an active card in **Notes**. FlowPilot saves a
copy of that exact note version in your private inbox and opens its task
suggestion. Correct, accept, or dismiss it there as you would for any manual
source. Nothing becomes a task until you accept the suggestion.

## Example

Write the note “Prepare the agenda” and choose **Review as task**. The
suggestion's title is “Prepare the agenda”. Accept it to create a private task.
Later, edit the note to “Rewritten agenda”. The task's source evidence still
shows “Prepare the agenda”, because the copy belongs to version 1. Choosing
**Review as task** again creates a separate suggestion for version 2. Choosing
it on version 1 from a stale page returns a conflict and asks you to refresh.

## Request and data path

1. The Notes view sends `PUT /api/v2/workspaces/{workspace_id}/notes/{note_id}/task-proposal`
   with only `{"expected_version": N}` and the session's CSRF token.
2. `ProposalService.suggest_from_note` resolves the caller's stored, active,
   write-capable membership before it reads any note. Read-only sessions,
   observers, inactive members, and outsiders receive 403 without learning
   whether the note exists.
3. It locks the caller's own note row (`FOR UPDATE`). Someone else's note,
   including the workspace owner's view of a member's note, returns 404. A
   stale version or an archived note returns 409.
4. If a source for this note version already exists, the service returns its
   proposal in its current state: pending, corrected, accepted, or dismissed.
5. Otherwise it inserts a private `source_items` row with `note_id` and
   `note_version`, a `source_created` audit event, the task proposal, and its
   `suggested` event in the same transaction.
6. The browser hands the proposal to the existing inbox detail view, which
   reloads the source and the current proposal before showing them.

The source keeps the raw note body as its excerpt, including surrounding
whitespace and literal markup. Its summary is the trimmed body cut to 500
characters, and the suggested title is the trimmed body cut to 200 characters.
The browser displays each value as text, never HTML.

## Why it is structured this way

- **One immutable snapshot per note version.** Notes stay editable. Evidence
  must not change after a task has been accepted from it. Copying the reviewed
  version gives the task stable evidence, and the foreign keys to `notes` and
  `note_events` prove that the author wrote that version.
- **Separate reference namespaces.** Migration `0012_note_task_proposals`
  replaces the old per-owner reference constraint with two partial unique
  indexes. Manual references stay unique for manually captured sources. Each
  `(note_id, note_version)` pair can have at most one source.
- **Idempotent retries.** The note row lock serializes concurrent requests for
  the same note and blocks a concurrent edit until commit. The second request
  then finds the committed source and returns the same proposal. The unique
  index is a database backstop. A lost response can be retried safely.
- **Shared helpers instead of a second code path.** `WorkService.insert_source`
  and `proposals.propose` run inside the caller's transaction. Manual sources
  and note snapshots use the same insert, audit, and suggestion rules. A failed
  suggestion event rolls back the source and its audit together.
- **Stored source text is returned as written.** `WorkService.get_source` no
  longer revalidates rows through the stripping input model. Values were
  validated when written and remain bound by database checks, so manual sources
  read back unchanged while note snapshots keep their exact excerpt.
- **The route lives with the notes routes.** Its validation errors use the
  generic `{"detail":"Invalid note request"}` and never echo submitted text.

No model, inference, or external action is involved. The title is a literal
truncation of untrusted note text. Accepting still requires the existing
version-bound review from [0009](0009-private-task-review.md).

## Validation evidence

- PostgreSQL tests in `tests/test_note_task_proposals.py` cover the full API
  sequence, idempotent retries in each proposal state, a second note version,
  unchanged evidence, strict request validation, 401/403/404/409 boundaries,
  rollback after a failed proposal event, concurrent duplicate requests, and
  migration upgrade, guarded downgrade, and manual source preservation.
- Chromium tests in `tests/test_login_browser.py` cover the inbox handoff and
  focus, literal rendering, accepted and dismissed retries, a lost response,
  navigation locking, the stale-version refresh, and evidence after an edit.
- See [STATUS](../STATUS.md) for the exact commands and results.

## Limitations

- Snapshots are retained after the note is edited or archived. Permanent note
  deletion must decide what happens to snapshots and their evidence first.
- An archived note's 409 uses the generic transition message.
- Each note is reviewed one at a time. There is no bulk review or automatic
  suggestion.

Apply `alembic upgrade head` to reach `0012_note_task_proposals` before
starting the updated workspace. The downgrade refuses while note snapshots exist.

## Next increment

Repeat the workflow with separate synthetic accounts in Railway staging. Stage
2's inbox items are now complete (see the
[roadmap](../ROADMAP.md#stage-2--unified-manual-workflow-ui-shell-started)); later inbox
work continues with AI suggestions in Stage 3.

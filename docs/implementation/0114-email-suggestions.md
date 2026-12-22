# Implementation 0114 — Suggest tasks from an imported email

A person can import emails labelled **FlowPilot** ([0113](0113-gmail-import.md)) and can
ask AI for tasks in pasted text ([0068](0068-ai-task-suggestions.md)). This increment
joins the two: open an imported email, choose **Suggest tasks with AI**, and review each
suggestion beside the email it came from.

## What the person sees

Priya writes: "Can you send me the room list by Friday? I'll book the catering."

1. Alex opens the email in **Private inbox**. Next to the button, a note says the email,
   with its sender, date and subject, goes to Anthropic. Opening the email sends nothing.
2. Alex chooses **Suggest tasks with AI** and gets "Send Priya the room list", due
   Friday. The catering is Priya's task, so it is not suggested.
3. Alex can edit the title or date, then accepts it. Only now is it a task.

With several suggestions, a row of buttons under the email switches between them. They
are disabled while there are unsaved changes. If AI suggestions are off, the email says
where to turn them on. Any other source looks as it did before.

## Request and data path

`POST /api/v2/workspaces/{workspace}/sources/{source}/ai/task-suggestions` takes only the
person's local date and a request ID.

1. **First transaction.** Check write access and consent. Read the email's text through
   the import ledger, so only an email this person imported qualifies. Refuse if it
   already has AI suggestions. Check the daily limit and the budget, then reserve the
   cost. Nothing has been sent if any of this fails.
2. **Model call**, with no transaction open.
3. **Second transaction.** Check access again, lock the email and check that it still
   exists and has no AI suggestions. Keep only grounded candidates (0068), store them
   and settle the cost.

If the email was deleted or access was lost meanwhile, nothing is stored and the usage
row says `discarded`. The call still counts toward the limits, because it was paid for.

## Why it is structured this way

- **The suggestions belong to the email.** `task_proposals.candidate` is 0 for the one
  suggestion any source can have and 1 to 5 for the AI ones, unique per source. Deleting
  the email, or its 90-day expiry, removes them all; a task made from one keeps the
  email (decision 0060).
- **The email has its own prompt.** The pasted-text prompt treats "I'll send the report"
  as the person's promise. In an email it is the sender's. `email-v1` is written for the
  reader and counts "tomorrow" from the email's date. `tasks-v1` is unchanged, and a test
  pins both by hash. Both use the same answer schema, so one validator serves them.
- **Both disclosures have new versions.** People agreed to send text they paste. Sending
  someone else's email is different, so they are asked again. The Gmail disclosure also
  says when an email leaves FlowPilot.
- **Checking a lost answer never sends the email again.** The page keeps the request's ID
  until it knows how the request ended, also while
  the person looks at another view. While the model is still working, the server
  answers 409 with `Retry-After` and the page says so. Afterwards a 409 means it is over,
  and the saved suggestions are shown. If nothing was found, the person may ask again.

## Migration

`0030_email_suggestions` adds the column and replaces
`UNIQUE (workspace_id, source_id)` with `UNIQUE (workspace_id, source_id, candidate)`.
The release before it must include the `proposals.py` change from
[0115](0115-key-rotation.md), because Railway migrates while that release still serves
requests. Downgrading is refused while an email has AI suggestions.

**Deploy 0115 first, and check that it is live, before deploying this.**

While this deploys, the previous release can show an email with several suggestions more
than once in the inbox, and can fail to delete it. Both end when the new release takes
over, and neither loses data.

## Validation

- `tests/test_ai_email_suggestions.py`: the full path; a manual suggestion beside AI
  ones; deletion; export; one send per email; other people's, hand-made and missing
  sources; consent to the old disclosure; limits; deletion, lost access and a second
  request during the call; operator deletion; and the migration both ways.
- `tests/test_email_suggestions_browser.py`, in Chromium: review by keyboard, unsaved
  changes, hostile text, the consent hint, a lost answer, and phone width with axe.
- `evals/email_suggestions_v1.jsonl`: 16 synthetic emails with recorded replies.

## Limitations

- **Two separate requests can both send the email.** Asking in two tabs at once, or
  reloading the page or signing in again while a request runs, makes a new request. Only one
  set of suggestions is kept, but both calls are paid for and count toward the limits.
- **Rolling back.** The release before this one expects at most one suggestion per
  source. Once an email has several, that release fails when someone asks for a
  suggestion on it or deletes it. This can also happen for a moment while both
  containers run during the deployment. No email has suggestions until Gmail is on, so
  deploy this release first and don't roll back past it afterwards.
- The email prompt has not been run against the real model. The recorded replies check
  FlowPilot's code, not the model's judgement. A live run costs money and needs the
  owner's approval.
- Only the stored text is used, so anything after 2,000 characters is not considered.
- The model doesn't know the person's name. In an email to several people it may suggest
  a task that was meant for someone else.

## Next

Enable Gmail for one test account, then run the live evaluation. Slack (0118) follows.

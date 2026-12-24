# Implementation 0117 — Import events from Google Calendar

A person can connect their Google Calendar and choose **Import next 14 days**. Each
event becomes a private FlowPilot event in the open workspace, so it appears on Today
and in reminders. Importing again follows changes made in Google, except for events
the person changed or shared in FlowPilot. FlowPilot never changes anything in Google.

It is off unless `FLOWPILOT_CALENDAR=1`, and builds on the
[shared connection code](0116-shared-connections.md).

## What the person sees

**Private inbox** has a **Google Calendar** panel beside Gmail's: what will be read,
then **Connect Google Calendar**. After connecting it shows the calendar's name with
**Import next 14 days** and **Disconnect Google Calendar**.

After an import it says what happened, for example "Added 2 private events. Updated 1
event. Did not change 1 event that you edited or shared in FlowPilot."

| In Google | In FlowPilot |
| --- | --- |
| Meeting with a time | Same times and time zone |
| All-day event | "All day" with the same date or dates in every time zone ([0150](0150-all-day-events.md)) |
| One date of a repeating event | One event; each date is separate |
| Invitation not answered yet | Imported |
| Invitation declined, or event canceled | Not imported; canceled in FlowPilot if it was imported before |
| Birthday, focus time, out of office, working location | Skipped and counted |

Only the title, times, time zone and location are copied. Descriptions, guests,
organizers and meeting links are never requested from Google.

## Request path

```
click → POST /connections/calendar/import {workspace_id}
  1. transaction: check write access, claim the connection (one per minute)
  2. no transaction: refresh the token, list the window, look up missing events
  3. transaction: re-check connection and role, then add, update or cancel
```

1. **List.** `events.list` on the primary calendar, with repeating events expanded,
   up to 4 pages of 250.
2. **Look up what is missing.** An imported event that the list no longer contains was
   canceled, or moved out of the window. FlowPilot asks Google about up to 25 per
   click, starting with those it has never asked about or asked about longest ago
   (`looked_up_at`). It does this only after reading the complete list.
3. **Store.** Up to 100 changes per click. "There are more" asks the person to import
   again.

If Google fails partway, what was read is stored and nothing is canceled by guesswork.

## Which copy wins

`calendar_imported_events` (migration `0029_calendar_imports`) is a ledger with one
row per person and Google event: which FlowPilot event it became, and the **version
FlowPilot last wrote**. An import changes an event only if it is still:

- created by this person, private and scheduled; and
- at exactly the version in the ledger.

Every edit, share or cancellation in FlowPilot raises the version, so this one
comparison covers all of them (decision 0058).

### One example

Alex imports "Planning" at 10:00, which is stored as version 1.

1. Google moves it to 11:00. The next import finds version 1 in both places, updates
   the event and records version 2.
2. Alex renames it "Planning with Sam" in FlowPilot: version 3.
3. Google moves it to 12:00. The ledger says 2 and the event says 3, so the import
   leaves it and reports "Did not change 1 event".
4. Alex deletes it. The ledger row stays with an empty `work_id`, so it never returns.

An event that an **import** canceled is still at the ledger's version. If it returns in
Google, for example because the person accepts an invitation after declining it, it is
added again as a new event, because a canceled FlowPilot event is final. The canceled one
stays in history. An event the **person** canceled has a higher version and stays canceled.

## Why it is structured this way

- **Events, not evidence.** An email is something to act on, so it becomes a source. A
  meeting is already a commitment at a time, which is what a FlowPilot event is.
  Today, reminders, history, sharing and deletion work without new code.
- **The existing write paths.** Imported events are created, updated and canceled
  through `WorkService`, so each change has an audit event and a version.
- **Not found never cancels.** Google also answers "not found" after a person connects
  a different account. Canceling on it could wipe out every imported event.
- **No sync token.** Google's incremental sync cannot be combined with a moving time
  window. Reading two weeks on a click is small enough to repeat.
- **One workspace per event.** Importing into a second workspace leaves out events that
  are already in the first one, rather than creating duplicate reminders.
- **One panel script.** `workspace-connections.js` replaces `workspace-gmail.js`. Each
  provider supplies its name and sentences.

## Limits that changed

- **Export.** A busy calendar could pass the limit of 1,000 items per kind and block
  the whole download. Work items now have a limit of 5,000, and their history 25,000.
- **Time zones.** `America` is a folder in the time zone database, not a zone. Sending
  it to the existing event form caused a 500; it is now the usual 422 (FP-082).

## Operator notes

- Calendar needs its **own Google Cloud project** (decision 0057). FlowPilot refuses to
  start if Gmail and Calendar use clients from the same project.
- Variables: `FLOWPILOT_CALENDAR=1`, `FLOWPILOT_CALENDAR_CLIENT_ID`,
  `FLOWPILOT_CALENDAR_CLIENT_SECRET`, and the shared `FLOWPILOT_TOKEN_KEYS`. The client's
  only redirect is `<origin>/api/v2/connections/calendar/callback`.
- `python -m flowpilot_api.delete_calendar_data --subject …` deletes a person's
  connection and ledger and asks Google to remove the access. Their events stay until
  they or their workspace are deleted.
- `purge_expired` also deletes ledger rows whose event was deleted from FlowPilot and
  that are over a year old.

## Validation evidence

- `tests/test_calendar_events.py`: times, time zones, clock changes, all-day events,
  hostile text, declined and canceled events, the exact Google request, malformed and
  oversized answers. It opens no network connection.
- `tests/test_calendar_import.py` on PostgreSQL: repeat imports, updates, cancellations,
  edited, shared, canceled and deleted events, a second workspace, every limit, failures
  partway, the time budget, expiry, changes during an import, roles, Gmail and Calendar
  connected together, export, operator deletion, retention and the refused downgrade.
- `tests/test_calendar_browser.py` in Chromium: connect, import, update, cancel and
  disconnect, with hostile titles shown as text; the panel at 360 px with axe, light
  and dark.

## Limitations

- **Not yet tried with a real Google Calendar.** The tests use a fake Google. Before
  offering it, check with a test account that the scope allows both requests, that
  canceled and declined events arrive as expected, and what name is shown.
- Only the primary calendar, and only the next 14 days. An event that has ended is not
  updated again.
- With more than 1,000 events in 14 days, only the first 1,000 are read and missing
  ones are never looked up, so cancellations are not noticed. The import keeps saying
  there are more.
- If Google gives the dates of a moved repeating event new IDs and answers "not found"
  for the old ones, the old dates stay beside the new ones. Check this with the test
  account.
- Nothing is imported in the background. A change in Google appears after the next
  click.
- A deleted event never returns, even after deleting a whole workspace and importing
  into a new one. The import says how many it left out.
- After switching to another Google account, events from the first account stay and are
  no longer updated.
- While the Google project is in testing, Google ends each person's access after 7
  days, so they must connect again.

## Next increment

0118 connects Slack and imports messages the person marks with an emoji reaction.

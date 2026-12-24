# 0150 - All-day events keep their date

## What changed

An all-day event imported from Google Calendar was stored only as two midnights in its own
zone (FP-096). Every view turned those into the viewer's clock, so a London holiday on
December 23 read "Tue, Dec 22, 4:00 PM to Wed, Dec 23, 4:00 PM" in Los Angeles.

It now keeps its calendar date, the same for every viewer.

| Where | Shown |
| --- | --- |
| Today, details, sharing review | All day, Wed, Dec 23 |
| Several days | All day, Wed, Dec 23 to Fri, Dec 25 |
| Date column (Work items, search, Schedule list) | Dec 23 all day |
| Week and Calendar | Event · All day, on each of its dates |
| Reminders | None |

**Reminders.** An event reminder says "Starts 9:21 AM", some minutes ahead. An all-day event
has no start time, so it gets no reminder; it is listed on Today. This is the plainest rule:
no new setting and no invented hour.

**Editing.** Only the title and description can change here. The form hides the times, and
the server refuses them with "The dates of an all-day event cannot be changed here".

## Data path

```
Google {"date": "2026-12-23"} to {"date": "2026-12-24"} (the end is exclusive)
  -> to_event: start_date, end_date, and the two midnights as before
  -> work_items: version-checked, dates and instants in one UPDATE
  -> API: start_date and end_date, null for a timed event
  -> page: draws the date without a time zone
```

There is no separate approval step for Calendar: the person's **Import next 14 days** click
is the approval, as in [0117](0117-calendar-import.md). Imported text is still untrusted.

## Why it is built this way

- **Two date columns, not a guess.** A timed event from midnight to midnight has the same
  two instants, so guessing would hide some real times. The words "All day." in the
  description cannot decide either, because a person can edit them.
- **The instants stay.** They still order lists and give Load more a stable position.
- **The viewer's date filters the lists.** Today and Schedule send `local_date`, so an event
  stays until the viewer's own day ends. The server checks it, limits it to one day either
  side of its own UTC date, and uses it only after the usual access filter. Without it, an
  event ends when the day ends in its own zone.
- **The week compares dates with dates.** All-day events sort at the start of their day.
- **Only the import sets the dates.** The create API refuses them.

## Migration 0038

`0038_all_day_events` adds nullable `start_date` and `end_date`. One check requires both or
neither, the end after the start, and an event. Its parent is `0035_ai_usage_candidates`.

- Safe during a deploy: the previous version names neither column, so it can still read and
  insert. Nothing is rewritten. The table is locked only for the change and one read of it;
  if the lock takes over five seconds to get, the migration fails and changes nothing.
- The downgrade refuses while an all-day event exists, so no date is lost silently.
- `0036_title_trgm` (#148) and `0037_display_names` (#152) have the same parent. Whichever
  merges later must be re-pointed at the newest merged revision.

**Rows imported earlier stay readable and unchanged.** They show midnight times until an
import covers them. If the event is still private and was not changed here, that import sets
its dates.

## What else reads an event's time

| Reader | Result |
| --- | --- |
| Search | Uses titles only; its rows use the same Date column |
| Sharing | Shows the date and zone; other members get the same dates |
| History and audit entries | Store no times |
| Export of a person's data | Includes both dates |
| Deletion of work, workspace or account | Removes whole rows; unchanged |
| Task heads-up reminders | Tasks only |
| Hidden-tab wake timer | Skips all-day events |
| Load more | Still by start instant, then ID |
| AI suggestions and replies | Do not read event times |

## Example

"Conference" runs December 23 to 25 in London. Google sends the 23rd and the 26th. In Tokyo
and in Los Angeles, Today reads "All day, Wed, Dec 23 to Fri, Dec 25", and Calendar lists it
on exactly those three dates.

## Validation evidence

- `tests/test_all_day_events.py`: seven zone and clock-change cases, timed to all-day and
  back, earlier rows, edits, lists, access, reminders, export, checks and the downgrade.
- `tests/test_all_day_browser.py` in Chromium: every view in Los Angeles and Tokyo, the date
  from UTC+14 to UTC-12, a page left open past midnight, and no reminder or wake-up.

Google was the fake client throughout. See [STATUS](../STATUS.md) for the results.

## Limitations

- With `FLOWPILOT_DATABASE_POOL=pooled`, each open connection of the previous version can fail one
  event insert right after the migration; a retry works. The pilot uses `disabled`, where none failed.
- In a week with a clock change, an all-day event can sort an hour before or after its day starts.
- **An all-day event imported before this change and then edited or shared in FlowPilot
  keeps its midnight times**, because imports never change such an event.
- All-day events cannot be created or moved in FlowPilot.
- Schedule orders by start instant, so an all-day event from a distant zone can sit a few
  rows from its date. Its own date is always right.
- The Date column gives the first day only. Open the event for the range.

## Next

Check a real all-day event with the [live-test runbook](../LIVE_TEST_RUNBOOK.md) before
Google Calendar is switched on.

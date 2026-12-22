# 0138 - Event times agree everywhere

## What changed

The same event showed different times in different places (FP-091). Today and an event's
details used the event's own time zone. The Date column, Calendar, Week and reminders used
the viewer's. A meeting imported from London read 10:00 AM on Today and 11:00 AM elsewhere
for someone in Paris, who could have turned up an hour early.

Every view now shows **the viewer's own time**.

| Case | Shown |
| --- | --- |
| Today or tomorrow | Today, 9:21 to 9:51 AM |
| Another day | Wed, Dec 23, 10:00 to 11:00 AM |
| Another year | Mon, Dec 22, 2025, 10:00 to 11:00 AM |
| Across midnight | Today, 11:30 PM to tomorrow, 12:30 AM |
| Several days | Wed, Dec 23, 10:00 AM to Fri, Dec 25, 4:00 PM |
| The viewer's clocks go back | Sun, Nov 1, 1:30 AM PDT to 1:10 AM PST |

When the event's zone shows a different time, a second line says so: "10:00 AM in London".
It adds the date if that differs too ("Tue, Dec 22, 1:00 AM in London"). When both clocks
agree, there is no second line.

The sharing review, which lists the exact stored values, starts them with **Your time**.
The editor still edits in the event's own zone. Nothing stored or sent has changed.

## Why the earlier choice was reversed

Notes [0023](0023-today-upcoming-events.md), [0025](0025-manual-workspace-events.md),
[0041](0041-workspace-schedule.md) and [0042](0042-schedule-deadlines.md) chose the event's
zone on purpose. Then, a person typed every event and its zone themselves. The Date column,
Week and Calendar came later and use the viewer's day, because a calendar has to. Imported
events (0117) made the two disagree in daily use. Those notes now point here.

## Data path

There is no new request. The API already sends `starts_at`, `ends_at` and `time_zone`.
`renderEventTimes` in `workspace-events.js` draws both lines for Today and for an event's
details. The sharing review uses only its first part, `eventLine`.

## Why it is built this way

- **Offsets are compared, not zone names.** Phoenix and Los Angeles agree in summer and
  differ in winter. London is seven hours from Los Angeles for a few days each autumn and
  eight for most of the year. The page compares what both clocks show at the event's start
  and at its end. The second line gives the start. If a clock change means that only the end
  differs, it says "ends 3:30 AM in Phoenix".
- **The viewer's zone is named only on days when their clocks change,** because a time can
  then occur twice. That is simpler than working out which times repeat, and right on any
  single change day. An event that spans two clock changes months apart does not name the zone.
- **The locale decides the clock and the date order.** A shared ending, such as "AM", is
  written once. Korean puts it first, so it stays on both times.
- **Not `Intl.DateTimeFormat.formatRange`.** It would be shorter, but on the night clocks go
  back it shows a one-hour event from 1:30 to 1:30 AM as just "1:30 AM", and in spring it
  gives the start the wrong zone name. It also cannot say "Today" or "tomorrow".
- **"to", not a dash,** because a screen reader reads it aloud.
- **"Today" and "Tomorrow" are corrected after midnight.** The old text had full dates and
  could not go stale. A page left open overnight checks the date once a minute.
- **Places and other zones.** `America/Argentina/Buenos_Aires` reads "in Buenos Aires". `UTC`
  or `US/Eastern` is not a place, so its short name is used: "6:00 PM UTC".
- **A zone the browser does not know** still falls back to UTC, now on the second line. The
  viewer's own time is right either way.

## Example

Ana in Paris imports a meeting stored as `2026-07-03T09:00:00Z` in `Europe/London`. Today,
the event's details, the Date column, Calendar, Week and the reminder all say 11:00 AM.
Today and the details add "10:00 AM in London". If she edits it, the form shows 10:00 and
`Europe/London`.

## Validation

`tests/test_event_times_browser.py` sets Chromium's time zone and locale. One test follows a
real event through Today, the Date column, its details, the sharing review, Calendar, Week
and the reminder. The others cover the table above, clock changes in both directions, other
zones, four locales and a page left open past midnight. All fail on the previous page. See
[STATUS](../STATUS.md) for totals.

## Limitations

- Calendar and Week keep their own wording ("9:21 AM – 9:51 AM"), and with the Date column
  and reminders they do not show the second line. Open the event to see it.
- An all-day event imported from Google is stored as midnight to midnight, so it reads "Wed,
  Dec 23, 12:00 AM to Thu, Dec 24, 12:00 AM". In another zone its first line can start on a
  different date (FP-096).
- The Date column and the lists themselves still refresh only on the next load, so "Today"
  there can be out of date after midnight.
- The second line does not give the end separately when both ends differ. If one zone's
  clocks change during the event, only the start there is certain from it. The viewer's own
  line is always complete.
- The browser's time zone data decides. An old browser can miss a recent law change.
- Dates follow the viewer's language, but "Today", "to" and "in" are English, like the rest
  of FlowPilot.

## Next

The visual redesign of these rows. It can keep the two lines and their `<time>` elements.

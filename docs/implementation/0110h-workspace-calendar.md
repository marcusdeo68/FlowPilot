# 0110h Workspace calendar and navigation

Desktop navigation sits on the left. Work items have a maximum width of
43 rem. Phone navigation stays behind Menu. Settings opens Your data,
where downloading, leaving and deletion retain their separate controls.

The Calendar button selects Month in the existing Schedule view. The
browser computes local week boundaries using the same locale and local
midnights as Week. It requests four to six authorized work-week windows
for the selected workspace. Each date reuses Week's task and event rules.
Selecting another date within the month requires no new request.
For example, an event from Monday night until midnight appears on Monday
only. A task due on Tuesday stays on Tuesday in every time zone.

New event fills the selected local date and an editable 09:00 to 10:00
slot. Saving uses the existing private event editor and server permission
checks. The month reloads after a save. A failed week prevents a misleading
partial month. Retry reads it again. A generation counter discards stale
responses. Session and permission errors take priority across concurrent
reads so a temporary outage cannot mask a permission change. A plus sign flags possible truncation within a week.

Private inbox uses [Gmail](0113-gmail-import.md),
[Google Calendar](0117-calendar-import.md), [Slack](0118-slack-import.md)
and [email suggestions](0114-email-suggestions.md) when enabled. Viewing
the month adds no OAuth scope, provider request or AI submission. Imports
and requests for AI suggestions still need user action. Calendar shows
FlowPilot data, including events previously imported into this workspace.

## Verification and next increment

Local Chromium and PostgreSQL checks covered date rollover, leap day,
cross-midnight events, retry, stale responses, capped weeks and phone
accessibility. All eight month cases passed, including saving an event on a
fall-back date and handling a failed read alongside a 401 or 403. All 23
connector cases passed with synthetic accounts. See the [verification record](../STATUS.md)
for full runs, retries and the Firefox startup gap. Live provider connections and hosted deployment are outside
this local check. The current month reads separate weekly snapshots.
Measure performance on the pilot before considering a single month endpoint.

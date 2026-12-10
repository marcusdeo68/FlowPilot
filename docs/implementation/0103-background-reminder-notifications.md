# Implementation 0103 — Background reminder notifications

In-app reminders ([0026](0026-in-app-reminders.md),
[0089](0089-persistent-reminder-choices.md)) appeared only while FlowPilot was
on screen. A person working in another tab or window missed them. This
increment adds an opt-in OS notification while a FlowPilot tab is open, with
text that reveals nothing. Delivery while FlowPilot is closed is not part of it
(see Limitations and decision 0047).

## Changed behavior

- **Reminder settings** has a **Background notifications** toggle
  (`aria-pressed`). It is off by default and is available only while **In-app
  reminders** is on. It is saved with the other reminder choices for that
  workspace in this browser.
- Turning it on asks the browser for notification permission, from the click.
  If the browser refuses, the toggle stays off and the status says "Your
  browser blocks FlowPilot notifications. Allow them in this site's browser
  settings." If the browser lacks notifications or service workers, the toggle
  is disabled and in-app reminders keep working.
- While it is on, each reminder that first appears while the page is unfocused
  or hidden shows one notification: title "FlowPilot", body "You have a
  reminder. Open FlowPilot to see it.", tag `flowpilot-reminder`. Several
  reminders, or several tabs, replace one notification instead of stacking. A
  reminder already shown on screen is never announced; a snoozed one can be
  announced again when its snooze ends.
- Clicking the notification brings an open FlowPilot window forward, or opens
  `/api/v2/workspace`.
- Turning the toggle or reminders off, losing access to the workspace, a
  sign-out in another tab, Sign out and Reset session close FlowPilot's
  notifications. Sign out and Reset session also unregister the service worker.

## Example

A pilot user turns on reminders and **Background notifications**, then switches
to another tab to write an email. Fifteen minutes before their synthetic
"Standup" event, the hidden FlowPilot tab wakes once, asks the server for
reminders, and the OS shows "FlowPilot — You have a reminder. Open FlowPilot to
see it." Clicking it returns to FlowPilot, where the popup shows "Standup".

## Request and data path

No new API, migration or server data.

1. `workspace-reminders.js` registers `/api/v2/workspace-sw.js` with scope
   `/api/v2/workspace` when the person opts in (and on later loads while the
   choice is on).
2. A visible tab keeps polling `GET /reminders` every 30 seconds. `render`
   passes a `background` flag (hidden, unfocused, or a wake) to `announce`,
   which shows a notification through the worker registration for keys this
   tab has not seen.
3. When the tab is hidden, `armWake` reads `GET /work-events?limit=100` once and
   sets one timer for the earliest future moment an event enters its lead time,
   or a snooze ends, but never past the session's expiry. That list starts with
   events already under way, so it reads the most it can. If the list is cut off
   (`has_more`), the timer is set no later than the moment the first unlisted
   event could open (the last listed start minus the lead time), or 15 minutes
   from now if that moment has passed. When it fires, `poll(true)` makes one
   `/reminders` request and then arms the next wake. Reminder choices changed
   in another tab re-arm the wake.
4. The server authorizes every request as before. Browser state can only hide
   reminders.
5. `workspace_ui.py` serves the worker with `Content-Security-Policy:
   default-src 'none'`; the middleware adds `Cache-Control: no-store`.

## Why it is structured this way

- **Constant text.** Lock screens and OS notification history are outside
  FlowPilot's control and outlive sign-out, so the notification must say
  nothing a passer-by should not see.
- **A worker with no fetch handler.** Chromium shows page-created
  notifications only through a service worker registration, and a click needs
  a handler. Without a fetch handler or stored copies, the worker cannot see,
  serve or keep private responses, so it adds no data path.
- **One timed wake instead of polling.** Decision 0042 forbids polling hidden
  tabs, which would keep the free Railway app awake. A wake happens only when a
  reminder can newly appear: an event entering its lead time, a snooze
  ending, or local midnight, when tasks become due and heads-ups start. A tab
  opened or restored while hidden checks once, so reminders already due are
  announced. Each wake call carries a token, so two overlapping calls cannot
  leave a timer that a later change can no longer cancel.
- **Tolerating clock differences.** The wake time comes from the device
  clock, but the server decides what is due. If the device runs a little ahead,
  the wake can arrive before the server lists the event. For two minutes after
  an event's lead time opens, while it is still unannounced, the tab retries
  every 20 seconds.
- **No Web Push yet.** Push would need a scheduler that runs while the app
  sleeps. Railway's Free plan has no cron and stops idle services; the Hobby
  plan costs $5 a month. Push also sends endpoints and timing to Google,
  Mozilla, Apple or Microsoft. Decision 0047 records the options.
- **Browser-only choice.** Like the other reminder choices, it lives in
  `localStorage`, so export, erasure and audit are unchanged.

## Validation evidence

- `tests/test_reminder_notifications_browser.py` (14 Chromium tests):
  - the worker route's headers and a source check for no `fetch`, `push`,
    stored copies or `importScripts`;
  - opt-in registers the worker and stores `notify` with no titles; a new
    reminder while focused is shown but not announced; a new reminder while
    unfocused gives exactly one notification with the constant text and no
    synthetic title; turning it off stops further notifications;
  - a hidden tab makes no reminder request for 20 minutes, one when the event
    enters its lead time, and none after that wake;
  - a snooze ending in a hidden tab announces the reminder once;
  - a dismissed reminder never wakes the tab;
  - five events already under way do not stop the wake for a later event, and
    a cut-off event list wakes the tab after 15 minutes (both from the #107
    audit, finding F1, and both fail on the audited revision);
  - if the browser's permission was withdrawn, a click asks again and turns the
    stored choice off when refused, instead of saying "off" while the button
    looked off (finding F3);
  - from the second #107 audit, each failing on the audited revision 73f2547:
    a device clock 5 seconds ahead of the server still gets the notification
    (F1); a hidden tab wakes at local midnight for a task due tomorrow, and a
    tab opened hidden announces a task already due (F2); two overlapping wakes
    leave no timer after notifications are turned off in another tab (F3);
  - the tests run in a time zone where it is about midday, so the midnight
    wake cannot fall inside their fake-clock waits by chance;
  - Sign out unregisters the worker and removes the saved entry;
  - a refused permission keeps the toggle off, and a browser without
    notifications disables it, with in-app reminders still working.
- Headless Chromium denies notification permission whatever the context
  grants, so the tests present "granted" to the page and record
  `showNotification` calls. Test identity tokens last five minutes, so the
  tests extend the page's view of the session; the server still checks the
  real credential.
- Mutation checks: announcing while focused, polling a hidden tab after a wake,
  not re-announcing after a snooze, and putting the title in the body each fail
  a named test.
- The existing reminder, persistence, heads-up and accessibility tests pass
  unchanged.

## Limitations

- Nothing arrives while FlowPilot is closed. Most phones pause background tabs,
  and iOS offers notifications only to installed web apps, so this mostly
  helps desktop browsers.
- Browsers slow timers in hidden tabs, so a notification can arrive up to about
  a minute late.
- The browser permission prompt itself is not exercised by the automated
  tests, and Firefox and WebKit run only the smoke suite (FP-009).
- Each tab announces separately; the shared tag makes their notifications
  replace each other rather than stack, and a replacement does not alert again
  (`renotify: false`).
- A failed request during a hidden wake is retried every 5 minutes (for
  example while the free Railway app starts up), not immediately.
- A device clock more than two minutes ahead of the server can still miss an
  event's wake; the reminder then appears on the next wake or visible poll.
- An event added while the tab is hidden (from another device or by a
  collaborator) is noticed at the next wake: a later event's lead time, a
  snooze ending, or midnight.
- Chrome's Energy Saver can freeze a background tab, which delays its wake
  until the tab is shown.
- A session that simply expires leaves the worker registered and any
  notification open. Both carry only the constant text, and the next Sign out
  removes the worker.
- With more than 100 events in the next week, the cut-off rule can wake the
  tab every 15 minutes until the list fits.

## Next increment

Closed-app delivery needs the owner's Railway plan decision: Web Push with
VAPID keys and a Railway cron sender on the Hobby plan ($5 a month), or a
zero-cost external scheduler with best-effort timing.

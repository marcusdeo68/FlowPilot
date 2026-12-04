# Implementation 0089 — Remember reminder choices in this browser

Before 0089, in-app reminders ([0026](0026-in-app-reminders.md),
[0027](0027-reminder-settings.md), [0051](0051-individual-reminders.md),
[0052](0052-priority-reminders.md)) kept everything in the open tab's memory.
Reloading the page, opening a second tab, or signing in again turned reminders
off, reset the settings, and brought back every snoozed or dismissed reminder.
A second tab also showed reminders the first had already dealt with.

## Changed behavior

- These are saved per user and per workspace in this browser, and restored on
  reload, in a new tab, and at the next sign-in after a session expires:
  - **In-app reminders** on or off;
  - **Reminder settings**: what to remind about, due-task priority, event lead
    time and snooze length;
  - which reminders you snoozed (until the snooze ends) and dismissed.
- Open tabs of the same browser stay in step without a network request. If you
  dismiss or snooze in one tab, the reminder disappears in the others. Turning
  reminders on or off, or changing a setting, applies everywhere.
- **Sign out** and **Reset session** remove every saved reminder entry from
  this browser. A session that simply expires keeps them.
- If the browser refuses to save (storage is full, blocked, or unavailable),
  reminders still work on the page. The status says "Reminders work on this
  page, but this browser isn't saving your reminder choices."
- A line in Reminder settings says the choices are saved in this browser only,
  that reminders appear only while FlowPilot is open on screen, and that
  signing out removes them.
- No API, database, CSP, ID or accessible-name change.

## Example

Sam turns reminders on at work, dismisses "Pay rent" and snoozes "Team lunch"
for 15 minutes. Sam reloads the page: reminders are still on, "Pay rent" stays
hidden, and "Team lunch" returns when the snooze ends. In a second tab, the
same reminders were already hidden, without asking the server.

## Request and data path

Nothing new is sent to the server. `workspace-reminders.js` keeps one
`localStorage` entry per FlowPilot user, `flowpilot.reminders.v1.<user ID>`,
holding a map from workspace ID to:

- `enabled` (boolean) and `preferences` (the four setting values);
- `dismissed` (occurrence keys) and `snoozed` (occurrence key to end time);
- `touched` (when it was last written).

Occurrence keys are opaque: `task:<id>:<due date>` or `event:<id>:<start>`.
Titles, the sign-in subject, and tokens are never stored.

- **Reading.** The entry is untrusted input. `sanitize()` keeps only the known
  setting values (anything else becomes the default), keys of the right shape
  that still matter (a task key until the end of its due day, an event key until
  it starts), and snoozes that have not ended. It clamps a snooze to at most 30
  minutes from now. Entries larger than 32 KiB, malformed JSON, or the wrong
  types are ignored.
- **Writing.** Each change re-reads the entry and merges it with this tab's
  state: this tab's settings win, dismissals are combined, and for each snooze
  the later end wins. Then it writes. It keeps at most 20 workspaces, the most
  recently used, within 32 KiB.
- **Other tabs.** The browser's `storage` event fires in every other tab of the
  same origin. Each one re-reads its workspace's entry, applies it, and redraws
  or restarts polling as needed. A tab that comes back into view also re-reads
  before polling.
- **Forgetting.** `endSession()` calls `reminders.forget()` before clearing the
  page, which removes every `flowpilot.reminders.` key. A 403 or 404 from the
  reminders request removes that workspace's entry. When another tab signs out,
  this tab sees the entry removed, turns its reminders off, and stops saving for
  that session, so a stale page cannot write the entry back. If focus was on a
  reminder button that disappears, it moves to **In-app reminders**.

The server still decides which reminders exist. Saved state can only **hide**
reminders that the server has already authorized for this viewer.

## Why it is structured this way

- **Browser storage, not server tables** (decision 0042). An acknowledgement
  matters for at most a day. Storing it on the server would need a migration;
  a write path that read-only sessions may use; write-limit accounting;
  inclusion in export, leave, delete and retention; and an audit decision. Local
  state is per device, which the pilot can accept. If friends ask for sync
  across devices, revisit it.
- **No browser or OS notifications.** Android Chrome needs a service worker to
  show a notification, and iOS only allows them for an installed web app.
  Notifications would also put task titles on lock screens and into the OS
  notification history, which outlives sign-out. Delivery while FlowPilot is
  closed needs Web Push: keys, a push provider review, and a server that wakes
  up at reminder time, which Railway's free tier does not.
- **Polling only while visible**, as before. Hidden tabs do not keep the
  Railway app awake.

## Validation evidence

`tests/test_reminder_persistence_browser.py` (Chromium):

- Reminders stay on after a reload, with settings, dismissals and snoozes intact,
  and the snooze still ends on time. The stored entry has no titles, subject or
  token.
- Two tabs share dismissals and snoozes without a request, and share the on/off
  state and settings changes.
- An expired session keeps the saved choices; Sign out removes them.
- Signing out in another tab turns this tab's reminders off, moves focus to the
  toggle, and stops this page from writing the entry back.
- Malformed, hostile, oversized and over-full entries fall back to safe
  defaults with no page error, and a far-future snooze is clamped to 30 minutes.
- When the browser refuses to save, reminders still work and the status says
  so.

`test_reminder_settings_scope_lead_time_and_future_snoozes` used to assert
that a reload reset everything. It now asserts that the reload keeps the
choices, which is the intended change.

Builder runs: all 10 new cases pass with the change and fail on the earlier code. The other-tab case also fails if either its focus hand-off or its stop-saving rule is removed. The 16 reminder tests, plus the layout, dark-mode, phone, accessibility, Firefox/WebKit smoke and preview suites (26 tests), passed.

## Limitations

- Per device and per browser: dismissing on a phone does not affect a laptop.
- Clearing site data, private browsing, or Safari's storage eviction resets the
  choices.
- On a shared computer, the entry stays until someone signs out. It holds only
  IDs, dates and settings; the session cookie is the larger exposure.
- Reminders still appear only inside an open, visible FlowPilot page. There are
  no phone or desktop notifications, and nothing arrives while FlowPilot is
  closed, in a background tab, or on a locked phone.
- The reminder panel is not pinned; scroll up to see it.

## Next increment

Remind about tasks before their due day (0090): a heads-up a day or a week
ahead, kept separate from the due-day reminder.

Later: [0090](0090-advance-task-reminders.md) adds that heads-up and the
`:before` stored key.

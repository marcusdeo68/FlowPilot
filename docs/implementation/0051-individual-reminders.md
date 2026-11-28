# Act on one reminder or the whole group

Turn on **In-app reminders**. Each due task and upcoming event has its own
**Snooze** and **Dismiss** buttons. If a workshop is starting soon and the
agenda task can wait, snooze the agenda and leave the workshop visible.
Use **All displayed reminders** to apply the action to the remaining rows.
Both snooze controls use the duration selected in **Reminder settings**.

The existing authorized poll supplies occurrences. The browser identifies a
task occurrence by its ID and due date, and an event by its ID and start time.
The buttons update the workspace's in-memory snooze or dismissal records
and redraw the visible list immediately. A snoozed item can return on the
next successful poll after its snooze expires, if it is still eligible.
Renaming an item retains its suppression. Rescheduling it creates a new
occurrence.

When a focused row disappears, the same action on the next row receives
focus, or on the preceding row if the removed row was last. Removing the
last row returns focus to the reminder toggle. A changed poll preserves
focus on a surviving occurrence.

The Chromium regression exercises a configured fifteen-minute snooze,
independent dismissals, focus after a changed poll, and the return of a
snoozed item after a successful refresh. The existing grouped, session,
workspace-switching, and reminder expiry tests cover the shared polling path.

The [open-tab and session limits](0026-in-app-reminders.md) and
[workspace-specific preferences](0027-reminder-settings.md) still apply.
The [tracker](../STATUS.md) records verification. The next hosted milestone
is verification in the dedicated Railway staging environment.

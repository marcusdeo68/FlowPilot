# Prioritize due-task reminders

In **Reminder settings**, choose **High priority only** under **Due task
priority**. For example, if seven tasks are due today and just one is High,
the popup can show that task alongside an upcoming event. **All priorities**
is the default. Selecting **Upcoming events** disables the priority control
and keeps its choice for when you include tasks again.

When task reminders are included, the browser sends `task_priority=high` on
the existing authorized reminder read. PostgreSQL selects unfinished tasks
due on the browser's local date and applies priority and visibility before
ordering and limiting the results. This lets an eligible High task appear
even when five older, lower-priority tasks share its deadline. Event lead
time and the event limit apply independently.

Changing priority clears the previous popup and starts a fresh poll when
reminders are enabled. An older response cannot restore the previous list.
The preference lasts for the workspace in this signed-in tab. Existing
snoozes and dismissals continue to apply to the same occurrences.

PostgreSQL and Chromium regressions exercise the filter and settings through
their normal entry points. See [verification status](../STATUS.md) and
[individual reminder actions](0051-individual-reminders.md). Delivery outside
an open workspace and live Railway verification remain separate milestones.

# 0110c Shorter task entry

New task shows title, description, due date and the save controls. Project,
priority and repeat options share one disclosure. Editing a saved task opens
those options, as does adding a task with a preselected project or non-default
priority. That makes inherited settings visible before the user saves.

## How the editor works

The browser uses the existing task controls in the same form. A native
disclosure controls visibility. Closing it preserves values for the existing
create and edit requests. A text summary shows non-default choices. For
example, a high-priority workshop task that repeats every two weeks shows
the project name, High priority and Repeats every 2 weeks before submission.
The list and editor share the same recurrence formatter.

The browser opens the disclosure when a field fails native validation.
The submit handler also reveals invalid repeat intervals. Cancel and save
reset the summary so it cannot carry over into a later draft. The server
keeps its existing validation and permission checks.

## Verification and limits

The local Chromium preview exercised a new task, a weekly repeat interval of
two, and the closed summary at phone width. Regression coverage in
`tests/test_task_recurrence_browser.py` checks keyboard activation, invalid
interval recovery, saving with the options closed, and a fresh draft.

The compact layout applies to task entry. Event editing still includes
time-zone and schedule controls. Review the event form separately before
changing how those values are presented.

The independent PostgreSQL and Chromium run passed 1,372 tests before
the last regression was collected. The separate five-case recurrence
run included it and passed. WebKit passed both smoke tests. Firefox
crashed before navigation, Docker was unavailable and the branch had
no hosted CI result.

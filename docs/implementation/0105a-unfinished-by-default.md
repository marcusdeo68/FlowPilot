# Implementation 0105a — Unfinished by default, and no silent disappearing tasks

After two weeks of daily use, **Work items** filled up with completed copies of
repeating tasks and old canceled items, because the list started on **Any
status**. The owner chose to default the list to **Unfinished**. Separately, a
task created from **Today** without a due date vanished: the page said "Task
created." but Today lists only tasks due by today (FP-075, found by the
2026-12-09 pilot-readiness review).

## Changed behavior

- **Task status** starts on **Unfinished** whenever Work items loads, the
  workspace changes, or a person signs in again. That default lists open,
  active and blocked tasks **and scheduled events** (and any commitment not
  yet completed or canceled). Completed and canceled
  tasks and canceled events appear under **Any status**; **Completed** and
  **Canceled** list those tasks.
- The previous tasks-only filter is still offered as **Unfinished tasks only**.
- **New event** stays available under the default.
- Finishing a one-off task or canceling an event in the default list says where
  it went. (Under a status a person chose themselves, the row leaves as before.) For example, "Task
  status updated. To see it, choose Any status or Completed in Task status." or
  "Event canceled. To see it, choose Any status in Task status." **Undo
  completion** still brings a task back.
- An empty default list in a workspace that has only finished work says "No
  unfinished work. Choose Any status in Task status to see completed and
  canceled items." A new, empty workspace still says "No work items yet."
- **New task** opened from Today is due today, so it appears where it was
  created. A task saved outside the list on screen says why and where to find
  it: no due date or a future date on Today, no date or an earlier date in Due
  tasks, or a status, priority, project, visibility or search mismatch in the
  other Work views.

## Request and data path

1. `workspace.html` lists `unfinished_work` first and selected.
   `resetWorkFilters` and `openWorkItems` use `DEFAULT_TASK_STATUS`.
2. `loadWork` sends `task_status=unfinished_work` to `work-page`, its search
   route, or the sorted routes.
3. `_page_filters` in `work_service.py` adds fixed SQL, `AND status NOT IN
   ('completed', 'canceled')`, with no `kind` condition. `TaskStatusFilter` in
   `work.py` accepts the new value, so every route validates it and any other
   value is still a 422. The cursor fingerprint already includes the filter.
4. When the default list comes back empty, `explainEmptyDefault` asks for one
   row of the unfiltered list (`limit=1`) to choose between the two empty
   messages. It is ignored if a newer list load started.
5. After a status change, `statusShown(status, filter)` decides whether the
   row stays in place or the list reloads with the hint. After a save,
   `outsideList(saved)` compares the returned task with the current view.

Authorization is unchanged: the filter narrows rows the member could already
read.

## Why it is structured this way

- **A new value, not a new meaning.** `task_status=unfinished` is documented as
  tasks only and has tests. Changing it would break that contract.
- **On the server, not in the browser.** Work pages are cut with keyset
  cursors. Hiding rows after they arrive would leave short or empty pages and
  break **Load more**.
- **Canceled events are hidden too.** One rule, "not completed and not
  canceled", reads correctly as **Unfinished** for every kind of work.
- **Today pre-fills today.** Today's purpose is "due by today", so that is the
  only date that keeps the new task in view. A person can still clear it.

## Example

A friend completes "Synthetic laundry" in Work items. The row leaves the list
and the page says "Task status updated. To see it, choose Any status or
Completed in Task status." **Undo completion** is focused. Later, on Today,
they choose **New task**; the due date is already today's date.

## Validation evidence

- `tests/test_work_sorting.py::test_unfinished_work_filter_keeps_events_and_drops_finished`
  (PostgreSQL): the new filter on `work-page` with keyset paging, search,
  visibility and priority; private work stays hidden from another member; both
  sorted routes match `unfinished`; a cursor from `unfinished` is 422 under
  `unfinished_work`; an unknown value is 422; an outsider gets 403.
  `test_unfinished_work_keeps_open_commitments` (added after the #109 audit)
  shows a commitment is listed and a completed task is not.
- `tests/test_unfinished_default_browser.py` (Chromium):
  - the default lists the open task and scheduled event and sends
    `task_status=unfinished_work`; Any status and Completed show the rest;
  - completing a task and canceling an event in the default list show the hints,
    and Undo restores the task;
  - an empty default list explains itself, and **Canceled** reaches
    **Delete permanently…**;
  - Today's **New task** is pre-filled with the local date; an undated or
    future task is explained;
  - a High priority filter and the Due tasks view explain a hidden new task;
  - from the #109 audit, both failing on the audited revision 756eec9: a
    sorted, empty default list says "No tasks yet." in a new workspace and
    points to **Any status** once only finished tasks exist; and a probe that
    fails with 503 says only "No unfinished work.", claiming nothing about
    finished work. A probe refused with 403 or 404 goes through the usual
    denied-workspace handling.
- Existing browser tests that relied on **Any status** now select it (or
  **Canceled**) explicitly, with every assertion kept: the deletion helper
  `setup_work`, the reopen helper `seeded(..., any_status=True)`, and
  `test_read_only_member_sees_no_delete`, which would otherwise pass without
  testing anything. Three `tests/test_login_browser.py` tests (due tasks, the
  event lifecycle, and private sources) and
  `tests/test_task_recurrence_browser.py` select **Any status** before looking
  for finished work. The exact-query assertions in
  `tests/test_work_sorting_browser.py` and the routed list URLs in
  `tests/test_status_failure_focus_browser.py` now include
  `task_status=unfinished_work`. One assertion records an intended change:
  switching workspace, and **Go to work list** from the inbox, now set **Task
  status** to `unfinished_work`, not `""`.

## Limitations

- Under an explicit filter that still matches after a status change (for
  example **Unfinished tasks only**, then **Start**), the row is updated in
  place instead of reloading the list. Only an item that leaves the list
  triggers a reload.

- Past events that are still scheduled stay in the default list. Hiding them
  would need the viewer's time zone in the query.
- On the sorted routes the new value returns the same rows as `unfinished`,
  because those routes list tasks only.
- The search hint compares titles in lower case in the browser. That can differ
  from PostgreSQL `lower()` for some scripts; it only changes the hint text.
- `status NOT IN` has no new index; that is fine at pilot scale.

## Next increment

0105b remembers the last workspace, view and filters in this browser.

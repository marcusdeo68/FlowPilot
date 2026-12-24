# 0142 - Complete a task in one click

The circle beside a task now completes it with one press, and **Undo completion** appears
beside a message that names the task. The owner approved this on 2026-12-22.

| Task is | The circle | Its name for screen readers |
|---|---|---|
| open or active | completes it | "Complete task: Water the plants" |
| blocked | resumes it (active) | "Resume: Water the plants" |
| completed or canceled | is a mark, not a button | none |

- Pressing the circle never opens the details panel. **Start task** is still there, under
  **More actions**, because Active still says what someone is working on. An open task has
  **Complete task** there too.
- The message is "Completed: Water the plants", then the next date for a repeating task, or
  where the task went when the default list hides it (0105a).
- The completed strip **stays in its place**, struck through with a tick on a green holder,
  until the person pauses for about three seconds. Then the list reloads and closes the gap. So
  several tasks can be ticked off in a row without the completed ones moving the rest. A late strip on Today slides back into line at once, because it is no longer late.
- The message and Undo float over the foot of the board, in the colors of the rail. They move
  no strip, and stay clear of the rail and the details panel.
- **Undo completion** reopens the last completed task, also after its row has left the list. As
  in [0066](0066-reopen-finished-tasks.md) it returns to **open**, even if it was active: the
  earlier status is in the history, not on the task, and one press on **Start task** restores
  it. The Help page says so.
- **Other things can still move rows**: reminders, a new task, a filter, Undo. A mouse or finger
  press on a circle that has not stood still for half a second does nothing. See "What a press
  means" below.
- After a completion, focus goes to Undo. After Undo, or after resuming on the circle, it
  goes to that row's circle if the row stayed in place, and to the row's title if the list was
  reloaded.

## Example

Sam has six tasks due today and ticks the first four from top to bottom, one every 0.6 s. Each
row is struck through where it stands, so the fourth press lands on the fourth task. The
message says "Completed: Call Dana". Three seconds later the four rows leave together; Undo still
reopens "Call Dana". Each task's history has one new event, `status_changed` from `open` to
`completed`.

## Request and data path

1. **Rule** (`work.py`). `TASK_TRANSITIONS["open"]` gains `"completed"`. That is the whole
   server change. The page reads the same table.
2. **Change** (`WorkService.change_status`, unchanged). Role, visibility, the row lock, the
   version check, the audit event, the next occurrence and the detach on reopen never looked at
   "active", so they apply as they did. The event records the real earlier status; no active
   step is invented.
3. **Press** (`pressCircle` in `workspace.js`). The circle sends the transition and marks only
   itself as saving. The other circles keep working, so several requests can run at once; `held`
   counts them. Everything else that changes work waits, as before.
4. **Answer** (`holdRow`, `finishCircles`). The returned task replaces its own row in place,
   with the same height and columns (`data-held`), so a long title cannot push the rows below.
   When the last request has its answer, the page shows the message and Undo for the last press.
5. **Pause** (`holdStill`, `closeGaps`). After 3 s without a change the list asks for its rows
   again, or only regroups if no row has to leave. The old rows stay on screen and keep working
   until the answer is here. A press meanwhile drops that answer, and the list asks again
   after the next pause. An open details panel, editor or delete confirmation postpones it.
   The Reminders panel, which is above the list, does not refresh while rows are held.
6. **Any other reload of the same list** also keeps the old rows until the answer, but they do
   nothing, because they show what was before the change. A refused or failed reload clears
   them. A filter, view or workspace change and sign-out clear them at once.

## What a press means

**A mouse or finger completes a task only if that task's circle has been under the same point
for the last half second.** Otherwise the press does nothing, and opens nothing.

The page does not list what can move a row. Every 100 ms, and at each press, it notes the task
ID and box of every circle in the list (`look`). A press goes back through those notes for half
a second before the button or finger went down (`wasSettled`). If any of them has another task,
or nothing, at that point, the press is ignored. So it holds for reminders, messages, fonts, a
resized window and causes nobody thought of.

- **A row that did not move** keeps its place in the notes by task ID, also when a reload draws
  it again. So its circle works at once.
- **Scrolling by the person is not movement.** Wheel, touch, scroll keys and the scroll bar are
  taken out of the positions. Scrolling the browser does by itself, because the page got
  shorter, counts as movement.
- **The message and the search dialog** can lie over a circle. A point they covered during that
  half second does not count as the circle's.
- **A title that slides to where a circle just was** ignores the press too.
- **Keyboard and assistive technology** act on the focused control and are not checked. After a
  reload the page returns focus to a circle only if the same task's circle had it and still does
  the same thing. Otherwise focus goes to the title.
- **Cost:** a look reads only the rows within a screen of the visible part. With 200 rows on a
  phone-sized page it took about 0.2 ms, and 4 ms with the processor slowed six times. The notes
  cover about 1.5 s and stop while the page is hidden or the list is empty.

## What a second press does

| Second press | Result |
|---|---|
| on the completed row's circle | nothing: it is a mark now, not a button |
| on the title of a strip that slid back under the mouse, within 500 ms | ignored |
| on another circle | completes that task, also while the first one saves |
| on the same task's circle or its Undo within 500 ms, or in one double click | ignored |
| a mouse or finger on a circle that came to that place within the last 500 ms | ignored; it was aimed at what stood there before |
| Enter held down on a circle or Undo | counts once |
| on any other control | always counts, also while a completion saves |

## Refused and uncertain answers

A 409, a failure or a lost answer gives the 0096 message, locks the rows and puts focus on
**Retry work list**. Rows completed in the same run stay shown as completed, but
Undo is not offered for them: use **Reopen task** instead. A 403 or 404 clears the list, as
before. If the reload after the pause fails, the page keeps the "Completed" message, says the
list could not be loaded and offers Retry; Undo goes, as after any failed reload (0066).

## Why it is structured this way

- **Blocked to completed stays refused.** Blocked means something is in the way. The
  **Blocked tasks** view and the history rely on that word, the commitment rules
  (`domain.py`) also require unblocking first, and no other place offered the move. It costs
  one more press, on the same circle, and the history then shows when the task was unblocked.
- **Hold the list still instead of guessing what a press meant.** The first version reloaded at
  once and ignored presses in the same place for half a second. The audit showed both faults:
  someone ticking down a list at a normal pace completed the wrong task, because the next circle
  had moved up, and Enter on **Sign out** was dropped, because keyboard presses have no place.
  With the rows still, the common case needs no guard at all.
- **Check the place, not the cause.** Holding rows still covers only the completions. The next
  audit found reminders, Undo and **New task** moving rows under a press. Guarding each of
  them would leave the next one open. A look at the positions covers all of them in one place.
  An observer for layout shifts would be cheaper, but exists only in Chromium.
- **A mark, not a "reopen" circle, on the held row.** A second click there is most likely a
  double click. Undo is the one clear way back.
- **Same height, fixed in pixels.** The word "Completed" takes room that "Open" does not (0135
  hides it), and a struck title is lighter. Either can add or remove a line. The word stays for
  screen readers, and is shown again if the row is still listed after the pause.
- **The message floats.** In the page flow it would push every row down on the first press.
- **No timer on Undo.** It stays until the list reloads for another reason, as in 0066.

## What assumed that a completed task had been active

Every use of a task status, the audit table and the migrations were searched.

| Place | Finding |
|---|---|
| Due, Today, week, reminders, AI duplicate check, checklists | use `UNFINISHED_TASK_STATUSES`; no change |
| Recurrence and reopening | look only at the target status and the rule; no change |
| History and export | show the stored `from_status`; "open to completed" is a new pair of old values |
| Database | the checks limit values, not their order, and no trigger reads a status order; no migration |
| AI quality report and evaluation | never read task statuses |
| Legacy local API and its dashboard | separate commitment rules, unchanged; commitments still complete only from active |
| Demo pictures (`docs/demo`) | the circle looks the same at rest |

## Validation evidence

- `tests/test_one_click_complete.py` (PostgreSQL): the whole move table; one version and one
  history event; stale and repeated requests; observer, read-only, outsider, wrong workspace
  and another member's private task; blocked refused, then resumed and completed; lists,
  reminders and checklists; a repeating task, its undo and the series after it; a completion
  racing a completion, a start and a cancel.
- `tests/test_one_click_complete_browser.py` (Chromium): the circle for each status, the
  message, Undo, focus and the closed panel; pressing the first-drawn places of four tasks every
  300, 600 and 800 ms with 0, 100 and 250 ms of delay; rows and message that move nothing until
  the pause; filter, grouping, **Load more**, Week, workspace switch and sign-out while rows are
  held; second clicks after 0 to 900 ms; Undo and a blocked circle clicked twice; Enter, a held
  Enter and Space; taps at 360 px with the longest title and axe; a repeating task undone in
  place; one refusal among several presses; 403, 404, 409, 503, a lost answer and a failed
  reload; no circle for observers.
- Four presses while none has its answer yet complete those four tasks.
- Sixteen strips with one- and two-line titles, four of them late, keep their edges to the pixel
  at 1440, 768 and 390 px while all are ticked off, and a double click on a late strip opens
  nothing. The message is checked in all four palettes, light and dark, with axe, 44 px targets
  and forced colors, and against the rail and the details panel.
- `tests/test_circle_aim_browser.py` (Chromium): ten movers at 1440 and 390 px (reminders
  appearing and shrinking, Undo after the row left, completing in the details, a new task,
  delete, a filter, the invitation notice, padding no code knows of, and a page that gets
  shorter). Each presses the old places 60 ms after the move and checks that no neighbor was
  completed, then that a settled circle works. Also one press every 2.0 to 2.6 s, touch,
  scrolling, a press during a reload, refused reloads, and the message said once.
- The pace, stay-in-place and sign-out tests fail on the first version (5454f8e). With
  each part of the hold and the guard removed in a scratch copy, at least one test fails.

## Limitations

- Undo does not restore **active**, and covers only the last completion on the page.
- For half a second after rows appear or move, up to 0.6 s with the 100 ms steps, a mouse or
  finger press on a circle is ignored without a message; press again.
- Someone who ticks one task every 3 to 4 s can meet the reload just as they press. Then the
  press is ignored, not applied to another task.
- After a middle-click autoscroll, the first half second also counts as movement.
- The floating message covers the rows at the bottom of the window until the list is reloaded
  for another reason. The page can be scrolled past it. A press on its text does nothing.
- The reload starts from the first page, as before, so a list that was extended with **Load
  more** is short again after a completion.
- While a details panel is open, completed rows stay until it is closed.
- A double click on **Start task** in the details can still complete the task, because
  **Complete task** takes its place. That was so before this change.
- Not checked with a real screen reader, in Safari or Firefox, or on a real phone.

## Next

**Cancel task** could use the same named message with Undo.

This branch contains the strip board look ([0135](0135-strip-board.md)). Its hover arrow for "start"
now shows on blocked tasks only; an open task's circle shows the tick, because it completes.

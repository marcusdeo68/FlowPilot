# Implementation 0105b — Reopen where you left off

Every reload, phone pull-to-refresh or new sign-in used to open the
alphabetically first workspace on **Work items**, **All work** and the default
filters. A friend with "Book club" and "My workspace" landed in Book club every
day and had to navigate back. This increment remembers the last place in this
browser.

## Changed behavior

- Reloading, opening a new tab, or signing in again opens the last workspace
  used, on its last view (**Today**, **Work items**, **Private inbox** or
  **Notes**), with the last **Work view**, **Task status**, **Priority filter**
  and **Sort by** choices.
- **Workspace access**, **Your data** and an opened saved task are never where
  FlowPilot reopens; it keeps the last ordinary place instead.
- Not remembered: the search text, Due tasks' from-date, the project filter, and
  the Schedule's Week layout.
- **Sign out** and **Reset session** forget the place. A session that simply
  expires keeps it, as reminder choices do (decision 0042).
- If the stored workspace is no longer listed (left, deleted, removed), or any
  stored value is unexpected, FlowPilot opens on its usual defaults.

## Request and data path

1. `workspace-place.js` (new, served at `/api/v2/workspace-place.js`) keeps
   one `localStorage` entry, `flowpilot.place.v1.<user ID>`, of at most 1 KiB:
   `{"workspace": "<uuid>", "view": "work", "work": {"view": "all", "status":
   "unfinished_work", "priority": "", "sort": ""}}`.
2. `start()` calls `loadWorkspaces(undefined, undefined, true)`. After
   `GET /workspaces` and `GET /me`, `place.read(ownId)` parses the entry as
   untrusted. The workspace is used only if it is in the list just returned, so
   a stored ID never causes a request. `restorePlace` applies each value only
   if it is an option the page offers.
3. `rememberPlace()` saves after the workspace list settles, after each view
   load, and at the start of each Work list load. It writes nothing while the
   workspace list is busy.
4. `endSession()` calls `place.forget()` next to `reminders.forget()`. A
   `storage` event that removes the entry (sign-out in another tab) stops this
   page writing it until its next sign-in.

No API, migration or server data changes. Every request is still authorized on
the server; the entry only chooses which already-listed workspace and options
to show.

## Why it is structured this way

- **Browser storage, like reminder choices (0089).** A server-side preference
  would need a migration, export and erasure work for a convenience. The entry
  holds no titles, so it reveals little on a shared computer, and Sign out
  removes it.
- **Keyed by the user ID.** A second person signing in on the same browser does
  not inherit the first person's place.
- **Separate from reminder storage.** Each module validates and forgets its
  own entry, so a fault in one cannot corrupt the other.
- **No project filter.** Project IDs belong to one workspace and load
  separately; restoring them would add a request before the first list.

## Example

A friend uses **Zulu synthetic** on **Today**, then closes the tab. The next
morning FlowPilot opens on Zulu synthetic's **Today**, even though **Alpha
synthetic** comes first alphabetically.

## Validation evidence

`tests/test_daily_home_browser.py` (Chromium, 11 tests):

- added after the #117 audit (finding F2), failing on the audited revision:
  if loading the person's profile fails, nothing is read or written, and
  **Refresh workspaces** then reopens the saved place instead of overwriting
  it with the first workspace. Picking a workspace before that cancels the
  pending reopen, and since [0136](0136-reopen-precedence.md) so does any
  other explicit choice (FP-078);
- `tests/test_login_browser.py::test_workspace_browser_event_lifecycle_in_work_and_today`
  now asserts that signing in again reopens Today with the Events work view,
  then chooses **Work items** and **All work** before its existing checks
  (finding F1: the test had assumed every sign-in starts on Work items);

- a reload reopens the last workspace (not the alphabetically first), Today,
  and the Work items status, priority and sort, and the first list request
  carries them; a second tab opens on the same place; the entry holds exactly
  the workspace ID and option values, keyed by a user UUID, with no titles;
- Workspace access and Your data are never where FlowPilot reopens;
- six tampered or stale entries (malformed, oversized, a hostile ID, forbidden
  views, bad values, an unlisted workspace) fall back to the defaults with no
  page error and no request for the stored ID;
- Sign out removes the entry, and a tab signed out elsewhere does not write it
  back;
- with `setItem` throwing, FlowPilot still works.

## Limitations

- Workspaces beyond the first 100 listed are never reopened.
- Tabs do not follow each other live; the place applies on the next load.
- On a shared computer the stored IDs stay until someone signs out.

## Next increment

First-run guidance: actionable empty states, a Help page and a friend welcome
message.

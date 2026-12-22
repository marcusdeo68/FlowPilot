# 0110 Workspace visual pass

The workspace uses an evergreen header and primary buttons, a pale mint page, and lavender grouping surfaces. The navigation sits between the workspace picker and creation form, so returning users encounter their daily views earlier in the reading and tab order. On phones, the picker and refresh button share a row after onboarding. On wider phones, the name field and Create workspace button also share a row. Today shows events and pending reviews side by side from 48 rem. Narrow screens keep them in reading order in a single column.

## Request and data path

The existing workspace HTML and CSS deliver the layout. Browser code still selects the panel, loads its records through the existing API, and applies the same loading and empty states. CSS reads the selected navigation button's `aria-pressed` state to highlight Today. The layout needs no duplicate state, new requests, or inline styles.

A workspace with a task due today, an upcoming planning session, and a pending inbox review shows the task first. On a wide screen, the event and inbox summaries sit beside each other below that task, with their existing links to the full views.

The first-run chooser scrolls with its single-column page. Sticky positioning applies after views appear in the desktop sidebar. This fixes FP-081, where the first-run chooser could cover invitation controls on a tall desktop once the user scrolled.

Keep the alternate themes in the same color tokens so changes can be checked against explicit contrast pairs. The responsive grid is applied to the section wrapper, which preserves the DOM order of the underlying controls at every width. See [the design foundation](0109a-design-foundation.md) and [work cards](0109b-work-cards.md) for the inherited components.

Linear's redesign informed the quieter navigation. Todoist's Today view reinforced the decision to put work due today first, followed by FlowPilot's event and review summaries. See [Linear's redesign notes](https://linear.app/now/how-we-redesigned-the-linear-ui) and [Todoist's Today guide](https://www.todoist.com/help/todoist/get-started/plan-your-day-with-the-today-view-UVUXaiSs).

## Verification and next increment

The independent full suite passed 1,370 tests with real PostgreSQL and Chromium, with zero failures or skips. The run began on the uncommitted `0110-mint-workspace` candidate at `75fea78` while the final refinements were underway. The auditor reran 33 relevant app-shell, workspace layout, and palette checks on the final candidate. All passed. Both WebKit smoke cases passed on that candidate. Ruff, formatting, Pyright, the edge tests, JavaScript syntax checks, and the Python package build also passed. The built wheel's workspace HTML and CSS match the audited files byte for byte.

A seeded Chromium preview passed with a synthetic workspace. An independent browser review passed three walkthroughs covering 320, 360, and 390 px widths. It checked keyboard view activation and task editing, reminder dismissal, editing an inbox proposal before acceptance, opening the accepted private task, and submitting feedback. Long workspace names fit at 320 and 360 px. Firefox failed at startup on this Windows runner, including with a blank page. Docker image smoke was unavailable. The uncommitted candidate has no CI result.

This first pass covers the signed-in workspace shell and Today layout. On a short 320 × 568 viewport, users still scroll past workspace controls to reach Today. Consider a disclosure for workspace management after onboarding. Use participant feedback to prioritize that change, empty states, and improvements to the Work items filters.

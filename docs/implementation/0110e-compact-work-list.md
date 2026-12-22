# 0110e Compact work list and sidebar settings

A work row initially shows its kind, title and current status. Important
dates, priorities, sharing and progress remain visible. Select the row
to read the description, project and other details. More actions groups
the available controls and puts destructive choices last.

For example, open Confirm workshop agenda and choose More actions to
start the task. Collapsing the row also closes the action dropdown.
Closing a row dismisses an unanswered deletion prompt. It never cancels
a request that has already been sent.
The native details and summary elements support Enter and Space. If
an editor or sharing review closes after its opener has been hidden,
focus returns to the outermost closed control. A status change that
restores focus opens the updated row and its actions first.

## Data path

The existing work response feeds renderItem. The task, event, evidence
and checklist controls retain their original handlers. The dropdown
does not grant access. Server-side permissions, confirmation and version
checks still apply. Checklist updates refresh the facts in place.
Opening the row makes no request. Refetching the list resets expansion.

Settings lives beneath the workspace navigation. The reminders popup
remains independent of the sidebar. Open Settings for the in-app toggle
and Reminder settings for timing and notifications. The existing browser
storage and sign-out rules still apply.

## Appearance and verification

The backdrop uses decorative SVG paths and local palette tokens.
The rose and peach layers are static to avoid distracting movement,
and disappear in forced colors. The list responds to hover and focus.
Closed titles use at most three lines. Expanding shows the full title
across the phone width, while keeping the same text in the accessibility
tree. The mobile layout wraps long labels and preserves touch target sizes.

Synthetic screenshots cover desktop, phone, dark mode and both levels of
disclosure. Check keyboard focus after closing either level during review,
including interrupted writes. The settings review passed 29 reminder cases
and four focused layout and focus cases. An independent rerun of 30 cases
passed, including the delayed delete refusal, long phone titles and theme
switching. The clean full suite passed 1,377 cases with PostgreSQL and
Chromium. Both WebKit smoke tests passed. Firefox crashed before navigation
and Docker was unavailable. The package build passed and its 21 web assets
match the source. There is no hosted CI result for this local revision.

The web assets combined with 39e1536 passed all 16 synthetic Gmail,
Calendar and email suggestion browser cases in an isolated checkout.
The merge keeps the pending suggestion's review badge text and color
in sync. The next review should check how quickly people find the
checklist and reminder controls.

# 0110d Sand and dark jade workspace

Today and Work items use a warm canvas with a darker header, a single
toolbar and a separate line for task information. On phones, the work
view selector sits beside the heading. The workspace selector retains
its accessible label. Native details controls work with mouse, touch and
keyboard. Hover warms the card, keyboard focus outlines it and pressing a
button provides immediate feedback. Reduced motion disables transitions
and the small press movement.

## What stays visible

For example, a high priority task due today previously showed both the
date and Due today. Today now shows the status, High priority and Due
today. Open Task details for project, recurrence, low priority or private
visibility when present. A shared item always shows Shared with workspace.
When there is nothing extra to show, the kind replaces the disclosure.
Checklist counts and event times remain visible.

The existing work response feeds renderItem in workspace.js. It separates
primary and secondary facts, writes plain text and reuses the disclosure
when checklist progress changes. No request, authorization or storage
change is involved. The work list retains absolute dates. Relative dates
use the existing Today view's local day.

Project names include a Project prefix. A project named Private can
therefore appear next to a real Private label without duplicating it.

## Checks and limits

A synthetic Chromium walkthrough exercised mouse and keyboard toggling
at 320, 390 and 1360 pixels. The initial draft moved the toggle on open
(FP-0110D-01). Its new flex row keeps the target in place. Regression
tests cover duplicate dates, checklist updates, long names, phone widths,
contrast and reduced motion. Screenshots show synthetic data only.

Nine focused Chromium checks passed after the project-name fix, including
the duplicate name, sharing recovery and the phone checks. An isolated
merge of web assets with fb208c4 also passed eight synthetic Gmail tests.
These checks did not connect a live account.

Refreshing the list recreates the cards and resets expansion. Check
whether users also want a compact event editor in the next review.

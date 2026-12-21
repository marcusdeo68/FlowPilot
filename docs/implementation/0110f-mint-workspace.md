# 0110f Mint workspace and quick filters

A soft mint header and a horizontal workspace bar replace the two-column
desktop navigation. The phone header contains one Menu button. It opens the
workspace picker, navigation, invitations, settings and account actions.
Selecting a view collapses the phone menu and moves focus to the destination.
Escape closes the menu and returns focus to its button.

Invitations sit in a separate disclosure in the workspace bar. The first-run
screen still offers it before a workspace exists. A pending invitation notice
opens the disclosure before focusing its heading. On desktop the panel
opens below the navigation and closes when focus moves to the work area.
Escape returns focus to the Invitations control. Account registration,
invitation acceptance and membership continue through the same server paths.

## Work list

A closed row shows the title and chevron. Opening it reveals status, dates,
priority and other details before More actions. The filter disclosure shares
the toolbar and expands the filter form on demand.

Due soon shows unfinished tasks due from today through the next six local
calendar dates. It uses the existing ordered due endpoint and looks one row
ahead to decide whether to offer another page. High priority uses the existing
priority and unfinished-task query. The two quick filters are mutually
exclusive, and turning one off restores the advanced filter selections.
These controls do not alter the authorization or mutation path.

For example, an unfinished task due three dates from today appears in Due soon,
while an overdue task appears in Today. A long title uses up to three lines
when closed and expands in full on selection.

## Verification and next review

An independent 320 px Chromium walkthrough passed with keyboard and mouse.
All 28 focused browser checks passed, including the two quick filters,
mobile layouts and keyboard navigation. Three reminder focus checks passed,
including dismissal while Menu is closed. Both WebKit smoke cases passed.
Firefox crashed before navigation. The build passed and all packaged web
assets match the checkout. The full Chromium and PostgreSQL run passed
all 1,380 collected cases. The extra closed-menu reminder case was added
after collection and passed independently. Docker and hosted CI remain
unverified.

The isolated integration with dfbea44 passed all 17 synthetic Gmail,
Calendar and email suggestion browser checks. The integration tests open
Menu to reach Private inbox and wait for workspace controls after OAuth.

In the next design review, check whether people find the icon-only filter
and prefer the phone menu to stay open while they use Settings or Invitations.

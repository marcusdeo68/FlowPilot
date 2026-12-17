# 0110b A quieter workspace

The workspace uses light sage for grouping, jade for primary actions, and warm white for the page. A project form and four filter menus used to compete with the list as soon as Work items opened. The default view now shows the chosen workspace, the work view, and task or event creation. More specific controls appear when requested.

## Interaction and state

The workspace picker switches among existing workspaces. New workspace opens a separate form and focuses its name field. Cancel clears an unfinished name. The first-run form stays open when the workspace list is empty or failed to load. A successful creation closes the form and leaves its status in a live region. On phones, choosing Today or Work items moves focus and scrolls to the work heading.

Filters & search uses a native HTML disclosure. A summary reads the selected options and submitted query using text content, so a project name or query stays plain text. The existing list loader still sends the current filters and the server still checks access. For example, choosing High in Priority filter and closing the section leaves High priority visible beside the current task status. The open state of a disclosure has no effect on which records match.

New project reveals its form. More actions groups cancellation and sharing on the relevant card. Original controls, server authorization, version checks, sharing review, and cancellation confirmation continue to determine what can happen. Native disclosures handle keyboard activation. Focus recovery can use the summary when a card has no visible action button.

The [Notion workspace switcher](https://www.notion.com/help/intro-to-workspaces) informed the placement of workspace actions. [Linear's filter menu](https://linear.app/docs/filters) informed the separation of applied criteria from the controls that edit them.

## Verification and next steps

The synthetic Chromium preview exercises the default view, a high priority filter, and workspace creation. Independent walkthroughs passed at 320, 390 and 1360 px, including keyboard activation, cancellation, switching, filtering, editing and saving. Five synthetic Gmail tests also passed in a scratch copy combining the frontend with backend revision `ab9d92a`.

The independent audit found that closing a sharing review could leave keyboard focus on the page body if the user collapsed More actions first (FP-082). The fix restores focus to the disclosure summary when the opener is hidden. The regression test and both uncertain-write recovery cases passed. The palette tests check contrast in both color schemes.

The independent suite passed 1,372 tests before the final refresh correction (FP-083). Six setup cases then passed, including the case where a workspace first appears after a refresh. An untouched suggested name now clears automatically while user input remains a draft.

Very short screens still require scrolling on first load. The next design review should check whether people find secondary actions easily and whether task editing would benefit from optional fields grouped by purpose.

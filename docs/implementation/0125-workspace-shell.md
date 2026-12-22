# 0125 Workspace navigation and work list

The signed-in workspace now keeps navigation and account controls in a rail.
The toolbar identifies the current workspace and view. On phones the Menu
button reveals the same controls. Personal preferences sit above workspace
administration in Settings. Your data keeps destructive operations separate.

## Design choices

[Linear's view options](https://linear.app/docs/display-options) informed the
grouping controls. [Notion's workspace layout](https://www.notion.com/help/intro-to-workspaces)
informed the project rail. [Todoist's quick creation](https://www.todoist.com/help/todoist/features/use-task-quick-add-in-todoist-va4Lhpzz)
and [Raycast's shortcuts](https://manual.raycast.com/keyboard-shortcuts)
informed the prominent New task action and keyboard search.

Shared CSS variables define surfaces, controls, spacing, focus and emphasis.
The default Mint option retains the old rose-mint storage key. Device dark
mode changes the token values for all four palettes. Inter Latin is bundled
with its OFL text from [Fontsource](https://fontsource.org/fonts/inter).
The workspace and Help allow same-origin fonts. Loading the font sends no
requests to a third party.

## Data and interaction

The browser still uses the existing authenticated workspace endpoints.
Search work applies a title query to the selected workspace across statuses.
The browser groups only loaded results to preserve server pagination.
Project links use the current workspace's project list. No assignment field
is available on the work rows. No new permissions, providers or mutations
are needed.

For example, select a project and open a high priority task. A wide window
places its details beside the list. A narrow one shows them below the title.
Both use the same disclosure and editor so actions keep their version checks
and failure handling. The row action follows the existing state machine.
Start an open task before completing it. Escape returns from details to the
row. Workspace changes clear previous project choices. The browser remembers
the schedule layout through the existing per-user place record. Only week
and month are accepted beyond the default list. Event-only views fetch the
project catalog separately because they do not fetch a task list.

Calendar previews the first scheduled event in a day. Today retains its
actionable agenda. Private inbox puts the source list ahead of connection
controls. Notes uses the shared page header. Reminder preferences expand
within the rail so they cannot cover the reminder actions.

Collapsing the rail hides it, except for a pending invitation notice, which stays as a
strip above the page. **Go to invitations** opens the rail again.

## Verification and limits

See [the checkpoint](../STATUS.md) for results and remaining checks.
The signed-in preview used a temporary PostgreSQL schema with synthetic
tasks, an event and inbox content. Inspect the list, open details, edit and
cancel, search with Ctrl+K, switch device modes and repeat at phone width.
Verify the selected project clears when changing workspaces. Automated
contrast and keyboard checks need complementary assistive technology review.
The next increment is cross-browser and hosted verification before release.

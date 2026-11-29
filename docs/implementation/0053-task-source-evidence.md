# Read source evidence from a task

Open **View source evidence** on a task in Today or Work items. For example,
after accepting a room-booking suggestion from Private inbox, open the task's
evidence to recover the original request for twelve seats.

Opening the panel sends a read to the existing workspace task evidence
endpoint. The server checks membership, task visibility, and evidence
visibility before returning the allowed summaries and excerpts. A teammate
can read a published summary while the source owner can read its excerpt.
The browser renders both fields as text within the task row.

Closing the panel clears its contents. Opening it again fetches current
evidence, which also lets you retry a temporary failure. The browser discards
responses from a closed panel or a task row removed when changing views or
workspaces. Manually created tasks without visible evidence show an empty
state. The panel displays saved evidence excerpts and summaries.

Chromium covers acceptance through evidence review, retry, separate observer
permissions, and delayed responses after a workspace switch. The
[synthetic preview](0049-workspace-demo.md) exercises the same path. See the
[tracker](../STATUS.md) for verification. The next hosted milestone is to
exercise the workflow with two synthetic accounts in Railway staging.

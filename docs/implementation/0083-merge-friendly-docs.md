# Implementation 0083 — Merge-friendly shared logs

Two agents now build FlowPilot in parallel, and nearly every increment adds an
entry to the top of `docs/STATUS.md`, the top of `docs/DECISIONS.md`, or the
end of `docs/LEARNING.md`. Whenever one PR merged first, every open PR had to
stop its rebase and resolve the same "keep both entries" conflict by hand.
That cost time but caught no real problems.

## Changed behavior

- `.gitattributes` gives those three files git's built-in `union` merge
  driver. When two branches change the same region, git keeps the lines from
  both sides instead of stopping with conflict markers, and the rebase
  continues on its own.
- `AGENTS.md` asks whoever rebases to review those files' diff for
  duplicated or misordered lines, and says feature PRs no longer update the
  issue, note and decision counts in `docs/PORTFOLIO.md`. Those counts
  conflicted on almost every merge. They are refreshed in a portfolio PR,
  pinned to the revision they describe.
- Code, tests, CI and the app are unchanged.

## Example

PR A adds "- 0084 …" at the top of the STATUS checkpoint, and PR B adds
"- 0085 …" in the same place. A is merged first. When B is rebased, the hunk
is kept from both sides, giving "- 0084 …" followed by "- 0085 …", with no
stop. The rebaser checks the diff, moves B's entry above A's so the list stays
newest first, and adds back the blank line between them if it is missing.

## Data path

Nothing at runtime. Git reads `merge=union` from `.gitattributes` during
local merges and rebases, including in worktrees. The driver ships with git,
so there is nothing to install or configure. Branches are rebased onto `main`
locally before an exact-head CI run and a squash merge, so this is where
conflicts are resolved. This note makes no claim about GitHub's server-side
conflict handling.

## Why this approach

- **Union, not per-increment files.** Splitting STATUS into one file per
  increment would also prevent conflicts, but it would change how every
  existing link and reader finds the current checkpoint. Union keeps the
  documents as they are.
- **Only append-style logs.** Union is wrong for files where both sides edit
  the same line, because it keeps both versions. That is why PORTFOLIO,
  README and code are left alone. In the three logs, edits to the same
  existing line are rare, such as two PRs changing one STATUS row. When it
  happens, the post-rebase review catches the duplicate.

## Validation evidence

- A scratch repository with `S.md merge=union` had two branches insert
  different bullets under the same heading. `git rebase` finished without a
  conflict and kept both bullets. It dropped the blank line between them,
  which is why the review step exists.
- `git check-attr merge -- docs/STATUS.md docs/LEARNING.md docs/DECISIONS.md`
  reports `union` for each file on this branch.

## Limitations

- Union cannot tell a duplicate from a deliberate repeat. The review after a
  rebase is required.
- Git does not guarantee any order inside a combined hunk: it may interleave
  or reorder lines from the two sides. The post-rebase diff check is how a
  person restores "newest first" and spots lines that were split apart.

## Next increment

A portfolio refresh that pins the counts to a named revision.

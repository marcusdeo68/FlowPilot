# 0132 - The browser wait that crashed Firefox in CI

## What changed

The browser tests wait for the workspace list in a different way, and a new smoke test covers
opening the task form after a reload. No product code changed. This explains FP-090.

## Why

On 2026-12-22 the `browser-engine-smoke` job failed twice with "Page crashed" in Firefox, both
times filling **Task title**. That was 2 of 22 runs with the redesign
([0125](0125-workspace-shell.md)) and none of more than 180 successful runs without it, so the redesign looked guilty. It was
not. Its branch had also changed the test helper `wait_for_workspace_list`, so the two always
moved together.

## How the crash happens

Playwright runs its scripts in two JavaScript worlds: the page's own world, and an isolated one
that the page cannot see.

1. The helper used `to_have_js_property("hidden", False)`, which runs in the page's own world.
2. If the list is still loading, the check has to wait, and Playwright takes an accessibility
   snapshot in that world. The snapshot reads `ariaLabelledByElements`.
3. `get_by_label("Task title")` then reads the same elements from the isolated world.
4. Firefox remembers the answer once per element, but its "already have it" flag is kept per
   world. The second world passes no flag, and Firefox writes to address zero.

This is [Mozilla bug 2090055](https://bugzilla.mozilla.org/show_bug.cgi?id=2090055). The crash
depends on how fast the list loads, which is why it looked random.

The helper now waits for `#refresh-workspaces:not([hidden])` with `to_be_attached`. It checks the
same thing from the isolated world, so only one world reads those elements.

## Example

Reload the workspace, wait for the list, choose **New task** and fill the title. With the old
wait, Firefox 159 crashed every time. `test_task_form_opens_after_reload` does exactly this.

## Validation

Linux, GitHub Actions, Playwright 1.65.2 (Firefox 159). Crashes per browser started:

| Page | Wait | CI-style run | Reload loop |
| --- | --- | --- | --- |
| Redesign | `to_have_js_property` | 9 of 490 | 108 of 108 |
| Before the redesign | its own (`to_be_visible`) | 0 of 509 | 0 of 74 |
| Before the redesign | `to_have_js_property` | 30 of 177 | 132 of 132 |
| Redesign | `to_be_attached` (this change) | 0 of 366 | 0 of 61 |

- On a small page with no FlowPilot code, reading from two worlds crashed 20 of 20 times in
  either order. Reading 300 times from one world crashed 0 of 20.
- Removing every `:has()` rule, the container queries, or both still crashed 20 of 20 times each.
- The new test failed 5 of 5 times with the old wait put back. The smoke file passed 12 of 12
  times with the new one.
- The runner was not short of memory: about 14 GB was available, and no process was killed for it.
- The two original CI failures left no crash dump. That they are this crash is inferred from the
  same step, the same error and the same helper.

## Is Firefox safe to use with FlowPilot?

FlowPilot's page never reads this property, so it cannot cause this crash by itself. It would take
browser extensions that read it on the page. From Mozilla's source, 162.0.2 and ESR 153.9 still
have the bug; 163, not yet released on 2026-12-22, has the fix. A person's own Firefox with extensions was not tested.

## Limitations

- Seven other `to_have_js_property` checks remain, all in tests that run only on Chromium, which
  does not have the bug. A rule against them was not added: other calls can also read from the
  page's world, and the reload test catches the crash itself.
- Tests may use `to_have_js_property` on Firefox again since #112 moved them to Playwright 1.66.0,
  whose Firefox 162 build carries the fix. It did not crash in 63 browsers.

## Next

None. FP-090 closed with #112. Reopen it if "Page crashed" appears again.

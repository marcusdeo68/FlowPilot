# 0131 - The browser suite runs in three CI jobs

## What changed

The Quality workflow's `browser` job is now a matrix of three: test files whose names start
with a to l, m to r, and s to z. They run at the same time. No test was removed or changed,
and each job keeps its 20-minute limit. The preview check runs in the first job only.

## Why

On 2026-12-22 the job for PR #143 was canceled at 20 minutes, about 60% through 476 tests,
with no failure up to there. The 396 tests before that PR already took 12 to 15 minutes.
Raising the limit ([0082](0082-browser-ci-time-budget.md)) would have made every pull request
wait longer.

## How it works

`pytest -m browser tests/test_[a-l]*.py` selects files by name, so there is no list to
maintain and a new file joins a part by itself. A file that matches no part would silently
never run. `tests/test_ci_browser_parts.py` reads the parts from the workflow and fails if any
test file has no part, or more than one. `fail-fast` is off, so one failing part does not hide
results from the others.

## Example

`tests/test_reply_browser.py` has 80 tests. It runs in **m-r**, which has 142 in total with
that file; **a-l** has 183 and **s-z** 151.

## Validation

The parts together collect the same browser tests as the whole suite. The guard fails when a
part is removed, when two parts overlap, and when a test file is named outside a to z.

## Limitations

- Three jobs each install Chromium, so a run uses more runner minutes in total.
- The parts are balanced by hand. If one nears the limit, change the letters in `ci.yml`.

## Next

Watch the slowest part as browser tests are added.

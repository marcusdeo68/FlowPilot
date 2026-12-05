# Implementation 0101 — Keyboard recovery across browser engines

The [desktop engine smoke suite](0075-browser-engine-smoke.md) now checks
how a keyboard user recovers from a stale task edit. A test creates a private
synthetic task, opens its editor, and types a draft. A second authenticated
update changes the stored title while the editor still has the old version.

Submitting Save with Enter reaches the normal versioned task endpoint and
returns 409. The test checks the draft, disabled Save button, and focus on
Cancel. Without explicitly focusing another control, it presses Enter twice.
The first press closes the editor and focuses Retry. The second reads the
current work list and focuses its heading. The updated title must be visible.

Using the database and the real route checks that the recovery reads the
winning edit. Running the same keyboard sequence on each engine checks how
focus behaves when a pressed button becomes disabled or leaves the page.

Both Firefox and WebKit passed the original and new smoke cases locally.
The same file runs in the full Chromium suite and the alternate-engine CI
job. Real-device and screen-reader validation remain open under FP-009 in
[the status tracker](../STATUS.md).

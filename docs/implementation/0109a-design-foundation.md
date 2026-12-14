# Implementation 0109a — Design foundation: tokens and the app shell

FlowPilot worked, but it looked like a form: one column of same-looking green
buttons. This increment gives it a visual identity and an organized layout
without changing behavior. It is the first of four redesign steps.

## Changed behavior

- **Palette.** A violet brand (#5b3fd9) and a deep indigo header (#231a4f),
  with light and dark versions of every color. Six view accents (Today
  orange, Work violet, Private inbox pink, Notes amber, Workspace access blue,
  Your data slate) are decorative only: they never sit behind text.
- **Route stripe.** A six-color stripe under the header, one segment per view.
  The active view repeats its accent as the top edge of its panel, and each view
  button shows its accent in an icon. This is the one bold element; panels
  themselves stay flat and quiet.
- **App shell.** On screens 64rem (1024 px) and wider, the workspace switcher
  and the view buttons form a left sidebar, sticky when the window is tall
  enough. Panels fill the right column. On phones, the views become a grid of
  pills under the switcher. First run stays one centered column.
- **Buttons.** Primary buttons are brand pills. Refresh, Retry, Close, Cancel,
  Clear, and task and event row actions are secondary (outlined).
  Confirm leaving, Delete workspace and Delete source are danger (red).
- **Logo.** An inline paper-plane mark next to the wordmark.

## Request and data path

None. The change is `workspace.css` and `workspace.html` only. The sprite,
logo and icons are inline SVG in the page, so nothing new is fetched and the
Content Security Policy is unchanged.

## Why it is structured this way

- **Tokens.** Every color is a `--fp-` custom property with a dark override,
  as 0072 established. `tests/test_dark_mode.py` reads them to check WCAG AA
  contrast in both schemes, and rejects color literals elsewhere. Non-color
  tokens use `--ds-` so the color namespace stays checkable.
- **Wrappers, not a rewrite.** `.app-sidebar` and `.app-content` wrap existing
  sections. IDs, roles, accessible names, and visible text are unchanged, so
  the scripts and about 1,350 tests keep working. The Feedback panel moved to
  the top of the content column.
- **`:has()` with a fallback.** The grid applies only when the views are
  visible, so first run and signed-out pages stay one column, and older
  browsers simply show one column.
- **Icons are hidden from assistive technology.** `aria-hidden="true"` keeps
  each button's name exactly "Notes", "Your data", and so on.
- **Motion.** Only `box-shadow` and `opacity` transition, and reduced motion
  turns them off. Color transitions would make tests that read computed
  colors right after a state change flaky.
- **System fonts.** Segoe UI Variable on Windows, the platform font elsewhere.
  A web font needs `font-src` and a hosted file; it is left for R4.
- **Why not identical cards with shadows everywhere?** That is the generic
  look. Flat panels with one accent edge say which view you are in.

## Example

A friend opens FlowPilot on a laptop. The sidebar shows "Weekend trip" in
the switcher and six view buttons; Work items is filled violet, and its panel
has a violet top edge. They choose Today: the button fills, and the panel's
edge turns orange like the Today icon and the first stripe segment.

## Validation evidence

- `tests/test_app_shell_browser.py` (Chromium, real PostgreSQL):
  - at 1280 px the views sit left of `#work-panel`, stack in order, keep exact
    names, and hide their icons; first run is one wide column;
  - the pressed view's icon matches its text color, and choosing Today gives
    the panel the Today accent;
  - at 360 px (light and dark) and 414 px the shell is one column with no
    overflow, 44 px tap targets, and no serious axe violations;
  - reduced motion gives a 0s transition.
- `tests/test_dark_mode.py`:
  - the palette pin was deliberately updated, and new contrast pairs were added
    for `surface-alt` and `danger`;
  - a motion-policy check (only `box-shadow` and `opacity` transition, plus a
    reduced-motion block) and a check that nothing is fetched (no `url(` or
    `@import`).
- Deliberately updated expectations: the RGB values in
  `test_dark_mode_browser.py` (which now also checks the sidebar card) and
  `test_workspace_browser_smoke.py`.
- The layout, mobile accessibility, help, feedback, smoke and preview suites
  pass unchanged.

## Limitations

- Task rows are still plain rows of buttons; cards and status chips arrive
  in R2.
- Empty states and first run keep their text-only look until R3.
- The sticky sidebar needs a window at least 52rem tall.
- Help and the sign-in pages share the stylesheet but not the shell.

## Next increment

R2 (0109b): status and priority chips, task and event cards, and button roles
for buttons built by script.

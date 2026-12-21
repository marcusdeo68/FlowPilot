# 0110g Workspace color schemes

Open Settings and choose Color scheme. On a phone, open Menu first.
Rose & mint is the default. It keeps the pale green controls and makes
the rose cloud more visible. Coastal blue, Soft lavender and Warm sand
use the same layout with their own canvas, controls and accents.
Each palette follows the device light or dark setting.

When someone chooses Coastal blue, the browser swaps the page's
color tokens immediately. The stylesheet selects the light or dark
variants through the existing media query. Status and warning colors
retain their meaning across palettes.

The browser saves a single option ID under
`flowpilot.appearance.palette` in local storage. The workspace accepts
only IDs offered by the select. Unknown and missing values use the
default. A browser that blocks storage can still change color for the
current page. The preference is browser-wide and survives sign-out.
It has no account ID, session data, workspace key or server write.
Settings appears once a workspace is available. The chooser stays hidden
until the workspace script binds it. The script skips chooser setup when
a cached page predates the control.

## Verification and limits

All 29 focused checks passed in the final run. They cover color contrast for all eight
palette and device combinations, switching palettes with the keyboard at
360 pixels, changing the device theme, reload, and invalid or blocked
storage. A separate reload with the previous shell markup verified that
work still opens with the chooser absent. The local preview captured all eight combinations plus the
desktop and phone Settings views.

The broad Chromium and PostgreSQL run passed 1,394 cases. It reported
two loading timeouts and one failure from an earlier test callback.
All three passed on a focused retry against the final checkout. Both
WebKit smoke cases passed, and the wheel matches the checkout web assets.
Firefox crashed before navigation. Docker and hosted CI are unverified.

The preference is local to the origin and browser profile. It does
not follow someone to another device. A saved color loads as the
workspace script initializes, so the default can briefly appear
during a slow page load. Compare the previews on the devices used
in the pilot before tuning the contrast or backdrop further.

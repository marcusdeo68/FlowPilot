# 0129 - Startup guards for Gmail drafts

## What changed

Two promises about Gmail drafts were written down but not enforced. Startup now checks both.

1. **Its own Google project (FP-087).** Decision 0064 relies on Gmail drafts using a
   separate Google Cloud project, because Google revokes access per project. Only Calendar
   was checked, and only against Gmail. FlowPilot now refuses to start when any two enabled
   Google features share a project: Calendar and Gmail, drafts and Gmail, or drafts and
   Calendar.
2. **An approved notice (FP-088).** Hosted mode started with `FLOWPILOT_GMAIL_DRAFTS=1`
   although the owner has not approved the notice people see before connecting. It now
   refuses while `NOTICE_APPROVED` in `gmail_drafts.py` is `False`, which it is.

Nothing changes while the features are off. Local and test mode still work without approval.

## Request and data path

There is no request: this runs once, in `create_workspace_app`, before the app serves
anything. Each feature reads its settings from the environment. `require_own_project` in
`google_connections.py` compares the project number at the start of two client IDs, and
`GmailDraftConnectionService.from_environment` checks the notice when `hosted` is true. A
`ValueError` stops the process. It names the settings and never shows their values.

## Why it is built this way

- **One rule, moved rather than copied.** Calendar's comparison became the shared helper, so
  the old client ID form (`123.apps…`) is handled the same way for every pair.
- **Drafts are compared with Calendar only when Calendar is on.** Drafts always need Gmail,
  so that pair is always compared. Calendar still compares with Gmail's client ID even when
  Gmail is off, as before.
- **The approval is a constant in code, as for AI replies (0121b).** Only a reviewed change
  can flip it, and a test pins the notice's text by hash.
- **The notice check is in the service, not the settings.** `delete_gmail_draft_data` reads
  only the settings, so an operator can still delete someone's data before approval.

## Example

The operator copies Calendar's client into the drafts settings. Before, FlowPilot started,
and a person disconnecting drafts would also have lost Calendar. Now it stops with "Gmail
drafts needs its own Google Cloud project and client: FLOWPILOT_GMAIL_DRAFTS_CLIENT_ID and
FLOWPILOT_CALENDAR_CLIENT_ID are from the same project".

## Validation

`tests/test_google_startup.py` builds the whole app from environment variables: each shared
pair, the same client twice, the old ID form, no values in the errors, a feature that is off,
hosted mode before and after approval, and the pinned notice. Before the change, the drafts
cases started without an error. Existing tests are unchanged. No provider was contacted.

## Limitations

- The check trusts the project number in the client ID. It does not ask Google.
- `delete_gmail_draft_data` also refuses settings that share a project, as
  `delete_calendar_data` already did. Fix the setting, or turn the feature off to delete the
  records without revoking at Google.
- The guard covers starting FlowPilot, not connections made before it existed. The live
  settings were not read for this change; STATUS records drafts as off.

## Next increment

The owner reads the drafts notice. If they approve it, one reviewed change sets
`NOTICE_APPROVED = True` and updates the pinned test. Then comes the live check against real
Gmail (0121a).

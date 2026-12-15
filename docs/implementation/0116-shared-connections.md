# Implementation 0116 — Connection code shared by every provider

Nothing changes for the person using FlowPilot. Gmail's connect, disconnect and
expiry rules ([0111](0111-gmail-connect.md), [0113](0113-gmail-import.md)) move into
code that Google Calendar and Slack will use too, so the security-critical OAuth
steps exist once. 0114 (AI on imported email) and 0115 (key rotation) are still
planned; their numbers stay reserved.

## Why now

The 0111 code was written for one provider and would have been wrong with two:

| Code for one provider | What a second provider would have seen |
| --- | --- |
| A new start cancelled all of the account's pending starts | Starting Calendar cancels a Gmail start in another tab |
| The export listed every connection row | Calendar data appears under `gmail` |
| `delete_gmail_data` deleted every connection row | Calendar's token is deleted but never revoked, because it was sealed for another provider |
| The callback accepted only Google's issuer | Slack's callback rules cannot be expressed |

## How it fits together

```
provider_routes.py        /start /callback /complete /import /disconnect, for any provider
  provider_connections.py   ProviderSpec (fixed facts) + ConnectionService (the rules)
    google_connections.py     the Google grant and refresh checks
      gmail_connections.py      Gmail's spec, settings and address lookup
```

- **`ProviderSpec`** is a frozen set of facts: the database name, which also gives the
  path and cookie; the scope; the consent URL and its parameters; the allowed
  callback issuer; the disclosure. It holds no behaviour.
- **`ConnectionService`** owns the rules: pending starts, single-use completion,
  sealing, the one-minute import claim, expiry and disconnect. A provider implements
  two methods: build its HTTP client, and turn a code into a checked grant.
- **`provider_connections.py`** also has the export, operator deletion and retention.
  Each takes the provider's name, and every statement filters on it.

### One example

Alex starts connecting Gmail, then starts Calendar in another tab. Each start is a
row with its own `provider`. Finishing Gmail looks for a row with Gmail's state,
verifier, session, redirect, client **and** provider. Calendar's row is untouched and
can still finish.

## Storage

Migration `0028_provider_connect`:

- `gmail_connect_transactions` gains `provider`, defaulting to `gmail`. The table
  keeps its name, so the running release still works while the new one deploys.
- `provider_connections` gains `account_name`, for a provider that identifies an
  account by a name. Every connection needs an address or a name, and Gmail still
  needs its address.
- The checks still allow only Gmail. The increment that adds a provider widens them.
- Downgrading refuses while another provider has rows.

The status response and export gain `account_name`, which is null for Gmail.

## Why it is structured this way

- **A base class with two methods, not a plugin registry.** There will be a handful
  of providers, each wired in by hand in `workspace_api.py`.
- **API clients and importers stay separate.** An email, a calendar event and a Slack
  message have little in common beyond the claim and the re-check before storing.
- **An address identifies an account; a name does not.** Reconnecting the same Gmail
  address during an import is harmless. Two Slack workspaces can share a name, so
  for a name-only connection any reconnect during an import counts as a change.

## Validation evidence

- The Gmail connection, import and browser tests pass with one edit: an exception
  they catch has a new name. Other test files pin the new schema revision.
- `tests/test_provider_connections.py` adds a synthetic second provider, identified by
  name only, and checks that starts, claims, expiry, disconnect, export, operator
  deletion and retention each leave the other provider alone. One case gives both
  providers the same client and redirect, so only the provider column separates them.
  It also covers token binding, the account checks and the refused downgrade.

## Limitations

- The synthetic provider is tested at the service level. Two providers' routes and
  cookies run together for the first time in 0117.
- The table name `gmail_connect_transactions` is now misleading. Renaming it would
  break the running release during a deploy.

## Next increment

0117 connects Google Calendar and imports the next 14 days as private events.

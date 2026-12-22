# Implementation 0118 — Import Slack messages marked with an emoji

A person connects Slack, reacts to a message with 📥 (`:inbox_tray:`), and chooses
**Import marked messages**. Each marked message becomes a private source in the open
workspace. FlowPilot never posts or changes anything in Slack.

It is off unless `FLOWPILOT_SLACK=1`, accepts one Slack workspace only, and builds on
the [shared connection code](0116-shared-connections.md).

## What the person sees

**Private inbox** has a **Slack** panel below Google Calendar's: what will be read, then
**Connect Slack**. After connecting it shows the Slack workspace's name with **Import
marked messages** and **Disconnect Slack**.

| In Slack | In FlowPilot |
| --- | --- |
| A message this person marked 📥 | One private source, once |
| Marked 📥 only by someone else, or with another emoji | Nothing |
| `<@U123>` | `@someone`; other people are not named |
| A link with a label | The label, then the real address |
| A file without a message | Nothing |

## Request path

```
click → POST /connections/slack/import {workspace_id}
  1. transaction: check write access, claim the connection (one per minute)
  2. no transaction: auth.test, then up to 10 pages of reactions.list
  3. transaction: re-check connection and role, then store up to 20 sources
```

`auth.test` says which Slack user the token belongs to, so only that person's own
reactions count. It also shows at once whether the app was removed.

### One example

Alex marks "Please send the plan by Friday" in a private channel and clicks Import. It
appears in the Private inbox with its date and a link back. Alex makes a task from it
and shares the excerpt. Later Alex disconnects Slack: unused messages are deleted, this
one now reads "(removed)" for everyone, and the task stays.

## When access ends, the messages go

Slack's [developer policy](https://api.slack.com/developer-policy) requires an app to
delete its data within 14 business days after a person removes it. So unlike Gmail and
Calendar, imported messages are deleted when the connection ends (decision 0062):

| What happened | When FlowPilot notices |
| --- | --- |
| **Disconnect Slack** in FlowPilot | At once |
| App removed, or account closed, in Slack | The next import, or the next `purge_expired` |

Only `token_revoked` and `account_inactive` count as a removal, because those are the codes
Slack documents for one. Anything else, such as `invalid_auth`, can have another cause, so
it keeps the data and is reported as "could not check".

An import holds its connection row while it stores, so ending the access at that moment
waits and then deletes what was just stored. `purge_expired` also deletes messages of
anyone without an active connection, in case something was missed.

`forget_messages` deletes each unused source with its history. A source that a task uses
as evidence, or in a workspace where the person can no longer write, cannot be deleted,
so its summary, excerpt and reference are replaced. A suggestion made from it starts as a
copy of the message, so its title is replaced too, and an unreviewed one is dismissed.

**`purge_expired` must run at least every two weeks while Slack is on.** A
[weekly job](0120-scheduled-cleanup.md) can start it, once it is set up.

## Why it is structured this way

- **A reaction, not a channel.** Choosing messages one by one needs one narrow scope,
  `reactions:read`. Reading channels would need every channel's history (decision 0061).
- **No Slack events.** Slack expects an answer within three seconds, and a sleeping
  Railway app would miss that. It would also add a public endpoint.
- **No PKCE.** Switching it on makes a Slack app a public client for good. The code is
  exchanged with the client secret, and the pending record and cookie still bind the
  answer to the browser tab that asked.
- **One fixed workspace.** `FLOWPILOT_SLACK_TEAM_ID` is sent to Slack and checked on the
  grant and on every import, so no other workspace can be connected by mistake.
- **An active connection is not replaced.** Someone who is connected must disconnect
  first. Otherwise they could connect another Slack account and keep the first one's
  messages without FlowPilot noticing its removal.
- **`identify` is accepted.** Slack adds it to every user token. Any other extra scope is
  refused.

## Operator notes

- Variables: `FLOWPILOT_SLACK=1`, `FLOWPILOT_SLACK_CLIENT_ID`,
  `FLOWPILOT_SLACK_CLIENT_SECRET`, `FLOWPILOT_SLACK_TEAM_ID`, and the shared
  `FLOWPILOT_TOKEN_KEYS`. The Slack app's redirect is
  `<origin>/api/v2/connections/slack/callback`. Leave token rotation and PKCE off.
- `python -m flowpilot_api.delete_slack_data --subject …` deletes a person's connection
  and imported messages and asks Slack to revoke the token.
- `purge_expired` exits with 1 when Slack could not be asked about a connection. Run it
  again later. If the same connection fails every time, ask the person to disconnect.
- **Before turning Slack off,** ask everyone to disconnect, or run `delete_slack_data` for
  them. While it is off, nobody can disconnect and removals cannot be checked, so
  `purge_expired` exits with 1 as long as a connection remains.

## Validation evidence

- **Live check, 2026-12-15,** in an empty test workspace with made-up messages:
  `reactions.list` returned full text, up to 3,187 characters, for public, private,
  thread and direct messages with only `reactions:read`.
- `tests/test_slack_client.py`: the exact requests, every refusal, size limits, hostile
  text and Slack's markup. It opens no network connection.
- `tests/test_slack_import.py` on PostgreSQL: the grant checks, marking, batches,
  failures partway, changes during an import, deletion by each route, retention, export
  and the refused downgrade.
- `tests/test_slack_browser.py` in Chromium: connect, import and disconnect, with hostile
  text shown as text; the panel at 360 px with axe, light and dark.

## Limitations

- **The whole flow has not run against real Slack.** The live check covered reading only.
  Connecting, importing and disconnecting need one try in the test workspace.
- A click looks at the newest 500 reactions. An older mark that was never imported is
  not found.
- On a message with very many reactions, Slack may list only some of the people. A mark
  it leaves out is not seen.
- Editing or deleting a message in Slack does not change an imported copy.
- Removing the 📥 mark does not remove an imported message.
- After disconnecting, the record of what was imported is gone too, so connecting again
  can import the same messages again.
- Task titles and text a person made from a message stay after disconnecting.
- AI suggestions do not read Slack messages.

## Next increment

Try each connection with a real test account, then decide how to run `purge_expired` on
a schedule.

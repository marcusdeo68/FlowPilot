# Implementation 0115 — Replace the token encryption key

FlowPilot seals each stored Google refresh token with a key from
`FLOWPILOT_TOKEN_KEYS` ([0111](0111-gmail-connect.md)). Until now, removing a key made
every token it sealed unreadable. `python -m flowpilot_api.reseal_tokens` moves the
stored tokens to a new key, so the operator can retire the old one and nobody has to
connect again.

Nothing changes for the person using FlowPilot, and there is no migration.

## What the command does

For each stored token, for every provider, in its own transaction:

1. Lock the connection row and open the token with whichever configured key fits.
2. If the **first** configured key already sealed it, count it and move on.
3. Otherwise seal it with the first key and update only the three sealed columns.

Then it looks at which keys are in use, and names the old keys only when every token
opens with the first one:

```
Re-sealed 3 token(s) with key k2; 2 already used it.
Every stored token opens with key k2. You can remove: k1.
```

It exits with 1 if a token can't be opened, a row stays locked, or an older key was
used meanwhile. It prints counts and key IDs, never a token, key or account.

## Why the order of deployments matters

During a Railway deployment the old and new containers run side by side for a moment.
Suppose the operator adds the new key **and** puts it first in one step:

| Container | Keys it has | What goes wrong |
| --- | --- | --- |
| New | `k2,k1` | Seals Alex's new connection with `k2` |
| Old, still serving | `k1` | Can't open it, so Alex's import fails |

So the new key is first deployed last in the list, when every container can read it but
none uses it. Only then does it become the first. The steps are in the
[pilot guide](../PILOT_GUIDE.md#replace-the-token-encryption-key).

## Why it is structured this way

- **One transaction per token.** Each row is wholly old or wholly new, and both keys are
  configured, so stopping at any point loses nothing. Running it again finishes.
- **The connection's `version` stays the same.** A Calendar connection has no address to
  compare, so an import treats a new version as another account and stores nothing.
  Re-sealing doesn't change the account.
- **It opens tokens that already use the first key.** A key ID reused with different
  bytes would otherwise look finished while its tokens were unreadable.
- **It only locks the connection row.** Connecting and disconnecting lock the person
  first, so taking that lock second could have caused a deadlock.
- **It needs no provider settings.** It also works while Gmail or Calendar is off.

## Also in this increment

`proposals.py` no longer names the database constraint it relies on for "one
suggestion per source". 0114 replaces that constraint, and Railway migrates while the
previous release is still serving. Without this step, suggesting a task would fail
during that deployment.

## Validation evidence

`tests/test_reseal_tokens.py`, on PostgreSQL with two providers: only the sealed columns
change; a second run writes nothing; stopping after one token; a missing key, a reused
ID and an altered token; an import running across a re-seal; disconnecting afterwards;
a deleted row, a locked row and a token sealed meanwhile; why the order of deployments
matters; and the command's output, exit codes and silence about secrets.

## Limitations

- **It doesn't undo a leak.** Someone with the old key and a copy of the database already
  has the tokens. People must then disconnect, which asks Google to end the access, and
  connect again.
- Old copies of the database still open with the old key.
- A key that is lost can't be recovered. Each affected person disconnects and connects
  again, and removes FlowPilot in their Google Account, because FlowPilot can no longer
  ask Google to.
- Not yet run on the live deployment.

## Next increment

0114 suggests tasks from an imported email, when the person asks for it.

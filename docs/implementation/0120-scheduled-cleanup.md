# Implementation 0120 — Start the cleanup every week

`purge_expired` deletes data past its retention time and asks Slack whether each person
still allows FlowPilot. Slack requires that within 14 business days of a removal, and
until now an operator had to remember it. A GitHub Actions job now starts it every week.

It is off unless `FLOWPILOT_CLEANUP_KEY` is set, and needs no migration. The setup is in
the [pilot guide](../PILOT_GUIDE.md#clean-up-old-records).

## Request path

```
GitHub, Mondays 07:23 UTC → POST /api/v2/maintenance/cleanup, Authorization: Bearer <key>
  1. host, HTTPS and size checks, as for every request
  2. compare the key in constant time
  3. take a database lock, or answer 409; wait 60 seconds between runs, or answer 429
  4. run_cleanup: the same function that the purge_expired command calls
  5. answer with the outcome only
```

| Status | Meaning | The job |
| --- | --- | --- |
| 200 | Everything done, every Slack connection checked | Succeeds |
| 424 | Deletions done, at least one Slack connection not checked | Tries again |
| 409, 429 | Already running, or too soon | Tries again |
| 503, or no answer | Failed, or the app was waking up | Tries again |
| 401 | Wrong key | Fails at once |

After four tries, 90 seconds apart, the job fails.

**Example.** Ana removes FlowPilot in Slack on Tuesday. On Monday the job wakes the app.
The first answer is 502 because the container is starting. The second try finds that
Slack refuses Ana's token, deletes her imported messages and answers 200.

## Why it is structured this way

- **GitHub, not Railway.** Railway's free plan has no cron jobs (decision 0063). Running the
  cleanup when someone opens FlowPilot would miss the deadline if nobody does.
- **A key that can only start the cleanup.** Running the command in GitHub would put the
  database address and the token keys there.
- **The outcome only.** The repository's job logs are public, so the job never reads the
  answer's body, and the body holds no counts or names.
- **424 for a partial result.** 502, 503 and 504 can come from Railway's proxy.
- **A database lock, not a variable.** It also covers two containers during a deploy, and
  disappears if the process dies.
- **Two minutes for Slack.** The job waits 240 seconds and Railway 300. Connections that
  are left count as not checked.

## Validation

`tests/test_maintenance.py` covers the key, the statuses, the lock, the time limit and the
hosted address rules. `tests/test_cleanup_workflow.py` runs the job's own script with a
stand-in for `curl` (on Linux). The existing tests of the command are unchanged.

## Limitations

- The secrets were set after this increment merged, and a manual run against the live
  site finished. If a secret is removed, the job fails every Monday.
- The two-minute limit covers only the Slack checks, and each container keeps its own
  60-second gap, so two containers during a deploy could each run once.
- GitHub can start scheduled jobs late or skip one. A weekly job leaves room for one miss.
- **GitHub turns off schedules in a public repository after 60 days without activity.** Then
  no job runs, so no failure is reported. The pilot guide has a monthly check.
- A Slack connection that can never be checked fails the job every week. Ask the person to
  disconnect, or run `delete_slack_data`.
- Someone with the key could start the cleanup about once a minute and keep the app awake.

## Next increment

Set the key, run the job by hand, and test the failure email once.

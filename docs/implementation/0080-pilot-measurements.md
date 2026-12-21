# Implementation 0080 — Pilot measurements

The pilot has three separate measurements. The public check shows the wait
after an idle period. The signed-in trial shows how soon a user can pick a
workspace after confirming sign-in. The usage snapshots show what the app
and PostgreSQL consumed together over seven days.

## Public wake and warm checks

Since [0124](0124-railway-measurement.md), time requests with
`python -m flowpilot_api.measure_railway <origin>`. The stopwatch method below times the
whole process, including Python and `uv` startup and five requests, so its warm figures overstate latency;
it is kept for the earlier readings.

Use the pilot HTTPS origin in the example and a local environment prepared
with `uv sync --locked` from the [README setup](../../README.md#run-locally).
Run three pairs from the same machine and network. For each pair, leave the
service without intentional traffic for 15 minutes. Coordinate the quiet
period with other testers. Run the check, then repeat it immediately for the
warm sample.

```powershell
$origin = 'https://flowpilot-production-c03bef64.up.railway.app'
$timer = [System.Diagnostics.Stopwatch]::StartNew()
uv run --no-sync python -m flowpilot_api.check_railway $origin
$exitCode = $LASTEXITCODE
$timer.Stop()
[pscustomobject]@{
    Seconds = [Math]::Round($timer.Elapsed.TotalSeconds, 2)
    ExitCode = $exitCode
}
```

The checker opens five separate HTTPS connections and verifies public status
codes and headers. The elapsed time covers the whole command. Record the UTC
time, deployment commit, idle minutes, result and duration of each run. Keep
failures such as a 502 in the record. Label the first run **after idle**
unless Railway shows that the service slept. Outbound traffic can keep it
awake. [Railway Serverless behavior](https://docs.railway.com/deployments/serverless)

## First signed-in workspace load

The operator uses an existing pilot test account with a synthetic workspace.
Use the same browser, device and network for three trials, starting each in
a fresh private window. Open the pilot and go through Auth0. Start a stopwatch
as you select **Continue sign-in** in FlowPilot. Stop when the expected
synthetic workspace appears in the selector and can be selected. If the
workspace fails to load, record the failure instead of a successful time.
Sign out and close the private window between trials.

FlowPilot's sign-in continuation creates the browser session. The workspace
then loads the signed-in user's memberships for the selector. The timer
covers that part of the workflow, including browser rendering. The earlier
requests have already reached FlowPilot, and the timer excludes time entering
credentials in Auth0. Report the three successful times and their median when
all three succeed. Record failures and keep the successful times if fewer pass.
Keep UTC times, browser, deployment revision, seconds and pass or fail.
Leave callback URLs, network exports, account details and workspace content
out of the shared record.

## Seven days of usage


1. In Railway workspace settings open **Usage** and select the FlowPilot
   project. Check the current plan and remaining allowance before starting.
   Choose a seven-day period inside one billing cycle.
2. At the start and seven days later at the same UTC time, record the billing
   period and the **current** cumulative resource charge for the app and for
   PostgreSQL, including its volume charges. An authorized operator can also
   read the service breakdown with
   `railway usage projects --project 'FlowPilot' --period current`. If another
   project has the same name, supply the pilot project ID.
   [Railway project usage](https://docs.railway.com/projects/project-usage) ·
   [Railway CLI usage](https://docs.railway.com/cli/usage)
3. Check that both snapshots have the same billing period start and contain
   both services. Subtract the first app amount from the last app amount,
   then do the same for PostgreSQL. Add the two differences. For example,
   synthetic readings of $0.10 to $0.17 for the app and $0.28 to $0.43 for
   PostgreSQL add up to $0.22 for those seven days. Keep projections,
   subscriptions and credits separate. If the billing counter resets or
   either service total is missing, the comparison is incomplete.
4. Keep the observation dates, both service totals, the combined difference,
   and whether deployment or traffic changed during the week in the operator's
   private pilot notes. Publish only the evidence needed for the pilot decision.

## Verification

Seven local tests passed across the public checker with mocked HTTPS responses
and the sign-in, workspace selection and smoke workflows with synthetic HTTPS
identity, Chromium and disposable PostgreSQL. A separate check confirmed that
the PowerShell stopwatch captures elapsed time on a command failure and that
the sample usage calculation yields $0.22.

### Live signed-in trials on 2026-12-06 UTC

Three fresh Edge 158.0.4370.61 sessions used the synthetic pilot account on
Railway revision `90acad71`. The timer started on submission of **Continue
sign-in** and stopped when the workspace selector was visible, enabled, and
contained an enabled workspace option. The operator completed the three
workspace checks and signed out between trials.

| Start time (UTC) | Result | Seconds |
| --- | --- | ---: |
| 05:34:59.643 | Pass | 1.217 |
| 05:35:36.215 | Pass | 0.877 |
| 05:36:01.694 | Pass | 0.914 |

The median was **0.914 seconds** on this browser, device and network.
Credential entry occurred before timing began. The usage comparison was closed
on 2026-12-14 under [FP-044](../STATUS.md#resolved-setup-and-behavior-issues): about $0.016 per day
after 13.9 days, against $0.0185 at the baseline.

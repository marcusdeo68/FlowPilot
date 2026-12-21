# 0124 - Railway sleep, cold start and usage

## What changed

`python -m flowpilot_api.measure_railway <origin>` times a few spaced, public,
credential-free GETs to the pilot and prints, for each, the UTC time, status and
milliseconds, then the first request against the median of the rest. It replaces the
timing half of [0080](0080-pilot-measurements.md), whose PowerShell stopwatch wrapped the
whole `check_railway` process and so counted Python and `uv` startup as latency.

This note also records the first measurements against the Railway
[Free plan](https://docs.railway.com/pricing/free-plan) limits, ahead of the trial ending.

## Request path

Each sample opens a new HTTPS connection to the `*.up.railway.app` host, sends
`GET /api/v2/session` with no cookie, reads and discards the body, and closes. The app
answers 401 before touching PostgreSQL, so the sample measures waking the app, not the
database. The origin check is the same as `check_railway` (HTTPS, hosted
`BrowserConfig`, Railway host); anything else is refused before a connection opens.
Samples are 2 to 10, spaced 1 to 60 seconds apart (defaults 4 and 5), so a run cannot
become a load test.

## Why it is built this way

- **HTTP time only.** `perf_counter` starts after the connection object is made and stops
  after the body is drained, so interpreter startup is excluded.
- **Nothing private is printed.** Status and timing only; an error is reported by its
  class (`TimeoutError`, "TLS certificate verification failed"), never its message, which
  can contain addresses.
- **A wake is a result.** Railway may answer 502 while waking (0035); that sample is
  reported and the exit code is 1, with no traceback.
- **It does not say "asleep".** A first request at least three times the later median and
  at least 2 seconds is labelled "slow first request". Sleep is shown by configuration,
  not by timing.
- **Only answers are timings.** A failed sample (any status but 401, or an error) is
  printed but left out of the first and median figures, which then read "failed".
- **Same environment as `check_railway`.** The module itself uses only the standard
  library, but it reuses `BrowserConfig` for the origin rule, so it runs in the project
  environment, like `check_railway`.

## Results, 2026-12-21

Sleep: the Railway environment config shows `deploy.sleepApplication: true` for the
FlowPilot service; Postgres has no sleep setting (read-only
`railway environment config --json`).

Cold start, after the app had been idle (four samples, 5 s apart):

| Sample | Status | ms |
| --- | --- | --- |
| 1 | 401 | 9312.7 |
| 2 | 401 | 256.8 |
| 3 | 401 | 165.9 |
| 4 | 401 | 202.6 |

The first request took 9.3 s; later ones had a median of 0.2 s. The 0080 "warm" figures
were 2.4 s and 2.9 s for the whole check. That check also started Python and made five
requests one after another, which likely explains the gap; the old method was not rerun
the same day to confirm it.

Usage and Free-plan limits (read-only `railway usage` and `railway metrics`; raw output
kept untracked in `.tools/coordination/`):

| Measure | Reading | Free plan |
| --- | --- | --- |
| Project cost, Nov 30 to Dec 21 | $0.42 (memory $0.40, CPU $0.01, volume $0.01) | $5 of usage a month, no card |
| Projected month | about $0.59 ($0.4247 over 21.6 days, times 30) | |
| App memory, 4-minute readings | usually 0.13 to 0.21 GB; highest 0.33 GB during a deploy | 0.5 GB per service |
| App memory, hourly and 4-hour summaries | up to 0.45 GB (hourly) and 0.64 GB (4-hour) | 0.5 GB per service |
| Postgres memory | about 0.045 GB | 0.5 GB per service |
| Postgres volume | 118 MB | 0.5 GB volume |
| Services | 2 | 3 per project |

**Memory is unresolved.** The readings disagree: for 2026-12-15 the hourly summary
reports 0.45 GB at 06:00 and the 4-hour summary 0.64 GB, while the highest 4-minute
reading that whole day is 0.25 GB. Railway does not document how its summaries are
aggregated. The trial allows 1 GB, so whether a peak over 0.5 GB would cause a restart on
the Free plan has not been observed. Cost fits the Free plan with a wide margin; the
memory fit is unknown until the app runs under the 0.5 GB limit. Watch for restarts after
the switch.

## Example

```text
2026-12-21T20:36:36Z #1 /api/v2/session 401 9312.7 ms
2026-12-21T20:36:50Z #2 /api/v2/session 401 256.8 ms
(samples 3 and 4 omitted)
First request 9312.7 ms; later median 202.6 ms (slow first request)
```

## Validation

`tests/test_measure_railway.py` (18, no network): spaced anonymous GETs with closed
connections; failed samples left out of the summary; both slow-first thresholds and their edges; the later median (not the mean);
502, timeout, broken answer and TLS failure reported as results without their messages; other origins
and out-of-range samples or gaps refused before any request, also through the command (exit 2).

## Limitations

- One cold run. Idle time is uncontrolled: any visitor, tester or check resets it.
- The database wake is not measured. The anonymous GET used here does not touch
  PostgreSQL. Starting a sign-in does, but it writes a row, so this tool does not use it;
  a signed-in trial ([0080](0080-pilot-measurements.md)) is the way to see it.
- Railway says databases on the Free plan sleep too, so after the switch the first
  signed-in request may wait for both the app and PostgreSQL.
- The Free plan stops services when its $5 is used up; at current use that is far off, but
  heavier pilot use or a memory spike over 0.5 GB would stop or restart the app.
- Railway's docs say the trial does not move to the Free plan by itself: switch on the
  Plans page, then redeploy.

## Next

Switch the workspace to the Free plan before the trial ends and redeploy; then repeat one
cold run and a usage reading, and check the deployment for memory restarts.

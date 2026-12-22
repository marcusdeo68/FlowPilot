"""Time a few spaced, public, credential-free GETs to a deployed Railway pilot.

Measures HTTP time only (connect, request, response, body drain), so interpreter
startup is not counted. Prints status and milliseconds per request; never bodies,
headers, cookies or exception text.
"""

import argparse
import http.client
import ssl
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from flowpilot_api.browser_sessions import BrowserConfig

# The anonymous session check reaches the app but not the database (no cookie, 401).
PATH = "/api/v2/session"
EXPECTED = 401
TIMEOUT_SECONDS = 15
MAX_SAMPLES = 10
SLOW_FACTOR = 3
SLOW_FLOOR_MS = 2000


@dataclass(frozen=True)
class Sample:
    at: str
    status: int | None
    error: str | None
    ms: float


def _host(origin: str) -> str:
    host = BrowserConfig(origin, hosted=True).authority
    if not host.endswith(".up.railway.app"):
        raise ValueError("Use the public Railway HTTPS origin")
    return host


def _one(host: str, clock: Callable[[], float]) -> Sample:
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    connection = http.client.HTTPSConnection(host, timeout=TIMEOUT_SECONDS)
    started = clock()
    status = error = None
    try:
        connection.request("GET", PATH)
        response = connection.getresponse()
        response.read()
        status = response.status
    except (OSError, http.client.HTTPException) as exc:
        error = (
            "TLS certificate verification failed"
            if isinstance(exc, ssl.SSLCertVerificationError)
            else type(exc).__name__
        )
    finally:
        elapsed = (clock() - started) * 1000
        connection.close()
    return Sample(at, status, error, round(elapsed, 1))


def measure(
    origin: str,
    samples: int,
    gap_seconds: float,
    *,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> list[Sample]:
    clock = clock or time.perf_counter
    sleep = sleep or time.sleep
    host = _host(origin)
    if not 2 <= samples <= MAX_SAMPLES:
        raise ValueError(f"samples must be between 2 and {MAX_SAMPLES}")
    if not 1 <= gap_seconds <= 60:
        raise ValueError("gap-seconds must be between 1 and 60")
    taken = []
    for index in range(samples):
        if index:
            sleep(gap_seconds)
        taken.append(_one(host, clock))
    return taken


def summary(taken: Sequence[Sample]) -> dict[str, float | bool | None]:
    """First against later timings, counting only expected answers as latencies."""
    ok = [sample.status == EXPECTED for sample in taken]
    first = taken[0].ms if ok[0] else None
    later = [sample.ms for sample, good in zip(taken[1:], ok[1:], strict=True) if good]
    warm = statistics.median(later) if later else None
    slow = (
        first is not None
        and warm is not None
        and first >= SLOW_FACTOR * warm
        and first >= SLOW_FLOOR_MS
    )
    return {"first_ms": first, "warm_median_ms": warm, "slow_first": slow}


def _ms(value: float | bool | None) -> str:
    return "failed" if value is None else f"{value:.1f} ms"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="Canonical https://<service>.up.railway.app origin")
    parser.add_argument("--samples", type=int, default=4)
    parser.add_argument("--gap-seconds", type=float, default=5)
    args = parser.parse_args(argv)
    try:
        taken = measure(args.origin, args.samples, args.gap_seconds)
    except ValueError as exc:
        parser.error(str(exc))
    for index, sample in enumerate(taken, 1):
        result = sample.error or str(sample.status)
        print(f"{sample.at} #{index} {PATH} {result} {sample.ms:.1f} ms")
    found = summary(taken)
    label = " (slow first request)" if found["slow_first"] else ""
    print(
        f"First request {_ms(found['first_ms'])}; "
        f"later median {_ms(found['warm_median_ms'])}{label}"
    )
    return 0 if all(sample.status == EXPECTED for sample in taken) else 1


if __name__ == "__main__":
    raise SystemExit(main())

import http.client

import pytest
from flowpilot_api import measure_railway

ORIGIN = "https://flowpilot-test.up.railway.app"


reads: list[bool] = []


def fake(monkeypatch, outcomes, durations):
    """Each connection returns the next outcome; the clock advances by the next duration."""
    calls, closed, slept = [], [], []
    reads.clear()
    ticks = iter(durations)
    state = {"t": 0.0}

    def clock():
        return state["t"]

    class Response:
        def __init__(self, status):
            self.status = status

        def read(self):
            reads.append(True)
            return b"secret-body"

    class Connection:
        def __init__(self, host, *, timeout):
            assert (host, timeout) == ("flowpilot-test.up.railway.app", 15)

        def request(self, method, path, *args, **kwargs):
            assert (method, path, args, kwargs) == ("GET", "/api/v2/session", (), {})
            calls.append(path)

        def getresponse(self):
            state["t"] += next(ticks) / 1000
            outcome = outcomes[len(calls) - 1]
            if isinstance(outcome, BaseException):
                raise outcome
            return Response(outcome)

        def close(self):
            closed.append(True)

    monkeypatch.setattr(measure_railway.http.client, "HTTPSConnection", Connection)
    monkeypatch.setattr(measure_railway.time, "perf_counter", clock)
    monkeypatch.setattr(measure_railway.time, "sleep", slept.append)
    return calls, closed, slept


def test_times_spaced_anonymous_gets_and_labels_a_slow_first_request(monkeypatch, capsys):
    calls, closed, slept = fake(monkeypatch, [401] * 4, [6400, 300, 200, 250])
    assert measure_railway.main([ORIGIN, "--samples", "4", "--gap-seconds", "5"]) == 0
    assert len(calls) == len(closed) == len(reads) == 4 and slept == [5, 5, 5]
    out = capsys.readouterr().out
    assert "#1 /api/v2/session 401 6400.0 ms" in out
    assert "First request 6400.0 ms; later median 250.0 ms (slow first request)" in out
    assert "secret-body" not in out and "asleep" not in out.lower()


@pytest.mark.parametrize(
    ("durations", "slow"),
    [
        ([1900, 100, 100], False),  # three times slower but under two seconds
        ([2999, 1000, 1000], False),  # over two seconds but under three times
        ([3000, 1000, 1000], True),
        ([300, 6000, 100], False),  # a slow later request is not a slow first one
    ],
)
def test_slow_first_needs_both_thresholds(monkeypatch, durations, slow):
    fake(monkeypatch, [401] * 3, durations)
    taken = measure_railway.measure(ORIGIN, 3, 1)
    assert measure_railway.summary(taken)["slow_first"] is slow


@pytest.mark.parametrize(
    ("durations", "median"),
    [([500, 100, 300], 200), ([500, 100, 200, 900], 200)],  # even count; not the mean (400)
)
def test_later_requests_are_summed_up_by_their_median(monkeypatch, durations, median):
    fake(monkeypatch, [401] * len(durations), durations)
    taken = measure_railway.measure(ORIGIN, len(durations), 1)
    assert measure_railway.summary(taken)["warm_median_ms"] == median


def test_a_broken_answer_is_a_result_named_by_class(monkeypatch, capsys):
    fake(monkeypatch, [401, http.client.BadStatusLine("private line")], [100, 100])
    assert measure_railway.main([ORIGIN, "--samples", "2"]) == 1
    out = capsys.readouterr().out
    assert "#2 /api/v2/session BadStatusLine" in out and "private line" not in out


def test_wake_errors_are_results_not_crashes(monkeypatch, capsys):
    import ssl

    fake(
        monkeypatch,
        [502, TimeoutError("host 10.0.0.1"), ssl.SSLCertVerificationError("detail"), 401],
        [7000, 15000, 5000, 100],
    )
    assert measure_railway.main([ORIGIN, "--gap-seconds", "1"]) == 1
    out = capsys.readouterr().out
    assert "#1 /api/v2/session 502" in out and "#2 /api/v2/session TimeoutError" in out
    assert "TLS certificate verification failed" in out
    # Failed samples are not latencies, or the later median would be 5000: no first figure, no slow-first label.
    assert "First request failed; later median 100.0 ms\n" in out
    assert "10.0.0.1" not in out and "detail" not in out and "Traceback" not in out


@pytest.mark.parametrize(
    "origin",
    ["http://flowpilot-test.up.railway.app", "https://example.test", "https://x.railway.app"],
)
def test_other_origins_are_refused_before_any_request(monkeypatch, origin):
    calls, _, _ = fake(monkeypatch, [], [])
    with pytest.raises(ValueError):
        measure_railway.measure(origin, 3, 1)
    assert calls == []


@pytest.mark.parametrize(
    "args",
    [
        ["--samples", "1"],
        ["--samples", "11"],
        ["--gap-seconds", "0"],
        ["--gap-seconds", "61"],
        ["--gap-seconds", "nan"],
    ],
)
def test_bounds_are_usage_errors(monkeypatch, args):
    calls, _, _ = fake(monkeypatch, [], [])
    with pytest.raises(SystemExit) as exit_:
        measure_railway.main([ORIGIN, *args])
    assert exit_.value.code == 2 and calls == []


def test_a_bad_origin_is_a_usage_error_through_the_command(monkeypatch, capsys):
    calls, _, _ = fake(monkeypatch, [], [])
    with pytest.raises(SystemExit) as exit_:
        measure_railway.main(["https://example.test"])
    assert exit_.value.code == 2 and calls == []
    assert "Railway" in capsys.readouterr().err

"""Sorted work page cursors without a database (0070)."""

import re
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from flowpilot_api.work_cursor import (
    CURSOR_MAX_LENGTH,
    CURSOR_PATTERN,
    InvalidPageCursor,
    decode,
    encode,
    filter_fingerprint,
    priority_rank,
)

WS = UUID("6f1c1a52-1111-4a5b-8c9d-0123456789ab")
ID = UUID("0a1b2c3d-4e5f-4a6b-8c7d-8e9fa0b1c2d3")
CREATED = datetime(2026, 12, 1, 9, 30, 15, 123456, tzinfo=UTC)
FILTERS = {"visibility": None, "task_status": None, "project_id": None, "priority": None, "q": ""}


def fingerprint(sort="due", workspace=WS, **changes):
    return filter_fingerprint(workspace, sort, **{**FILTERS, **changes})


def cursor(sort="due", *, fp=None, priority=None, due=None, created=CREATED, work_id=ID):
    return encode(
        sort,
        fp or fingerprint(sort),
        priority=priority,
        due_date=due,
        created_at=created,
        work_id=work_id,
    )


@pytest.mark.parametrize("due", [None, date(1, 1, 1), date(2027, 1, 31), date(9999, 12, 31)])
@pytest.mark.parametrize(
    "created",
    [
        datetime(1970, 1, 1, tzinfo=UTC),
        CREATED,
        datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
    ],
)
def test_due_cursor_round_trip(due, created):
    value = cursor(due=due, created=created)
    assert re.fullmatch(CURSOR_PATTERN, value)
    assert len(value) <= CURSOR_MAX_LENGTH
    position = decode(value, "due", fingerprint())
    assert position.priority_rank is None
    assert position.due_missing is (due is None)
    assert position.due_key == (due or date.max)
    assert position.created_at == created
    assert position.id == ID


@pytest.mark.parametrize(
    ("priority", "rank", "letter"),
    [("high", 0, "h"), ("normal", 1, "n"), (None, 1, "n"), ("low", 2, "l")],
)
def test_priority_cursor_round_trip(priority, rank, letter):
    fp = fingerprint("priority")
    value = cursor("priority", fp=fp, priority=priority, due=date(2027, 1, 31))
    assert value.startswith(f"p1.{fp}.{letter}.2027-01-31.")
    assert priority_rank(priority) == rank
    position = decode(value, "priority", fp)
    assert position.priority_rank == rank
    assert position.due_key == date(2027, 1, 31) and not position.due_missing
    assert position.created_at == CREATED and position.id == ID


def test_cursor_format_example():
    fp = fingerprint()
    created_us = 1796117415123456  # 2026-12-01T09:30:15.123456Z
    assert cursor() == f"d1.{fp}.-.{created_us}.{ID}"
    assert cursor(due=date(2027, 1, 31)) == f"d1.{fp}.2027-01-31.{created_us}.{ID}"


def test_fingerprint_is_deterministic_and_binds_every_field():
    base = fingerprint()
    assert base == fingerprint()
    assert re.fullmatch(r"[A-Za-z0-9_-]{16}", base)
    variants = [
        fingerprint(workspace=uuid4()),
        fingerprint("priority"),
        fingerprint(visibility="workspace"),
        fingerprint(visibility="private"),
        fingerprint(task_status="unfinished"),
        fingerprint(task_status="open"),
        fingerprint(project_id=uuid4()),
        fingerprint(priority="high"),
        fingerprint(priority="normal"),
        fingerprint(q="budget"),
        fingerprint(q="Budget"),
    ]
    assert len({base, *variants}) == len(variants) + 1
    # The term is compared after trimming, as the search itself does.
    assert fingerprint(q="  budget \t") == fingerprint(q="budget")
    assert fingerprint(q="   ") == base


def test_rejects_another_sort_or_fingerprint():
    due = cursor()
    with pytest.raises(InvalidPageCursor):
        decode(due, "priority", fingerprint("priority"))
    with pytest.raises(InvalidPageCursor):
        decode(due, "due", fingerprint(task_status="open"))
    priority = cursor("priority", fp=fingerprint("priority"), priority="high")
    with pytest.raises(InvalidPageCursor):
        decode(priority, "due", fingerprint("priority"))
    # A due-shaped cursor carrying the priority fingerprint is still the wrong sort.
    with pytest.raises(InvalidPageCursor):
        decode(cursor(fp=fingerprint("priority")), "priority", fingerprint("priority"))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c.replace(".2027-01-31.", ".2026-02-30."),
        lambda c: c.replace(".2027-01-31.", ".2027-13-01."),
        lambda c: c.replace(".2027-01-31.", ".0000-01-01."),
        lambda c: c.rsplit(".", 2)[0] + ".253402300800000000." + c.rsplit(".", 1)[1],
        lambda c: c.rsplit(".", 2)[0] + ".999999999999999999." + c.rsplit(".", 1)[1],
        lambda c: c.rsplit(".", 2)[0] + ".1234567890123456789." + c.rsplit(".", 1)[1],
        lambda c: c.rsplit(".", 1)[0] + "." + str(ID).upper(),
        lambda c: c.rsplit(".", 1)[0] + "." + ID.hex,
        lambda c: c.rsplit(".", 1)[0] + ".{" + str(ID) + "}",
        lambda c: c + "\n",
        lambda c: c + ".",
        lambda c: " " + c,
        lambda c: c.replace("d1.", "d2.", 1),
        lambda c: c.replace("d1.", "D1.", 1),
        lambda c: c.replace(".2027-01-31.", ".٢027-01-31."),
        lambda c: c.replace(".2027-01-31.", ".2027-01-31.-"),
        lambda c: c.replace(".2027-01-31.", "."),
        lambda c: "",
        lambda c: "d1",
        lambda c: c[:-1] + "x" * (CURSOR_MAX_LENGTH + 1 - len(c)),
    ],
)
def test_rejects_malformed_or_meaningless_cursors(mutate):
    value = mutate(cursor(due=date(2027, 1, 31)))
    with pytest.raises(InvalidPageCursor):
        decode(value, "due", fingerprint())


def test_rejects_cursors_over_the_length_limit_before_parsing():
    value = cursor(due=date(2027, 1, 31))
    padded = value + "0" * (CURSOR_MAX_LENGTH + 1 - len(value))
    assert len(padded) == CURSOR_MAX_LENGTH + 1
    with pytest.raises(InvalidPageCursor):
        decode(padded, "due", fingerprint())


def test_the_last_representable_time_decodes_and_one_more_microsecond_does_not():
    last = cursor(created=datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC))
    assert ".253402300799999999." in last
    decode(last, "due", fingerprint())
    with pytest.raises(InvalidPageCursor):
        decode(last.replace(".253402300799999999.", ".253402300800000000."), "due", fingerprint())


def test_invalid_page_cursor_is_a_value_error():
    assert issubclass(InvalidPageCursor, ValueError)

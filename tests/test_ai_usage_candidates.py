"""Migration 0035 (0123b): candidate counts on ai_usage, their checks and the downgrade."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.postgres


def plant(engine, user, *, outcome="proposed", counts=(1, 0, 0, 0)):
    proposed, duplicate, ungrounded, not_task = counts
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO ai_usage (id, user_id, request_id, settled_at, model,
                prompt_version, reserved_microusd, cost_microusd, outcome, proposed,
                skipped_duplicate, skipped_ungrounded, skipped_not_task)
            VALUES (:id, :user, :request, now(), 'claude-haiku-5-5', 'tasks-v1', 100,
                CASE WHEN CAST(:outcome AS varchar) IS NULL THEN NULL ELSE 50 END, :outcome, :proposed,
                :duplicate, :ungrounded, :not_task)"""),
            {
                "id": uuid4(),
                "user": user,
                "request": uuid4(),
                "outcome": outcome,
                "proposed": proposed,
                "duplicate": duplicate,
                "ungrounded": ungrounded,
                "not_task": not_task,
            },
        )


@pytest.mark.parametrize(
    ("outcome", "counts"),
    [
        ("proposed", (6, 0, 0, 0)),  # more candidates than a request may return
        ("proposed", (3, 1, 1, 1)),  # six in all
        ("proposed", (1, -1, 0, 0)),
        ("proposed", (1, None, 0, 0)),  # all four, or none
        ("proposed", (0, 1, 0, 0)),  # "proposed" with nothing proposed
        ("none", (1, 0, 0, 0)),  # "none" with a proposal
        ("invalid_output", (0, 0, 0, 0)),  # no candidates were judged
        ("provider_error", (0, 0, 0, 0)),
        (None, (0, 0, 0, 0)),  # unsettled
    ],
)
def test_impossible_counts_are_refused(setup, outcome, counts):
    service, _, _, users = setup
    with pytest.raises(IntegrityError, match="check constraint"):
        plant(service.engine, users["member"], outcome=outcome, counts=counts)


def test_a_running_request_cannot_carry_counts(setup):
    service, _, _, users = setup
    with (
        pytest.raises(IntegrityError, match="ai_usage_candidates_outcome"),
        service.engine.begin() as c,
    ):
        c.execute(
            text("""INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version,
                reserved_microusd, proposed, skipped_duplicate, skipped_ungrounded,
                skipped_not_task)
            VALUES (:id, :user, :request, 'claude-haiku-5-5', 'tasks-v1', 100, 1, 0, 0, 0)"""),
            {"id": uuid4(), "user": users["member"], "request": uuid4()},
        )


def test_possible_counts_are_kept(setup):
    service, _, _, users = setup
    plant(service.engine, users["member"], counts=(2, 1, 1, 1))
    plant(service.engine, users["member"], outcome="none", counts=(0, 2, 2, 1))
    plant(service.engine, users["member"], outcome="abstained", counts=(0, 0, 0, 0))
    plant(service.engine, users["member"], outcome="failed", counts=(None, None, None, None))
    with service.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM ai_usage")).scalar_one() == 4


def test_downgrade_is_refused_while_counts_exist(setup, pg):
    service, _, _, users = setup
    engine, config = pg
    plant(engine, users["member"], outcome="failed", counts=(None, None, None, None))
    with engine.begin() as c:  # rows without counts do not block it
        config.attributes["connection"] = c
        command.downgrade(config, "0034_ai_reply_consents")
        assert "proposed" not in {
            row[0]
            for row in c.execute(
                text("""SELECT column_name FROM information_schema.columns
                WHERE table_name='ai_usage' AND table_schema=current_schema()""")
            )
        }
        command.upgrade(config, "head")
    plant(engine, users["member"])
    with pytest.raises(DBAPIError, match="skipped-suggestion counts exist"), engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0034_ai_reply_consents")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM ai_usage")).scalar_one() == 2

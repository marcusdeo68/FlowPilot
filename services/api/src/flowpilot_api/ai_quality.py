"""A person's own AI quality report (0123): counts and money only, from existing ledgers.

Every number is read from data the app already keeps: `ai_usage` (one row per model
request), `proposal_events` and `task_proposals` (what happened to each suggestion), and
`reply_draft_events` (what happened to an AI-written reply). Each query is limited to the
signed-in person, and proposal and reply rows also to workspaces where that person is still
an active member. The report carries no text, titles, identifiers or workspace names, and
never the deployment's total spend, which includes other people's use.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.engine import Engine

from flowpilot_api.ai_reply_draft import REPLY_PROMPT_VERSION
from flowpilot_api.ai_suggestions import EMAIL_PROMPT_VERSION, PROMPT_VERSION, REFERENCE_PREFIX
from flowpilot_api.work_service import Principal

MAX_DAYS = 90  # ai_usage rows are purged after 90 days, so a longer window would mix sources.
OUTCOMES = (
    "proposed",
    "abstained",
    "none",
    "invalid_output",
    "unavailable",
    "misconfigured",
    "provider_error",
    "discarded",
    "failed",
    "unsettled",
)
# Report keys for each prompt version this release writes.
PROMPTS = {PROMPT_VERSION: "notes", EMAIL_PROMPT_VERSION: "email", REPLY_PROMPT_VERSION: "replies"}

_ACTIVE = """EXISTS (SELECT 1 FROM memberships m WHERE m.workspace_id={table}.workspace_id
    AND m.user_id=:me AND m.active)"""

_WINDOW = text("""
    SELECT u.id AS me, t.now AS end_at, t.now - make_interval(days => :days) AS start_at,
        date_trunc('month', t.now AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS month_at
    FROM (SELECT statement_timestamp() AS now) t
    LEFT JOIN users u ON u.issuer=:issuer AND u.subject=:subject
""")

_OUTCOMES = text("""
    SELECT prompt_version, COALESCE(outcome, 'unsettled') AS outcome, count(*) AS n
    FROM ai_usage WHERE user_id=:me AND created_at >= :start
    GROUP BY 1, 2
""")

# A request not yet settled still holds its reservation, as in the budget check.
_COST_AND_LATENCY = text("""
    SELECT
        COALESCE(sum(CASE WHEN settled_at IS NULL THEN reserved_microusd
            ELSE COALESCE(cost_microusd, 0) END) FILTER (WHERE created_at >= :start), 0)
            AS window_cost,
        COALESCE(sum(CASE WHEN settled_at IS NULL THEN reserved_microusd
            ELSE COALESCE(cost_microusd, 0) END) FILTER (WHERE created_at >= :month), 0)
            AS month_cost,
        count(*) FILTER (WHERE created_at >= :start AND latency_ms IS NOT NULL) AS timed,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)
            FILTER (WHERE created_at >= :start AND latency_ms IS NOT NULL) AS p50,
        percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
            FILTER (WHERE created_at >= :start AND latency_ms IS NOT NULL) AS p95
    FROM ai_usage WHERE user_id=:me AND created_at >= LEAST(:start, :month)
""")

# What became of each request's candidates (0123b). A settled note or email request
# without counts (made before 0035) is "unknown", never zero.
_CANDIDATES = text("""
    SELECT prompt_version,
        count(*) FILTER (WHERE proposed IS NOT NULL) AS counted,
        count(*) FILTER (WHERE proposed IS NULL
            AND outcome IN ('proposed', 'none', 'abstained')) AS unknown,
        COALESCE(sum(proposed), 0) AS proposed,
        COALESCE(sum(skipped_duplicate), 0) AS duplicate,
        COALESCE(sum(skipped_ungrounded), 0) AS ungrounded,
        COALESCE(sum(skipped_not_task), 0) AS not_task
    FROM ai_usage
    WHERE user_id=:me AND created_at >= :start AND prompt_version IN (:notes, :email)
    GROUP BY prompt_version
""")

# Suggestions made in the window, with what has happened to them since. An email suggestion
# has a candidate number; a suggestion from pasted text has a source whose reference names a
# request this person really made (the reference alone can be typed by hand).
_SUGGESTIONS = text(f"""
    WITH made AS (
        SELECT p.workspace_id, p.id, p.state, e.created_at AS suggested_at,
            CASE WHEN p.candidate > 0 THEN 'email' ELSE 'notes' END AS kind
        FROM proposal_events e
        JOIN task_proposals p ON p.workspace_id=e.workspace_id AND p.id=e.proposal_id
        JOIN source_items s ON s.workspace_id=p.workspace_id AND s.id=p.source_id
        WHERE e.operation='suggested' AND e.actor_id=:me AND p.owner_id=:me
            AND e.created_at >= :start AND {_ACTIVE.format(table="p")}
            AND (p.candidate > 0 OR (
                s.note_id IS NULL
                AND s.reference ~ '^{REFERENCE_PREFIX}[0-9a-f-]{{36}}:[0-9]+$'
                AND EXISTS (SELECT 1 FROM ai_usage g WHERE g.user_id=:me
                    AND g.request_id::text = substr(s.reference, {len(REFERENCE_PREFIX) + 1}, 36))
            ))
    )
    SELECT made.kind,
        count(*) AS created,
        count(*) FILTER (WHERE made.state='accepted') AS accepted,
        count(*) FILTER (WHERE made.state='dismissed') AS dismissed,
        count(*) FILTER (WHERE made.state='pending_review') AS pending,
        count(*) FILTER (WHERE EXISTS (SELECT 1 FROM proposal_events c
            WHERE c.workspace_id=made.workspace_id AND c.proposal_id=made.id
            AND c.operation='corrected')) AS edited,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM d.at - made.suggested_at))
            FILTER (WHERE d.at IS NOT NULL) AS median_seconds
    FROM made
    LEFT JOIN LATERAL (SELECT min(x.created_at) AS at FROM proposal_events x
        WHERE x.workspace_id=made.workspace_id AND x.proposal_id=made.id
        AND x.operation IN ('accepted', 'dismissed')) d ON true
    GROUP BY made.kind
""")

# Replies the AI first filled in the window, and what the person did after.
_REPLIES = text(f"""
    WITH filled AS (
        SELECT workspace_id, draft_id, min(occurred_at) AS at FROM reply_draft_events
        WHERE user_id=:me AND operation='ai_filled' AND {_ACTIVE.format(table="reply_draft_events")}
        GROUP BY workspace_id, draft_id
        HAVING min(occurred_at) >= :start
    )
    SELECT count(*) AS filled,
        count(*) FILTER (WHERE EXISTS (SELECT 1 FROM reply_draft_events r
            WHERE r.workspace_id=filled.workspace_id AND r.draft_id=filled.draft_id
            AND r.operation='edited' AND r.occurred_at > filled.at)) AS edited,
        count(*) FILTER (WHERE EXISTS (SELECT 1 FROM reply_draft_events r
            WHERE r.workspace_id=filled.workspace_id AND r.draft_id=filled.draft_id
            AND r.operation='approved' AND r.occurred_at > filled.at)) AS approved,
        count(*) FILTER (WHERE EXISTS (SELECT 1 FROM reply_draft_events r
            WHERE r.workspace_id=filled.workspace_id AND r.draft_id=filled.draft_id
            AND r.operation='saved' AND r.occurred_at > filled.at)) AS saved
    FROM filled
""")


def _seconds(value: Any) -> int | None:
    return None if value is None else round(value)


def _suggestion_counts(row: Any = None) -> dict[str, Any]:
    return {
        "created": int(row["created"]) if row else 0,
        "accepted": int(row["accepted"]) if row else 0,
        "dismissed": int(row["dismissed"]) if row else 0,
        "pending": int(row["pending"]) if row else 0,
        "edited_before_decision": int(row["edited"]) if row else 0,
        "median_seconds_to_decision": _seconds(row["median_seconds"]) if row else None,
    }


def _candidate_counts(row: Any = None) -> dict[str, Any]:
    counts = {
        key: int(row[key]) if row else 0
        for key in ("proposed", "duplicate", "ungrounded", "not_task")
    }
    total = sum(counts.values())
    return {
        "requests_counted": int(row["counted"]) if row else 0,
        "requests_unknown": int(row["unknown"]) if row else 0,
        "candidates": total,
        **counts,
        **{
            f"{key}_rate": round(counts[key] / total, 3) if total else None
            for key in ("duplicate", "ungrounded", "not_task")
        },
    }


def _measure(c: Connection, me: Any, start: datetime, month: datetime) -> dict[str, Any]:
    params = {"me": me, "start": start, "month": month}
    requests = {name: dict.fromkeys(OUTCOMES, 0) for name in PROMPTS.values()}
    for row in c.execute(_OUTCOMES, params).mappings():
        name = PROMPTS.get(row["prompt_version"])
        if name is not None:  # A retired prompt's rows are not reported.
            requests[name][row["outcome"]] = int(row["n"])
    money = c.execute(_COST_AND_LATENCY, params).mappings().one()
    made = {row["kind"]: row for row in c.execute(_SUGGESTIONS, params).mappings()}
    replies = c.execute(_REPLIES, params).mappings().one()
    found = {
        row["prompt_version"]: row
        for row in c.execute(
            _CANDIDATES, params | {"notes": PROMPT_VERSION, "email": EMAIL_PROMPT_VERSION}
        ).mappings()
    }
    return {
        "requests": requests,
        "candidates": {
            "from_notes": _candidate_counts(found.get(PROMPT_VERSION)),
            "from_email": _candidate_counts(found.get(EMAIL_PROMPT_VERSION)),
        },
        "suggestions": {
            "from_notes": _suggestion_counts(made.get("notes")),
            "from_email": _suggestion_counts(made.get("email")),
        },
        "reply_drafts": {
            "ai_filled": int(replies["filled"]),
            "edited_after_fill": int(replies["edited"]),
            "approved_after_fill": int(replies["approved"]),
            "saved_after_fill": int(replies["saved"]),
        },
        "window_microusd": int(money["window_cost"]),
        "month_microusd": int(money["month_cost"]),
        "latency_ms": {
            "count": int(money["timed"]),
            "p50": _seconds(money["p50"]),
            "p95": _seconds(money["p95"]),
        },
    }


def _empty() -> dict[str, Any]:
    return {
        "requests": {name: dict.fromkeys(OUTCOMES, 0) for name in PROMPTS.values()},
        "candidates": {"from_notes": _candidate_counts(), "from_email": _candidate_counts()},
        "suggestions": {"from_notes": _suggestion_counts(), "from_email": _suggestion_counts()},
        "reply_drafts": {
            "ai_filled": 0,
            "edited_after_fill": 0,
            "approved_after_fill": 0,
            "saved_after_fill": 0,
        },
        "window_microusd": 0,
        "month_microusd": 0,
        "latency_ms": {"count": 0, "p50": None, "p95": None},
    }


def quality_report(
    engine: Engine, principal: Principal, days: int, monthly_budget_microusd: int
) -> dict[str, Any]:
    if not 1 <= days <= MAX_DAYS:
        raise ValueError("days must be between 1 and 90")
    with engine.connect() as c, c.begin():
        c.execute(text("SET TRANSACTION READ ONLY"))
        window = (
            c.execute(
                _WINDOW,
                {"days": days, "issuer": principal.issuer, "subject": principal.subject},
            )
            .mappings()
            .one()
        )
        me = window["me"]
        found = _empty() if me is None else _measure(c, me, window["start_at"], window["month_at"])
    return {
        "window": {
            "days": days,
            "start": window["start_at"].isoformat(),
            "end": window["end_at"].isoformat(),
        },
        "requests": found["requests"],
        "candidates": found["candidates"],
        "suggestions": found["suggestions"],
        "reply_drafts": found["reply_drafts"],
        "cost": {
            "currency": "USD",
            "window_microusd": found["window_microusd"],
            "this_month_microusd": found["month_microusd"],
            "monthly_budget_microusd": monthly_budget_microusd,
            # The budget is the deployment's, shared by everyone; only your spend is shown.
            "budget_is_shared": True,
        },
        "latency_ms": found["latency_ms"],
    }

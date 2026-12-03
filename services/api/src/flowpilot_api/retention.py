"""Delete sign-in and session records once they are past retention.

Retention (owner decision, 2026-11-30): login transactions are deleted 7 days
after they expire; browser sessions and their audit 30 days after they end.
The database trigger from migration 0016 refuses to delete anything younger.
AI suggestion usage records are deleted 90 days after they were created.
Write-limit counters are deleted 2 days after their day window started.
"""

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

BATCH = 100

# statement_timestamp() is stable, so the expires_at index bounds the login
# scan. The session filter cannot use an index; retention keeps that table
# small. The trigger uses the later clock_timestamp(), so every selected row
# also passes it.
_OLD_LOGINS = """SELECT id FROM login_transactions
    WHERE expires_at < statement_timestamp() - interval '7 days'
    ORDER BY expires_at LIMIT :batch"""
_OLD_SESSIONS = """SELECT id FROM browser_sessions
    WHERE LEAST(COALESCE(revoked_at, 'infinity'::timestamptz), to_timestamp(expires_at))
          < statement_timestamp() - interval '30 days'
    ORDER BY expires_at LIMIT :batch"""


def purge_expired(connection: Connection, *, batch: int = BATCH) -> dict[str, int]:
    """Delete up to ``batch`` old login transactions and sessions, with their audit."""
    if not 1 <= batch <= 10_000:
        raise ValueError("Batch must be between 1 and 10000")
    deleted_logins = deleted_sessions = 0
    logins = connection.execute(text(_OLD_LOGINS), {"batch": batch}).scalars().all()
    if logins:
        connection.execute(
            text("DELETE FROM login_transaction_audit WHERE transaction_id = ANY(:ids)"),
            {"ids": logins},
        )
        deleted_logins = connection.execute(
            text("DELETE FROM login_transactions WHERE id = ANY(:ids)"), {"ids": logins}
        ).rowcount
    sessions = connection.execute(text(_OLD_SESSIONS), {"batch": batch}).scalars().all()
    if sessions:
        connection.execute(
            text("DELETE FROM browser_session_audit WHERE session_id = ANY(:ids)"),
            {"ids": sessions},
        )
        deleted_sessions = connection.execute(
            text("DELETE FROM browser_sessions WHERE id = ANY(:ids)"), {"ids": sessions}
        ).rowcount
    return {"login_transactions": deleted_logins, "browser_sessions": deleted_sessions}


_OLD_AI_USAGE = """SELECT id FROM ai_usage
    WHERE created_at < statement_timestamp() - interval '90 days'
    ORDER BY created_at LIMIT :batch"""


def purge_ai_usage(connection: Connection, *, batch: int = BATCH) -> int:
    """Delete up to ``batch`` AI usage records older than 90 days (decision 0035).

    Separate from ``purge_expired`` so its counts stay the sign-in records only.
    Each AI suggestion request also runs a small batch.
    """
    if not 1 <= batch <= 10_000:
        raise ValueError("Batch must be between 1 and 10000")
    ids = connection.execute(text(_OLD_AI_USAGE), {"batch": batch}).scalars().all()
    if not ids:
        return 0
    return connection.execute(
        text("DELETE FROM ai_usage WHERE id = ANY(:ids)"), {"ids": ids}
    ).rowcount


def purge_ai_usage_all(engine: Engine, *, batch: int = 1000) -> int:
    """Operator helper: purge AI usage in batches until none is past retention."""
    total = 0
    while True:
        with engine.begin() as connection:
            deleted = purge_ai_usage(connection, batch=batch)
        total += deleted
        if not deleted:
            return total


_OLD_WRITE_LIMITS = """SELECT issuer, subject FROM write_rate_limits
    WHERE day_start < statement_timestamp() - interval '2 days'
    ORDER BY day_start LIMIT :batch"""


def purge_write_limits(connection: Connection, *, batch: int = BATCH) -> int:
    """Delete up to ``batch`` write-limit counters whose day window started over 2 days ago.

    Such a row no longer limits anything; the next write starts fresh windows
    (decision 0038). A row written again since the select keeps its new windows.
    """
    if not 1 <= batch <= 10_000:
        raise ValueError("Batch must be between 1 and 10000")
    keys = connection.execute(text(_OLD_WRITE_LIMITS), {"batch": batch}).all()
    if not keys:
        return 0
    return connection.execute(
        text("""DELETE FROM write_rate_limits
            WHERE (issuer, subject) IN (
                SELECT * FROM unnest(CAST(:issuers AS text[]), CAST(:subjects AS text[])))
            AND day_start < statement_timestamp() - interval '2 days'"""),
        {"issuers": [key.issuer for key in keys], "subjects": [key.subject for key in keys]},
    ).rowcount


def purge_write_limits_all(engine: Engine, *, batch: int = 1000) -> int:
    """Operator helper: purge write-limit counters in batches until none is stale."""
    total = 0
    while True:
        with engine.begin() as connection:
            deleted = purge_write_limits(connection, batch=batch)
        total += deleted
        if not deleted:
            return total


def purge_all(engine: Engine, *, batch: int = 1000) -> dict[str, int]:
    """Operator helper: purge in batches until nothing past retention remains."""
    totals = {"login_transactions": 0, "browser_sessions": 0}
    while True:
        try:
            with engine.begin() as connection:
                deleted = purge_expired(connection, batch=batch)
        except IntegrityError:
            # A sign-out raced this batch and added audit to an old session;
            # the batch rolled back, so retry once with fresh rows.
            with engine.begin() as connection:
                deleted = purge_expired(connection, batch=batch)
        for key, value in deleted.items():
            totals[key] += value
        if not any(deleted.values()):
            return totals

"""Delete sign-in and session records once they are past retention.

Retention (owner decision, 2026-11-30): login transactions are deleted 7 days
after they expire; browser sessions and their audit 30 days after they end.
The database trigger from migration 0016 refuses to delete anything younger.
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

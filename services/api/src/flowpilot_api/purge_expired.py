"""Operator command: delete sign-in and session records past retention.

    python -m flowpilot_api.purge_expired

Prints only counts. Sign-in starts also purge a small batch automatically, and
AI suggestion requests purge AI usage records older than 90 days. Write-limit
counters are deleted 2 days after their day window started. Pending connections are
deleted after a day and connection events after 365 days.
Imported emails that no task uses are deleted after 90 days, and the record that
a deleted email or calendar event was imported after 365 days.
Slack messages follow the email rules. Slack is also asked about every connection: if the
person removed the app there, their imported messages are deleted. Slack requires that
within 14 business days, so run this at least every two weeks while Slack is on.
The AI, write-limit and provider lines are printed only when some were deleted.
"""

import os
import sys

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.calendar_connections import CALENDAR
from flowpilot_api.calendar_import import purge_calendar_imports
from flowpilot_api.gmail_connections import GMAIL
from flowpilot_api.gmail_import import purge_gmail_imports_all
from flowpilot_api.provider_connections import purge_connection_records
from flowpilot_api.retention import purge_ai_usage_all, purge_all, purge_write_limits_all
from flowpilot_api.slack_connections import SLACK, SlackConnectionService
from flowpilot_api.slack_import import (
    count_active,
    expire_removed,
    forget_leftovers,
    purge_slack_imports_all,
)
from flowpilot_api.storage import create_database_engine


def _check_slack(engine: Engine) -> tuple[int, int] | None:
    """Connections ended and not checked, or None when the Slack settings are invalid.

    With Slack off, every remaining connection counts as not checked.
    """
    try:
        service = SlackConnectionService.from_environment(
            engine, os.environ.get("FLOWPILOT_BROWSER_ORIGIN")
        )
    except ValueError:
        return None
    return expire_removed(service) if service.enabled else (0, count_active(engine))


def main(argv: list[str] | None = None) -> int:
    if argv if argv is not None else sys.argv[1:]:
        print("This command takes no arguments.", file=sys.stderr)
        return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        totals = purge_all(engine)
        ai_usage = purge_ai_usage_all(engine)
        write_limits = purge_write_limits_all(engine)
        pending, events = purge_connection_records(engine, GMAIL.name)
        imports = purge_gmail_imports_all(engine)
        calendar = purge_connection_records(engine, CALENDAR.name)
        calendar_records = purge_calendar_imports(engine)
        slack = purge_connection_records(engine, SLACK.name)
        slack_imports = purge_slack_imports_all(engine)
        checked = _check_slack(engine)
        leftovers = forget_leftovers(engine)
    except SQLAlchemyError:
        print(
            "Could not purge. Check that the database is reachable and migrated, then retry.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    print(
        f"Deleted {totals['login_transactions']} sign-in record(s) and "
        f"{totals['browser_sessions']} session(s)."
    )
    if ai_usage:
        print(f"Deleted {ai_usage} AI usage record(s).")
    if write_limits:
        print(f"Deleted {write_limits} write-limit record(s).")
    if pending or events:
        print(
            f"Deleted {pending} pending Gmail connection(s) and {events} Gmail connection event(s)."
        )
    if any(imports.values()):
        print(
            f"Deleted {imports['sources']} imported Gmail source(s) and "
            f"{imports['records']} Gmail import record(s)."
        )
    if any(calendar) or calendar_records:
        print(
            f"Deleted {calendar[0]} pending Google Calendar connection(s), {calendar[1]} Google"
            f" Calendar connection event(s) and {calendar_records} imported-event record(s)."
        )
    if any(slack) or any(slack_imports.values()):
        print(
            f"Deleted {slack[0]} pending Slack connection(s), {slack[1]} Slack connection"
            f" event(s), {slack_imports['sources']} imported Slack source(s) and"
            f" {slack_imports['records']} Slack import record(s)."
        )
    if leftovers:
        print(f"Deleted {leftovers} Slack message(s) whose connection had already ended.")
    if checked is None:
        print("Slack settings are invalid; its connections were not checked.", file=sys.stderr)
        return 2
    ended, unchecked = checked
    if ended:
        print(f"Ended {ended} Slack connection(s) removed in Slack and deleted their messages.")
    if unchecked:
        print(
            f"Could not check {unchecked} Slack connection(s). Run this again later. If Slack"
            " is turned off, remove each one with delete_slack_data.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

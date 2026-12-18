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
within 14 business days, so run this at least every two weeks while Slack is on. A weekly
GitHub Actions job can start the same cleanup (maintenance_routes.py).
The AI, write-limit and provider lines are printed only when some were deleted.
"""

import os
import sys
from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.calendar_connections import CALENDAR
from flowpilot_api.calendar_import import purge_calendar_imports
from flowpilot_api.gmail_connections import GMAIL
from flowpilot_api.gmail_drafts import GMAIL_DRAFTS
from flowpilot_api.gmail_import import purge_gmail_imports_all
from flowpilot_api.provider_connections import purge_connection_records
from flowpilot_api.reply_drafts import purge_reply_events
from flowpilot_api.retention import purge_ai_usage_all, purge_all, purge_write_limits_all
from flowpilot_api.slack_connections import SLACK, SlackConnectionService
from flowpilot_api.slack_import import (
    count_active,
    expire_removed,
    forget_leftovers,
    purge_slack_imports_all,
)
from flowpilot_api.storage import create_database_engine


@dataclass(frozen=True)
class CleanupReport:
    """What one cleanup deleted."""

    sign_in: dict[str, int]
    ai_usage: int
    write_limits: int
    gmail: tuple[int, int]
    gmail_imports: dict[str, int]
    calendar: tuple[int, int]
    calendar_records: int
    slack: tuple[int, int]
    slack_imports: dict[str, int]
    checked: tuple[int, int] | None  # Slack connections ended, and not checked.
    leftovers: int
    drafts: tuple[int, int] = (0, 0)
    reply_events: int = 0

    @property
    def finished(self) -> bool:
        return self.checked is not None and self.checked[1] == 0


def run_cleanup(
    engine: Engine,
    slack_service: SlackConnectionService | None,
    *,
    slack_seconds: float | None = None,
) -> CleanupReport:
    """Delete everything past retention, then ask Slack about its connections.

    ``slack_service`` is None when its settings are invalid. With Slack off, every
    remaining connection counts as not checked.
    """
    return CleanupReport(
        sign_in=purge_all(engine),
        ai_usage=purge_ai_usage_all(engine),
        write_limits=purge_write_limits_all(engine),
        gmail=purge_connection_records(engine, GMAIL.name),
        gmail_imports=purge_gmail_imports_all(engine),
        calendar=purge_connection_records(engine, CALENDAR.name),
        calendar_records=purge_calendar_imports(engine),
        slack=purge_connection_records(engine, SLACK.name),
        slack_imports=purge_slack_imports_all(engine),
        checked=None
        if slack_service is None
        else expire_removed(slack_service, seconds=slack_seconds)
        if slack_service.enabled
        else (0, count_active(engine)),
        leftovers=forget_leftovers(engine),
        drafts=purge_connection_records(engine, GMAIL_DRAFTS.name),
        reply_events=purge_reply_events(engine),
    )


def _slack_service(engine: Engine) -> SlackConnectionService | None:
    try:
        return SlackConnectionService.from_environment(
            engine, os.environ.get("FLOWPILOT_BROWSER_ORIGIN")
        )
    except ValueError:
        return None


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
        report = run_cleanup(engine, _slack_service(engine))
    except SQLAlchemyError:
        print(
            "Could not purge. Check that the database is reachable and migrated, then retry.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    totals, imports, calendar = report.sign_in, report.gmail_imports, report.calendar
    slack, slack_imports = report.slack, report.slack_imports
    pending, events = report.gmail
    print(
        f"Deleted {totals['login_transactions']} sign-in record(s) and "
        f"{totals['browser_sessions']} session(s)."
    )
    if report.ai_usage:
        print(f"Deleted {report.ai_usage} AI usage record(s).")
    if report.write_limits:
        print(f"Deleted {report.write_limits} write-limit record(s).")
    if pending or events:
        print(
            f"Deleted {pending} pending Gmail connection(s) and {events} Gmail connection event(s)."
        )
    if any(imports.values()):
        print(
            f"Deleted {imports['sources']} imported Gmail source(s) and "
            f"{imports['records']} Gmail import record(s)."
        )
    if any(calendar) or report.calendar_records:
        print(
            f"Deleted {calendar[0]} pending Google Calendar connection(s), {calendar[1]} Google"
            f" Calendar connection event(s) and {report.calendar_records} imported-event record(s)."
        )
    if any(slack) or any(slack_imports.values()):
        print(
            f"Deleted {slack[0]} pending Slack connection(s), {slack[1]} Slack connection"
            f" event(s), {slack_imports['sources']} imported Slack source(s) and"
            f" {slack_imports['records']} Slack import record(s)."
        )
    if any(report.drafts) or report.reply_events:
        print(
            f"Deleted {report.drafts[0]} pending Gmail drafts connection(s), {report.drafts[1]}"
            f" Gmail drafts connection event(s) and {report.reply_events} reply event(s)."
        )
    if report.leftovers:
        print(f"Deleted {report.leftovers} Slack message(s) whose connection had already ended.")
    if report.checked is None:
        print("Slack settings are invalid; its connections were not checked.", file=sys.stderr)
        return 2
    ended, unchecked = report.checked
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

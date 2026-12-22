"""What the operator's ``delete_gmail_data`` and ``delete_calendar_data`` share (0117).

Rows are deleted first. When the provider is configured, the stored grant is then
revoked at the provider (best effort). Output never repeats the subject, an account or a
token.
"""

import argparse
import sys
from collections.abc import Callable
from typing import Protocol, TypeVar

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.identity import IdentityConfig
from flowpilot_api.provider_connections import ProviderSettings
from flowpilot_api.revoke_sessions import valid_subject


class Deleted(Protocol):
    @property
    def connections(self) -> int: ...
    @property
    def pending(self) -> int: ...
    @property
    def events(self) -> int: ...
    @property
    def imported(self) -> int: ...
    @property
    def revoked(self) -> bool: ...


D = TypeVar("D", bound=Deleted)


def run(
    argv: list[str] | None,
    *,
    command: str,
    label: str,
    records: str,
    company: str = "Google",
    where: str = "their Google Account",
    load_settings: Callable[[], ProviderSettings],
    create_engine: Callable[[], Engine],
    delete: Callable[[Engine, str, str, ProviderSettings], D],
    detail: Callable[[D], tuple[str, bool]] | None = None,
) -> int:
    """``detail`` returns one more line to print and whether the deletion finished."""
    parser = argparse.ArgumentParser(
        prog=f"python -m flowpilot_api.{command}",
        description=f"Delete the {label} connection records for one provider subject.",
    )
    parser.add_argument("--subject", required=True, help="Provider user ID, e.g. auth0|123")
    args = parser.parse_args(argv)
    if not valid_subject(args.subject):
        print("Invalid subject.", file=sys.stderr)
        return 2
    try:
        issuer = IdentityConfig.from_environment().issuer
    except (KeyError, ValueError):
        print("Identity settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except ValueError:
        print(f"{label} settings are invalid.", file=sys.stderr)
        return 2
    try:
        engine = create_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        deleted = delete(engine, issuer, args.subject, settings)
    except SQLAlchemyError:
        print(f"Could not delete {label} records: the database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(
        f"Deleted {deleted.connections} {label} connection(s), {deleted.pending} pending"
        f" connection(s), {deleted.events} connection event(s) and {deleted.imported}"
        f" {records} record(s)."
    )
    complete = True
    if detail is not None:
        line, complete = detail(deleted)
        print(line)
    if deleted.connections and settings.enabled:
        print(
            f"{company} confirmed the access was revoked."
            if deleted.revoked
            else f"{company} did not confirm revocation; the person can remove FlowPilot in"
            f" {where}."
        )
    elif deleted.connections:
        print(
            f"{label} is turned off here, so {company} was not asked to revoke the access. The"
            f" person can remove FlowPilot in {where}."
        )
    return 0 if complete else 1

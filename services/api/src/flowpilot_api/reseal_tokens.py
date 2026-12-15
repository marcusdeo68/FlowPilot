"""Operator command: seal every stored provider token with the first encryption key (0115).

Part of replacing a key. Follow "Replace the token encryption key" in
docs/PILOT_GUIDE.md; the order of the deployments matters. Run it in the running
container:
    python -m flowpilot_api.reseal_tokens

It works while the providers are switched off, can be stopped and repeated, and prints
only counts and key IDs.
"""

import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.provider_connections import reseal_tokens
from flowpilot_api.storage import create_database_engine
from flowpilot_api.token_crypto import ENVIRONMENT_NAME, TokenKeys


def main(argv: list[str] | None = None) -> int:
    if argv if argv is not None else sys.argv[1:]:
        print("This command takes no arguments.", file=sys.stderr)
        return 2
    try:
        keys = TokenKeys.from_environment()
    except ValueError:
        print(f"{ENVIRONMENT_NAME} is missing or invalid.", file=sys.stderr)
        return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        report = reseal_tokens(engine, keys)
    except SQLAlchemyError:
        print(
            "Could not finish: the database is busy or unavailable. Nothing is lost;"
            " keep every key and run this again.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    first = keys.active_id
    print(
        f"Re-sealed {report.resealed} token(s) with key {first}; {report.current} already used it."
    )
    removable = report.removable(keys)
    if removable is None:
        if report.unreadable:
            print(
                f"{report.unreadable} token(s) could not be opened with the configured keys."
                " Keep every key and restore the one that is missing.",
                file=sys.stderr,
            )
        else:
            print("An older key was used meanwhile. Run this again.", file=sys.stderr)
        return 1
    print(f"Every stored token opens with key {first}.")
    print(
        f"You can remove: {', '.join(removable)}." if removable else "No other key is configured."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

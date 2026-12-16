"""Operator command: delete one identity's Slack connection and imported messages.

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_slack_data --subject 'auth0|123'
"""

from sqlalchemy import Engine

from flowpilot_api.provider_connections import ProviderSettings
from flowpilot_api.provider_deletion import run
from flowpilot_api.slack_client import HttpSlackClient
from flowpilot_api.slack_connections import DeletedSlackData, SlackSettings, delete_for_subject
from flowpilot_api.storage import create_database_engine


def _delete(
    engine: Engine, issuer: str, subject: str, settings: ProviderSettings
) -> DeletedSlackData:
    client = (
        HttpSlackClient(settings.client_id, settings.client_secret) if settings.enabled else None
    )
    return delete_for_subject(engine, issuer, subject, keys=settings.keys, client=client)


def main(argv: list[str] | None = None) -> int:
    return run(
        argv,
        command="delete_slack_data",
        label="Slack",
        records="imported-message",
        company="Slack",
        where="Slack's app settings",
        load_settings=SlackSettings.from_environment,
        create_engine=lambda: create_database_engine(),
        delete=_delete,
    )


if __name__ == "__main__":
    raise SystemExit(main())

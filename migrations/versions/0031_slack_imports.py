"""Allow Slack connections and remember which messages were imported (0118).

``slack_imported_messages`` links one person's marked Slack message to the private source
made from it. It holds identifiers only. Deleting the source leaves a tombstone, so the
message is not imported again; ending the Slack connection deletes every row.
"""

from alembic import op

revision = "0031_slack_imports"
down_revision = "0030_email_suggestions"
branch_labels = None
depends_on = None

_GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
_CALENDAR = "https://www.googleapis.com/auth/calendar.events.owned.readonly"


def _checks(slack: bool):
    names = "'gmail', 'calendar'" + (", 'slack'" if slack else "")
    scope = " OR (provider = 'slack' AND scopes = 'reactions:read')" if slack else ""
    op.execute(f"""
        ALTER TABLE provider_connections
            DROP CONSTRAINT provider_connections_provider_check,
            DROP CONSTRAINT provider_connections_scopes_check,
            ADD CONSTRAINT provider_connections_provider_check CHECK (provider IN ({names})),
            ADD CONSTRAINT provider_connections_scopes_check CHECK (
                (provider = 'gmail' AND scopes = '{_GMAIL}')
                OR (provider = 'calendar' AND scopes = '{_CALENDAR}'){scope}
            )
    """)
    op.execute(f"""
        ALTER TABLE provider_connection_events
            DROP CONSTRAINT provider_connection_events_provider_check,
            ADD CONSTRAINT provider_connection_events_provider_check CHECK (provider IN ({names}))
    """)
    op.execute(f"""
        ALTER TABLE gmail_connect_transactions
            DROP CONSTRAINT gmail_connect_provider_check,
            ADD CONSTRAINT gmail_connect_provider_check CHECK (provider IN ({names}))
    """)


def upgrade():
    _checks(slack=True)
    op.execute("""
        CREATE TABLE slack_imported_messages (
            user_id uuid NOT NULL REFERENCES users (id),
            team_id varchar(32) NOT NULL CHECK (team_id ~ '^T[A-Z0-9]{2,30}$'),
            channel_id varchar(32) NOT NULL CHECK (channel_id ~ '^[CDG][A-Z0-9]{2,30}$'),
            message_ts varchar(17) NOT NULL CHECK (message_ts ~ '^[0-9]{10}[.][0-9]{6}$'),
            source_id uuid UNIQUE REFERENCES source_items (id) ON DELETE SET NULL,
            imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (user_id, team_id, channel_id, message_ts)
        )
    """)
    op.execute("CREATE INDEX ix_slack_imported_time ON slack_imported_messages (imported_at)")


def downgrade():
    op.execute(
        "LOCK TABLE provider_connections, provider_connection_events,"
        " gmail_connect_transactions, slack_imported_messages IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM slack_imported_messages)
                OR EXISTS (SELECT 1 FROM provider_connections
                    WHERE provider NOT IN ('gmail', 'calendar'))
                OR EXISTS (SELECT 1 FROM provider_connection_events
                    WHERE provider NOT IN ('gmail', 'calendar'))
            THEN
                RAISE EXCEPTION 'Cannot downgrade while Slack records exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DELETE FROM gmail_connect_transactions WHERE provider = 'slack'")
    op.execute("DROP TABLE slack_imported_messages")
    _checks(slack=False)

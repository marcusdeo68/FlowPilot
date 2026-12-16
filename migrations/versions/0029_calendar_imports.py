"""Allow Google Calendar connections and remember which events were imported (0117).

``calendar_imported_events`` links one person's Google event to the FlowPilot event
made from it and the version FlowPilot last wrote. Deleting the FlowPilot event by any
route clears the link and leaves the row as a tombstone, so it is not imported again.
``looked_up_at`` is when Google was last asked about an event missing from its list.
"""

from alembic import op

revision = "0029_calendar_imports"
down_revision = "0028_provider_connect"
branch_labels = None
depends_on = None

_GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
_CALENDAR = "https://www.googleapis.com/auth/calendar.events.owned.readonly"


def upgrade():
    op.execute(f"""
        ALTER TABLE provider_connections
            DROP CONSTRAINT provider_connections_provider_check,
            DROP CONSTRAINT provider_connections_scopes_check,
            ADD CONSTRAINT provider_connections_provider_check
                CHECK (provider IN ('gmail', 'calendar')),
            ADD CONSTRAINT provider_connections_scopes_check CHECK (
                (provider = 'gmail' AND scopes = '{_GMAIL}')
                OR (provider = 'calendar' AND scopes = '{_CALENDAR}')
            )
    """)
    op.execute("""
        ALTER TABLE provider_connection_events
            DROP CONSTRAINT provider_connection_events_provider_check,
            ADD CONSTRAINT provider_connection_events_provider_check
                CHECK (provider IN ('gmail', 'calendar'))
    """)
    op.execute("""
        ALTER TABLE gmail_connect_transactions
            DROP CONSTRAINT gmail_connect_provider_check,
            ADD CONSTRAINT gmail_connect_provider_check
                CHECK (provider IN ('gmail', 'calendar'))
    """)
    op.execute("""
        CREATE TABLE calendar_imported_events (
            user_id uuid NOT NULL REFERENCES users (id),
            event_id varchar(1024) NOT NULL CHECK (event_id ~ '^[!-~]+$'),
            work_id uuid UNIQUE REFERENCES work_items (id) ON DELETE SET NULL,
            work_version integer NOT NULL CHECK (work_version >= 1),
            imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            looked_up_at timestamptz,
            PRIMARY KEY (user_id, event_id)
        )
    """)
    op.execute("CREATE INDEX ix_calendar_imported_time ON calendar_imported_events (imported_at)")


def downgrade():
    op.execute(
        "LOCK TABLE provider_connections, provider_connection_events,"
        " gmail_connect_transactions, calendar_imported_events IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM calendar_imported_events)
                OR EXISTS (SELECT 1 FROM provider_connections WHERE provider <> 'gmail')
                OR EXISTS (SELECT 1 FROM provider_connection_events WHERE provider <> 'gmail')
            THEN
                RAISE EXCEPTION 'Cannot downgrade while Google Calendar records exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DELETE FROM gmail_connect_transactions WHERE provider <> 'gmail'")
    op.execute("DROP TABLE calendar_imported_events")
    op.execute(f"""
        ALTER TABLE provider_connections
            DROP CONSTRAINT provider_connections_provider_check,
            DROP CONSTRAINT provider_connections_scopes_check,
            ADD CONSTRAINT provider_connections_provider_check CHECK (provider = 'gmail'),
            ADD CONSTRAINT provider_connections_scopes_check CHECK (scopes = '{_GMAIL}')
    """)
    op.execute("""
        ALTER TABLE provider_connection_events
            DROP CONSTRAINT provider_connection_events_provider_check,
            ADD CONSTRAINT provider_connection_events_provider_check CHECK (provider = 'gmail')
    """)
    op.execute("""
        ALTER TABLE gmail_connect_transactions
            DROP CONSTRAINT gmail_connect_provider_check,
            ADD CONSTRAINT gmail_connect_provider_check CHECK (provider = 'gmail')
    """)

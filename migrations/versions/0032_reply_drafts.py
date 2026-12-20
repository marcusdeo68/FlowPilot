"""Allow a Gmail drafts connection, and keep approved reply drafts (0121a).

``reply_drafts`` holds one reply per imported email: its recipient, subject and body,
and where saving it in Gmail stands. It goes with its source. Approvals and events
cannot be changed, only deleted: approvals with their reply, events by the yearly
cleanup or a deletion. Events keep no content.
"""

from alembic import op

revision = "0032_reply_drafts"
down_revision = "0031_slack_imports"
branch_labels = None
depends_on = None

_GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
_CALENDAR = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"


def _checks(drafts: bool):
    names = "'gmail', 'calendar', 'slack'" + (", 'gmaildraft'" if drafts else "")
    scope = f" OR (provider = 'gmaildraft' AND scopes = '{_COMPOSE}')" if drafts else ""
    op.execute(f"""
        ALTER TABLE provider_connections
            DROP CONSTRAINT provider_connections_provider_check,
            DROP CONSTRAINT provider_connections_scopes_check,
            ADD CONSTRAINT provider_connections_provider_check CHECK (provider IN ({names})),
            ADD CONSTRAINT provider_connections_scopes_check CHECK (
                (provider = 'gmail' AND scopes = '{_GMAIL}')
                OR (provider = 'calendar' AND scopes = '{_CALENDAR}')
                OR (provider = 'slack' AND scopes = 'reactions:read'){scope}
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


def _append_only(table: str):
    op.execute(f"""CREATE TRIGGER {table}_no_edit BEFORE UPDATE ON {table}
        FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute(f"""CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_edit()""")


def upgrade():
    _checks(drafts=True)
    op.execute("""
        CREATE TABLE reply_drafts (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL,
            source_id uuid NOT NULL,
            owner_id uuid NOT NULL,
            gmail_message_id varchar(64) NOT NULL
                CHECK (gmail_message_id ~ '^[A-Za-z0-9]{1,64}$'),
            thread_id varchar(64) NOT NULL CHECK (thread_id ~ '^[A-Za-z0-9]{1,64}$'),
            account_email varchar(320) NOT NULL,
            to_address varchar(320) NOT NULL,
            reply_to_differs boolean NOT NULL,
            subject varchar(250) NOT NULL,
            in_reply_to varchar(1000),
            references_header varchar(2000) NOT NULL DEFAULT '',
            body text NOT NULL DEFAULT '' CHECK (length(body) <= 5000),
            body_origin varchar(10) NOT NULL DEFAULT 'person'
                CHECK (body_origin IN ('person', 'ai')),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            state varchar(10) NOT NULL DEFAULT 'editing' CHECK (state IN
                ('editing', 'approved', 'saving', 'saved', 'uncertain', 'failed')),
            marker char(32) NOT NULL UNIQUE CHECK (marker ~ '^[0-9a-f]{32}$'),
            approval_id uuid,
            attempts smallint NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            attempt_started_at timestamptz,
            idempotency_key uuid,
            last_outcome varchar(20),
            provider_draft_id varchar(64) CHECK (provider_draft_id ~ '^[A-Za-z0-9_-]{1,64}$'),
            provider_message_id varchar(64)
                CHECK (provider_message_id ~ '^[A-Za-z0-9_-]{1,64}$'),
            threaded boolean,
            saved_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((state = 'saved') = (provider_draft_id IS NOT NULL)),
            CHECK ((state = 'approved') <= (approval_id IS NOT NULL)),
            UNIQUE (workspace_id, source_id),
            FOREIGN KEY (workspace_id, source_id, owner_id)
                REFERENCES source_items (workspace_id, id, owner_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_reply_drafts_owner ON reply_drafts (owner_id)")
    op.execute("""
        CREATE TABLE reply_draft_approvals (
            id uuid PRIMARY KEY,
            draft_id uuid NOT NULL REFERENCES reply_drafts (id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES users (id),
            draft_version integer NOT NULL CHECK (draft_version >= 1),
            payload_sha256 char(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
            approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL,
            CHECK (expires_at > approved_at)
        )
    """)
    op.execute("CREATE INDEX ix_reply_draft_approvals ON reply_draft_approvals (draft_id)")
    op.execute("""ALTER TABLE reply_drafts ADD CONSTRAINT reply_drafts_approval
        FOREIGN KEY (approval_id) REFERENCES reply_draft_approvals (id)""")
    op.execute("""
        CREATE TABLE reply_draft_events (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL,
            user_id uuid NOT NULL REFERENCES users (id),
            draft_id uuid NOT NULL,
            operation varchar(30) NOT NULL CHECK (operation IN ('prepared', 'edited',
                'approved', 'approval_invalidated', 'save_started', 'saved', 'save_failed',
                'save_uncertain', 'verified_present', 'verified_absent', 'deleted',
                'ai_filled')),
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute(
        "CREATE INDEX ix_reply_draft_events_user ON reply_draft_events"
        " (workspace_id, user_id, occurred_at)"
    )
    op.execute("CREATE INDEX ix_reply_draft_events_time ON reply_draft_events (occurred_at)")
    _append_only("reply_draft_approvals")
    _append_only("reply_draft_events")


def downgrade():
    op.execute(
        "LOCK TABLE provider_connections, provider_connection_events,"
        " gmail_connect_transactions, reply_drafts, reply_draft_events IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM reply_drafts)
                OR EXISTS (SELECT 1 FROM reply_draft_events)
                OR EXISTS (SELECT 1 FROM provider_connections
                    WHERE provider NOT IN ('gmail', 'calendar', 'slack'))
                OR EXISTS (SELECT 1 FROM provider_connection_events
                    WHERE provider NOT IN ('gmail', 'calendar', 'slack'))
            THEN
                RAISE EXCEPTION 'Cannot downgrade while Gmail draft records exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DELETE FROM gmail_connect_transactions WHERE provider = 'gmaildraft'")
    op.execute("DROP TABLE reply_draft_events")
    op.execute("DROP TABLE reply_draft_approvals, reply_drafts")
    _checks(drafts=False)

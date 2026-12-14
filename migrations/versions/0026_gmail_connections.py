"""Store one person's Gmail connection with a sealed refresh token (0111).

``provider_connections`` holds at most one connection per account and provider. The
refresh token is stored only as AES-256-GCM ciphertext (decision 0054); the row
holds no access token and no message data. ``gmail_connect_transactions`` holds
digests of a pending connection's state and PKCE verifier, bound to the browser
session that started it. ``provider_connection_events`` records metadata only:
which operation happened and its outcome, never an address, token or message. It
rejects edits; rows are deleted only by retention (365 days) or by the operator's
account deletion command. None of these tables has a workspace key: a connection
belongs to the account, not to any workspace.
"""

from alembic import op

revision = "0026_gmail_connections"
down_revision = "0025_source_deletion"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE provider_connections (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users (id),
            provider varchar(10) NOT NULL CHECK (provider = 'gmail'),
            account_email varchar(320) NOT NULL CHECK (length(account_email) >= 3),
            scopes varchar(200) NOT NULL
                CHECK (scopes = 'https://www.googleapis.com/auth/gmail.readonly'),
            status varchar(10) NOT NULL CHECK (status IN ('active', 'expired')),
            key_id varchar(16) CHECK (key_id ~ '^[a-z0-9]{1,16}$'),
            token_nonce bytea CHECK (octet_length(token_nonce) = 12),
            token_ciphertext bytea
                CHECK (octet_length(token_ciphertext) BETWEEN 17 AND 4096),
            connected_at timestamptz NOT NULL DEFAULT now(),
            last_import_at timestamptz,
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            UNIQUE (user_id, provider),
            CHECK ((status = 'active') = (token_ciphertext IS NOT NULL)),
            CHECK ((key_id IS NULL) = (token_ciphertext IS NULL)),
            CHECK ((token_nonce IS NULL) = (token_ciphertext IS NULL))
        )
    """)
    op.execute("""
        CREATE TABLE gmail_connect_transactions (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users (id),
            state_hash char(64) NOT NULL UNIQUE,
            verifier_hash char(64) NOT NULL,
            session_digest char(64) NOT NULL,
            redirect_uri varchar(300) NOT NULL,
            client_id varchar(300) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL
                DEFAULT clock_timestamp() + interval '10 minutes',
            consumed_at timestamptz,
            CHECK (expires_at > created_at)
        )
    """)
    op.execute(
        "CREATE INDEX ix_gmail_connect_user ON gmail_connect_transactions (user_id, created_at)"
    )
    op.execute("CREATE INDEX ix_gmail_connect_created ON gmail_connect_transactions (created_at)")
    op.execute("""
        CREATE TABLE provider_connection_events (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users (id),
            connection_id uuid NOT NULL,
            provider varchar(10) NOT NULL CHECK (provider = 'gmail'),
            operation varchar(20) NOT NULL CHECK (operation IN (
                'connected', 'reconnected', 'disconnected', 'revoked', 'revoke_failed',
                'expired'
            )),
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute(
        "CREATE INDEX ix_connection_events_user ON provider_connection_events"
        " (user_id, occurred_at DESC)"
    )
    op.execute("CREATE INDEX ix_connection_events_time ON provider_connection_events (occurred_at)")
    # Append-only, except deletion by retention or the operator's account deletion.
    op.execute("""CREATE TRIGGER provider_connection_events_no_edit
        BEFORE UPDATE ON provider_connection_events
        FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute("""CREATE TRIGGER provider_connection_events_no_truncate
        BEFORE TRUNCATE ON provider_connection_events
        FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_edit()""")


def downgrade():
    op.execute(
        "LOCK TABLE provider_connections, gmail_connect_transactions,"
        " provider_connection_events IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM provider_connections)
                OR EXISTS (SELECT 1 FROM provider_connection_events) THEN
                RAISE EXCEPTION 'Cannot downgrade while provider connections or events exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE provider_connection_events")
    op.execute("DROP TABLE gmail_connect_transactions")
    op.execute("DROP TABLE provider_connections")

"""Remember which Gmail messages a person has imported (0113).

``gmail_imported_messages`` is a per-account ledger. Each row names one Gmail
message and the private source made from it. Deleting the source, by whatever
route, sets ``source_id`` to NULL and leaves the row as a tombstone, so the same
email is not imported again (decision 0055). A row holds no subject, address or
message text. Retention deletes tombstones after 365 days (decision 0056).
"""

from alembic import op

revision = "0027_gmail_imports"
down_revision = "0026_gmail_connections"
branch_labels = None
depends_on = None


def upgrade():
    # UNIQUE (source_id) also gives ON DELETE SET NULL its index.
    op.execute("""
        CREATE TABLE gmail_imported_messages (
            user_id uuid NOT NULL REFERENCES users (id),
            message_id varchar(64) NOT NULL CHECK (message_id ~ '^[A-Za-z0-9]{1,64}$'),
            source_id uuid UNIQUE REFERENCES source_items (id) ON DELETE SET NULL,
            imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (user_id, message_id)
        )
    """)
    op.execute("CREATE INDEX ix_gmail_imported_time ON gmail_imported_messages (imported_at)")


def downgrade():
    op.execute("LOCK TABLE gmail_imported_messages IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM gmail_imported_messages) THEN
                RAISE EXCEPTION 'Cannot downgrade while imported Gmail records exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE gmail_imported_messages")

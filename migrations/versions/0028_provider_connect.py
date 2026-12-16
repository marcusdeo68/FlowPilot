"""Let the Gmail connection tables hold other providers too (0116).

``gmail_connect_transactions`` gains the provider of each pending connection; its name
stays, so the previous release keeps working while this one deploys.
``provider_connections`` gains ``account_name``, for providers that identify an account
by a name instead of an address. Gmail rows still need their address. The provider and
scope checks still allow only Gmail; the increment that adds a provider widens them.
"""

from alembic import op

revision = "0028_provider_connect"
down_revision = "0027_gmail_imports"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE gmail_connect_transactions
            ADD COLUMN provider varchar(10) NOT NULL DEFAULT 'gmail'
                CONSTRAINT gmail_connect_provider_check CHECK (provider = 'gmail')
    """)
    op.execute("""
        ALTER TABLE provider_connections
            ALTER COLUMN account_email DROP NOT NULL,
            ADD COLUMN account_name varchar(200) CHECK (length(account_name) >= 1),
            ADD CONSTRAINT provider_connections_account_check CHECK (
                account_email IS NOT NULL OR (provider <> 'gmail' AND account_name IS NOT NULL)
            )
    """)


def downgrade():
    op.execute(
        "LOCK TABLE provider_connections, gmail_connect_transactions IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM provider_connections WHERE provider <> 'gmail')
                OR EXISTS (SELECT 1 FROM gmail_connect_transactions WHERE provider <> 'gmail')
            THEN
                RAISE EXCEPTION 'Cannot downgrade while other providers have connections'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE provider_connections
            DROP CONSTRAINT provider_connections_account_check,
            DROP COLUMN account_name,
            ALTER COLUMN account_email SET NOT NULL
    """)
    op.execute("ALTER TABLE gmail_connect_transactions DROP COLUMN provider")

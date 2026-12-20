"""Record acceptance of the AI reply-drafting notice separately (0121b).

Suggesting a reply's text is a different purpose from suggesting tasks, so the
person accepts its own notice. One row per account, like ``ai_consents``.
"""

from alembic import op

revision = "0034_ai_reply_consents"
down_revision = "0033_reply_checked_absent"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE ai_reply_consents (
            user_id uuid PRIMARY KEY REFERENCES users (id),
            disclosure_version smallint NOT NULL CHECK (disclosure_version >= 1),
            granted_at timestamptz NOT NULL DEFAULT now()
        )
    """)


def downgrade():
    op.execute("LOCK TABLE ai_reply_consents IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM ai_reply_consents) THEN
                RAISE EXCEPTION 'Cannot downgrade while AI reply consent exists'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE ai_reply_consents")

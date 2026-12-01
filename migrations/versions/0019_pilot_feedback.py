"""Store pilot feedback messages that belong to an account, not a workspace.

Rows hold no workspace, URL, IP address or user agent. They are ordinary
mutable rows with no audit history: the author deletes them for good, and the
operator removes them with ``python -m flowpilot_api.delete_feedback``.
"""

from alembic import op

revision = "0019_pilot_feedback"
down_revision = "0018_task_recurrence"
branch_labels = None
depends_on = None


def upgrade():
    # The CHECK mirrors the API rules: text after trimming, and no control
    # characters other than tab, line feed and carriage return.
    op.execute(r"""
        CREATE TABLE pilot_feedback (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users (id),
            category varchar(10) NOT NULL CHECK (category IN ('bug', 'idea', 'other')),
            screen varchar(10) CHECK (
                screen IS NULL
                OR screen IN ('start', 'today', 'work', 'inbox', 'notes', 'access', 'data')
            ),
            message varchar(2000) NOT NULL CHECK (
                char_length(btrim(message)) >= 1
                AND message !~ '[\x01-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F]'
            ),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX ix_pilot_feedback_user_created ON pilot_feedback (user_id, created_at DESC)"
    )
    op.execute("CREATE INDEX ix_pilot_feedback_created ON pilot_feedback (created_at DESC)")


def downgrade():
    op.execute("LOCK TABLE pilot_feedback IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pilot_feedback) THEN
                RAISE EXCEPTION 'Cannot downgrade while pilot feedback exists'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE pilot_feedback")

"""Count each account's recent writes so one account cannot flood the shared app.

``write_rate_limits`` keeps one row per verified principal (issuer, subject):
the start and count of the current one-minute window and the current one-day
window. It holds counts and times only, never content or a workspace. There is
no foreign key because a principal may write before its ``users`` row exists.
Rows are deleted two days after their day window started (decision 0038).

The downgrade drops the table even when rows exist: they are disposable
throttling state that rebuilds itself on the next write, unlike the user data
that earlier downgrades refuse to drop.
"""

from alembic import op

revision = "0021_write_limits"
down_revision = "0020_ai_usage"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE write_rate_limits (
            issuer varchar(300) NOT NULL,
            subject varchar(300) NOT NULL,
            minute_start timestamptz NOT NULL,
            minute_writes integer NOT NULL CHECK (minute_writes >= 1),
            day_start timestamptz NOT NULL,
            day_writes integer NOT NULL CHECK (day_writes >= 1),
            PRIMARY KEY (issuer, subject)
        )
    """)
    op.execute("CREATE INDEX ix_write_rate_limits_day_start ON write_rate_limits (day_start)")


def downgrade():
    op.execute("DROP TABLE write_rate_limits")

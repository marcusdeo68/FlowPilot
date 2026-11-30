"""Index sign-in starts by creation time to bound the hourly start count."""

from alembic import op

revision = "0013_login_start_index"
down_revision = "0012_note_task_proposals"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX ix_login_transactions_created_at ON login_transactions (created_at)")


def downgrade():
    op.execute("DROP INDEX ix_login_transactions_created_at")

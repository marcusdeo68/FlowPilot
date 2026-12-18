"""Remember on the reply that Check Gmail once found no draft (0122).

A save searches Gmail before creating again only for such a reply. The fact was read
from ``reply_draft_events``, which the yearly cleanup deletes, so it now lives on the
reply row, which lasts as long as the reply.
"""

from alembic import op

revision = "0033_reply_checked_absent"
down_revision = "0032_reply_drafts"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE reply_drafts ADD COLUMN checked_absent boolean NOT NULL DEFAULT false")
    op.execute("""UPDATE reply_drafts r SET checked_absent = true WHERE EXISTS (
        SELECT 1 FROM reply_draft_events e
        WHERE e.draft_id = r.id AND e.operation = 'verified_absent')""")


def downgrade():
    op.execute("ALTER TABLE reply_drafts DROP COLUMN checked_absent")

"""Let a person choose a name that people in their shared workspaces can see (0140).

One optional name per account, typed by the person. It has no history: clearing or
changing it leaves nothing behind.

``0036_title_trgm`` (branch ``0036b-title-search``) was written on the same parent.
Whichever of the two merges second must be re-pointed at the other, and a revision must
never be placed underneath one that is already deployed: the deployed database would skip it.
"""

from alembic import op

revision = "0037_display_names"
down_revision = "0035_ai_usage_candidates"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(r"""
        ALTER TABLE users
            ADD COLUMN display_name varchar(100),
            ADD CONSTRAINT users_display_name_check CHECK (
                char_length(display_name) >= 1
                AND display_name = btrim(display_name)
                AND display_name !~ '[\x01-\x1F\x7F-\x9F]')
    """)


def downgrade():
    op.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM users WHERE display_name IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while names exist' USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE users DROP COLUMN display_name")

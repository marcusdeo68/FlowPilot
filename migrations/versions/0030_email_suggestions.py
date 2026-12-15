"""Allow several AI suggestions for one imported email (0114).

``candidate`` 0 is the single suggestion every source could already have. 1 to 5 are the
AI suggestions from an imported email, in the order the model gave them. The previous
release never names the constraint replaced here, so it keeps working meanwhile.
"""

from alembic import op

revision = "0030_email_suggestions"
down_revision = "0029_calendar_imports"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE task_proposals
            ADD COLUMN candidate smallint NOT NULL DEFAULT 0
                CONSTRAINT task_proposals_candidate_check CHECK (candidate BETWEEN 0 AND 5),
            DROP CONSTRAINT task_proposals_workspace_id_source_id_key,
            ADD CONSTRAINT task_proposals_source_candidate_key
                UNIQUE (workspace_id, source_id, candidate)
    """)


def downgrade():
    op.execute("LOCK TABLE task_proposals IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM task_proposals WHERE candidate > 0) THEN
                RAISE EXCEPTION 'Cannot downgrade while email suggestions exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE task_proposals
            DROP CONSTRAINT task_proposals_source_candidate_key,
            DROP COLUMN candidate,
            ADD CONSTRAINT task_proposals_workspace_id_source_id_key
                UNIQUE (workspace_id, source_id)
    """)

"""Store what happened to each candidate of an AI suggestion request (0123b).

A settled note or email request now records how many candidates became suggestions and
how many were skipped as duplicates, ungrounded or not a task, so the AI quality report
can show those rates. Four integer counts, no text. NULL means not recorded: a request
from before this revision, a failed one, or an AI reply, which has no candidates.
"""

from alembic import op

revision = "0035_ai_usage_candidates"
down_revision = "0034_ai_reply_consents"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE ai_usage
            ADD COLUMN proposed smallint,
            ADD COLUMN skipped_duplicate smallint,
            ADD COLUMN skipped_ungrounded smallint,
            ADD COLUMN skipped_not_task smallint,
            ADD CONSTRAINT ai_usage_candidates_range CHECK (
                proposed BETWEEN 0 AND 5 AND skipped_duplicate BETWEEN 0 AND 5
                AND skipped_ungrounded BETWEEN 0 AND 5 AND skipped_not_task BETWEEN 0 AND 5),
            ADD CONSTRAINT ai_usage_candidates_all_or_none CHECK (
                num_nulls(proposed, skipped_duplicate, skipped_ungrounded, skipped_not_task)
                    IN (0, 4)),
            ADD CONSTRAINT ai_usage_candidates_at_most_five CHECK (
                proposed + skipped_duplicate + skipped_ungrounded + skipped_not_task <= 5),
            ADD CONSTRAINT ai_usage_candidates_outcome CHECK (
                proposed IS NULL OR (outcome IS NOT NULL
                    AND outcome IN ('proposed', 'none', 'abstained')
                    AND (outcome = 'proposed') = (proposed > 0)))
    """)


def downgrade():
    op.execute("LOCK TABLE ai_usage IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM ai_usage WHERE proposed IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while skipped-suggestion counts exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE ai_usage
            DROP COLUMN proposed, DROP COLUMN skipped_duplicate,
            DROP COLUMN skipped_ungrounded, DROP COLUMN skipped_not_task
    """)

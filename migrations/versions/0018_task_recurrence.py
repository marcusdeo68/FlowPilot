"""Store repeat rules on tasks and link each next occurrence to its predecessor.

Completing a repeating task inserts the next occurrence in the same
transaction. The partial unique index on ``(workspace_id,
recurrence_previous_id)`` is the database backstop against a second successor.
The link has no foreign key: erasure may delete a private predecessor while its
shared successor survives.
"""

from alembic import op

revision = "0018_task_recurrence"
down_revision = "0017_task_checklists"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE work_items
            ADD COLUMN repeat_unit varchar(10),
            ADD COLUMN repeat_interval smallint,
            ADD COLUMN repeat_day smallint,
            ADD COLUMN recurrence_previous_id uuid,
            -- The explicit IS NOT NULL tests keep the expression from evaluating to
            -- NULL, which a CHECK would accept: a half-cleared rule must be refused.
            ADD CONSTRAINT work_items_repeat_check CHECK (
                (repeat_unit IS NULL AND repeat_interval IS NULL AND repeat_day IS NULL)
                OR (kind = 'task' AND due_date IS NOT NULL
                    AND repeat_unit IS NOT NULL AND repeat_interval IS NOT NULL
                    AND repeat_unit IN ('daily', 'weekly', 'monthly')
                    AND repeat_interval BETWEEN 1 AND 99
                    AND (repeat_unit = 'monthly') = (repeat_day IS NOT NULL)
                    AND (repeat_day IS NULL OR repeat_day BETWEEN 1 AND 31))
            ),
            ADD CONSTRAINT work_items_recurrence_task_only CHECK (
                recurrence_previous_id IS NULL OR kind = 'task'
            )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_work_items_next_occurrence
            ON work_items (workspace_id, recurrence_previous_id)
            WHERE recurrence_previous_id IS NOT NULL
    """)


def downgrade():
    op.execute("LOCK TABLE work_items IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM work_items
                       WHERE repeat_unit IS NOT NULL OR recurrence_previous_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while repeating tasks or their series exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP INDEX uq_work_items_next_occurrence")
    op.execute("""ALTER TABLE work_items DROP CONSTRAINT work_items_recurrence_task_only,
        DROP CONSTRAINT work_items_repeat_check, DROP COLUMN recurrence_previous_id,
        DROP COLUMN repeat_day, DROP COLUMN repeat_interval, DROP COLUMN repeat_unit""")

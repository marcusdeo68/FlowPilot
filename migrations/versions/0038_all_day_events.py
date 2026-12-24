"""Store the calendar dates of an all-day event (0150, FP-096).

``start_date`` is the first day and ``end_date`` the day after the last, as Google sends
them. Both are NULL for a timed event and for every row from before this revision. The
previous version of the app names neither column, so it keeps working during a deploy. With
``FLOWPILOT_DATABASE_POOL=pooled``, each open connection of that version can fail one event
insert first (its cached plan changed); with ``disabled``, as on the pilot, none does.
Adding empty columns rewrites nothing; the check reads the table once.

``0036_title_trgm`` and ``0037_display_names`` were written on the same parent, on open
branches. Whichever merges later must be re-pointed at the newest merged revision. Never
place a revision underneath one that is already deployed: the database would skip it.
"""

from alembic import op

revision = "0038_all_day_events"
down_revision = "0035_ai_usage_candidates"
branch_labels = None
depends_on = None


def upgrade():
    # Fail and leave everything as it was instead of making the running app wait.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        ALTER TABLE work_items
            ADD COLUMN start_date date,
            ADD COLUMN end_date date,
            ADD CONSTRAINT work_items_all_day_check CHECK (
                num_nulls(start_date, end_date) IN (0, 2)
                AND (start_date IS NULL OR (kind = 'event' AND end_date > start_date)))
    """)
    op.execute("SET LOCAL lock_timeout = DEFAULT")


def downgrade():
    op.execute("LOCK TABLE work_items IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM work_items WHERE start_date IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while all-day events exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE work_items DROP COLUMN start_date, DROP COLUMN end_date")

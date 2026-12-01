"""Store ordered checklist steps for tasks, with progress counts on the task row.

Steps are ordinary mutable rows. Every change goes through the task: it locks
the task row, bumps its version, recomputes both counts from the step rows, and
appends a metadata-only ``checklist_changed`` audit event.
"""

from alembic import op

revision = "0017_task_checklists"
down_revision = "0016_auth_retention"
branch_labels = None
depends_on = None


def _replace_audit_constraint(*, allow_checklist: bool) -> None:
    # Same constraint and pattern as revision 0007.
    operations = "'created','status_changed','shared','evidence_linked','details_changed'"
    if allow_checklist:
        operations += ",'checklist_changed'"
    op.drop_constraint("audit_events_check", "audit_events", type_="check")
    op.create_check_constraint(
        "audit_events_check",
        "audit_events",
        "(source_id IS NOT NULL AND work_id IS NULL AND operation = 'source_created')"
        " OR (work_id IS NOT NULL AND source_id IS NULL"
        f" AND operation IN ({operations}))",
    )


def upgrade():
    # No ON DELETE CASCADE: erasure deletes steps explicitly before their task.
    op.execute("""
        CREATE TABLE task_checklist_steps (
            workspace_id uuid NOT NULL,
            work_id uuid NOT NULL,
            id uuid NOT NULL,
            position integer NOT NULL CHECK (position >= 1),
            text varchar(200) NOT NULL CHECK (length(trim(text)) BETWEEN 1 AND 200),
            done boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, work_id, position),
            FOREIGN KEY (workspace_id, work_id) REFERENCES work_items (workspace_id, id)
        )
    """)
    op.execute("""
        ALTER TABLE work_items
            ADD COLUMN checklist_total smallint NOT NULL DEFAULT 0,
            ADD COLUMN checklist_done smallint NOT NULL DEFAULT 0,
            ADD CONSTRAINT work_items_checklist_check CHECK (
                checklist_total BETWEEN 0 AND 50
                AND checklist_done BETWEEN 0 AND checklist_total
                AND (kind = 'task' OR checklist_total = 0)
            )
    """)
    _replace_audit_constraint(allow_checklist=True)


def downgrade():
    op.execute("LOCK TABLE task_checklist_steps, work_items, audit_events IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM task_checklist_steps)
               OR EXISTS (SELECT 1 FROM audit_events WHERE operation = 'checklist_changed') THEN
                RAISE EXCEPTION 'Cannot downgrade while task checklists or their history exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    _replace_audit_constraint(allow_checklist=False)
    op.execute("""ALTER TABLE work_items DROP CONSTRAINT work_items_checklist_check,
        DROP COLUMN checklist_done, DROP COLUMN checklist_total""")
    op.execute("DROP TABLE task_checklist_steps")

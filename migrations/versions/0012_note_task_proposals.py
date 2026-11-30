"""Record which private note version supplied a source snapshot."""

from alembic import op

revision = "0012_note_task_proposals"
down_revision = "0011_task_priorities"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE source_items
            ADD COLUMN note_id uuid,
            ADD COLUMN note_version integer,
            ADD CHECK ((note_id IS NULL) = (note_version IS NULL)),
            ADD FOREIGN KEY (workspace_id, note_id, owner_id)
                REFERENCES notes(workspace_id, id, owner_id),
            ADD FOREIGN KEY (workspace_id, note_id, note_version)
                REFERENCES note_events(workspace_id, note_id, version),
            DROP CONSTRAINT source_items_workspace_id_owner_id_reference_key
    """)
    op.execute("""CREATE UNIQUE INDEX uq_source_note_version ON source_items
        (note_id, note_version) WHERE note_id IS NOT NULL""")
    op.execute("""CREATE UNIQUE INDEX uq_manual_source_reference ON source_items
        (workspace_id, owner_id, reference) WHERE note_id IS NULL""")


def downgrade():
    op.execute("LOCK TABLE source_items IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM source_items WHERE note_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while note source snapshots exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE source_items
            DROP COLUMN note_id, DROP COLUMN note_version,
            ADD UNIQUE (workspace_id, owner_id, reference)
    """)

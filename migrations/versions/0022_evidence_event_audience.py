"""Record which evidence link an ``evidence_linked`` audit event describes (0085, FP-068).

``audit_events.evidence_visibility`` stores the link's visibility when the event
is written. History and the My data export show an ``evidence_linked`` event
to its actor (who owns the linked source) and, for ``summary_shared`` or
``excerpt_shared`` links, to every reader of the work item. Rows written
before this revision stay NULL and are treated as private, so they fail closed:
only their actor sees them. Audit rows are append-only, so nothing is
backfilled.

The downgrade refuses to run once any visibility is recorded: dropping the
column would show private-link events to everyone again, and re-upgrading
would hide shared ones.
"""

from alembic import op

revision = "0022_evidence_event_audience"
down_revision = "0021_write_limits"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE audit_events ADD COLUMN evidence_visibility varchar(20)")
    op.execute("""
        ALTER TABLE audit_events ADD CONSTRAINT audit_events_evidence_visibility_check
        CHECK (evidence_visibility IS NULL OR (operation = 'evidence_linked'
            AND evidence_visibility IN ('private', 'summary_shared', 'excerpt_shared')))
    """)


def downgrade():
    op.execute("LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM audit_events WHERE evidence_visibility IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while evidence event visibility is recorded'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""ALTER TABLE audit_events DROP CONSTRAINT audit_events_evidence_visibility_check,
        DROP COLUMN evidence_visibility""")

"""Let a member leave permanently and erase their private data under a guarded grant.

Append-only history tables still reject every UPDATE, DELETE, and TRUNCATE unless
the current transaction holds an erasure grant. A grant row is keyed to the
inserting transaction's ID, can only name a member who has already left, must
be removed before commit, and only permits deleting that member's private rows
in that one workspace.
"""

from alembic import op

revision = "0014_member_erasure"
down_revision = "0013_login_start_index"
branch_labels = None
depends_on = None

GUARDED = (
    ("audit_events", "audit_no_edit"),
    ("note_events", "note_events_no_edit"),
    (
        "proposal_events",
        "proposal_events_no_edit",
    ),
)


def upgrade():
    op.execute("""
        ALTER TABLE memberships
            ADD COLUMN left_at timestamptz,
            ADD CONSTRAINT ck_memberships_left_inactive CHECK (left_at IS NULL OR NOT active)
    """)
    op.execute("""
        CREATE TABLE erasure_grants (
            transaction_id xid8 PRIMARY KEY DEFAULT pg_current_xact_id(),
            scope text NOT NULL CONSTRAINT erasure_grants_scope_check CHECK (scope IN ('member')),
            workspace_id uuid NOT NULL,
            user_id uuid NOT NULL
        )
    """)
    op.execute("""
        CREATE FUNCTION check_erasure_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.transaction_id IS DISTINCT FROM pg_current_xact_id() THEN
                RAISE EXCEPTION 'Erasure grant must belong to the current transaction'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.scope = 'member' AND NOT EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.workspace_id = NEW.workspace_id AND m.user_id = NEW.user_id
                  AND NOT m.active AND m.left_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Erasure grant requires a member who has left'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER erasure_grants_check BEFORE INSERT ON erasure_grants
        FOR EACH ROW EXECUTE FUNCTION check_erasure_grant()""")
    op.execute("""CREATE TRIGGER erasure_grants_no_update BEFORE UPDATE ON erasure_grants
        FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute("""
        CREATE FUNCTION require_erasure_grant_release() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (SELECT 1 FROM erasure_grants WHERE transaction_id = NEW.transaction_id) THEN
                RAISE EXCEPTION 'Erasure grant must be released before commit'
                    USING ERRCODE = '55000';
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""CREATE CONSTRAINT TRIGGER erasure_grants_released AFTER INSERT ON erasure_grants
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION require_erasure_grant_release()""")
    op.execute("""
        CREATE FUNCTION guard_history_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE g erasure_grants%ROWTYPE;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT * INTO g FROM erasure_grants WHERE transaction_id = pg_current_xact_id();
                IF FOUND AND g.scope = 'member' AND OLD.workspace_id = g.workspace_id
                   AND OLD.actor_id = g.user_id THEN
                    IF TG_TABLE_NAME IN ('note_events', 'proposal_events') THEN
                        RETURN OLD;
                    END IF;
                    IF TG_TABLE_NAME = 'audit_events' THEN
                        IF OLD.work_id IS NOT NULL THEN
                            IF EXISTS (SELECT 1 FROM work_items w
                                       WHERE w.workspace_id = OLD.workspace_id
                                         AND w.id = OLD.work_id AND w.creator_id = g.user_id
                                         AND w.visibility = 'private') THEN
                                RETURN OLD;
                            END IF;
                        ELSIF EXISTS (SELECT 1 FROM source_items s
                                      WHERE s.workspace_id = OLD.workspace_id
                                        AND s.id = OLD.source_id AND s.owner_id = g.user_id
                                        AND NOT EXISTS (SELECT 1 FROM evidence_links e
                                            WHERE e.workspace_id = s.workspace_id
                                              AND e.source_id = s.id)) THEN
                            RETURN OLD;
                        END IF;
                    END IF;
                END IF;
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """)
    for table, trigger in GUARDED:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION guard_history_delete()""")


def downgrade():
    op.execute("LOCK TABLE memberships, erasure_grants IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM memberships WHERE left_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while departed memberships exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    for table, trigger in GUARDED:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute("DROP TABLE erasure_grants")
    op.execute("DROP FUNCTION guard_history_delete()")
    op.execute("DROP FUNCTION require_erasure_grant_release()")
    op.execute("DROP FUNCTION check_erasure_grant()")
    op.execute("""ALTER TABLE memberships
        DROP CONSTRAINT ck_memberships_left_inactive, DROP COLUMN left_at""")

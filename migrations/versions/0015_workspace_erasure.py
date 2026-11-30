"""Let the only active owner delete a workspace, leaving a minimal tombstone.

Extends the 0014 erasure grant with a ``workspace`` scope. The database checks
that the grant's user is an active owner and no one else is active. The grant
permits deleting history rows only for that workspace, and the transaction must
record a tombstone (workspace ID, who, when) and release the grant before commit.
"""

from alembic import op

revision = "0015_workspace_erasure"
down_revision = "0014_member_erasure"
branch_labels = None
depends_on = None

NEWLY_GUARDED = (
    ("workspace_events", "workspace_events_no_edit"),
    ("workspace_projects", "workspace_projects_no_edit"),
    ("invitation_events", "invitation_events_no_edit"),
)

MEMBER_CHECK = """
            IF NEW.scope = 'member' AND NOT EXISTS (
                SELECT 1 FROM memberships m
                WHERE m.workspace_id = NEW.workspace_id AND m.user_id = NEW.user_id
                  AND NOT m.active AND m.left_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Erasure grant requires a member who has left'
                    USING ERRCODE = '42501';
            END IF;"""

WORKSPACE_CHECK = """
            IF NEW.scope = 'workspace' AND NOT (
                EXISTS (SELECT 1 FROM memberships m
                        WHERE m.workspace_id = NEW.workspace_id AND m.user_id = NEW.user_id
                          AND m.active AND m.role = 'owner')
                AND NOT EXISTS (SELECT 1 FROM memberships m
                        WHERE m.workspace_id = NEW.workspace_id AND m.active
                          AND m.user_id <> NEW.user_id)) THEN
                RAISE EXCEPTION 'Workspace erasure requires its only active owner'
                    USING ERRCODE = '42501';
            END IF;"""


def check_function(workspace: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION check_erasure_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.transaction_id IS DISTINCT FROM pg_current_xact_id() THEN
                RAISE EXCEPTION 'Erasure grant must belong to the current transaction'
                    USING ERRCODE = '42501';
            END IF;{MEMBER_CHECK}{WORKSPACE_CHECK if workspace else ""}
            RETURN NEW;
        END $$
    """


MEMBER_BRANCH = """
                IF FOUND AND g.scope = 'member' AND TG_TABLE_NAME IN
                   ('audit_events', 'note_events', 'proposal_events') THEN
                  IF OLD.workspace_id = g.workspace_id AND OLD.actor_id = g.user_id THEN
                    IF TG_TABLE_NAME IN ('note_events', 'proposal_events') THEN
                        RETURN OLD;
                    END IF;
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
                END IF;"""

WORKSPACE_BRANCH = """
                IF FOUND AND g.scope = 'workspace' THEN
                    IF TG_TABLE_NAME = 'invitation_events' THEN
                        IF EXISTS (SELECT 1 FROM workspace_invitations i
                                   WHERE i.id = OLD.invitation_id
                                     AND i.workspace_id = g.workspace_id) THEN
                            RETURN OLD;
                        END IF;
                    ELSIF OLD.workspace_id = g.workspace_id THEN
                        RETURN OLD;
                    END IF;
                END IF;"""


def guard_function(workspace: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION guard_history_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE g erasure_grants%ROWTYPE;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT * INTO g FROM erasure_grants WHERE transaction_id = pg_current_xact_id();
                {WORKSPACE_BRANCH if workspace else ""}{MEMBER_BRANCH}
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """


def upgrade():
    op.execute("""ALTER TABLE erasure_grants DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check CHECK (scope IN ('member', 'workspace'))""")
    op.execute(check_function(workspace=True))
    op.execute(guard_function(workspace=True))
    for table, trigger in NEWLY_GUARDED:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION guard_history_delete()""")
    op.execute("""
        CREATE TABLE workspace_erasures (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL UNIQUE,
            erased_by uuid NOT NULL REFERENCES users(id),
            erased_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""
        CREATE FUNCTION require_workspace_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM erasure_grants g
                WHERE g.transaction_id = pg_current_xact_id() AND g.scope = 'workspace'
                  AND g.workspace_id = NEW.workspace_id AND g.user_id = NEW.erased_by) THEN
                RAISE EXCEPTION 'Workspace erasure record requires a workspace grant'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER workspace_erasures_grant BEFORE INSERT ON workspace_erasures
        FOR EACH ROW EXECUTE FUNCTION require_workspace_grant()""")
    op.execute("""CREATE TRIGGER workspace_erasures_no_edit BEFORE UPDATE OR DELETE
        ON workspace_erasures FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute("""CREATE TRIGGER workspace_erasures_no_truncate BEFORE TRUNCATE
        ON workspace_erasures FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_edit()""")


def downgrade():
    op.execute("LOCK TABLE workspace_erasures, erasure_grants IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM workspace_erasures) THEN
                RAISE EXCEPTION 'Cannot downgrade while workspace erasure records exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE workspace_erasures")
    op.execute("DROP FUNCTION require_workspace_grant()")
    for table, trigger in NEWLY_GUARDED:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        op.execute(f"""CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION reject_audit_edit()""")
    op.execute(guard_function(workspace=False))
    op.execute(check_function(workspace=False))
    op.execute("""ALTER TABLE erasure_grants DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check CHECK (scope IN ('member'))""")

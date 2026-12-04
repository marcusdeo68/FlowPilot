"""Let a person permanently delete their own canceled private task or event.

Extends the erasure grant with a ``work`` scope naming one work item. The
database accepts it only for a canceled private task or event whose creator is
still an active member, and under it only that item's ``audit_events`` may be
deleted. An accepted suggestion keeps its state with ``work_id`` cleared, so
``task_proposals`` now allows an accepted row without a task. Earlier fragments
are copied from 0023 so this migration stays frozen (decision 0013).
"""

from alembic import op

revision = "0024_work_deletion"
down_revision = "0023_note_deletion"
branch_labels = None
depends_on = None

# Copied verbatim from 0023_note_deletion.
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

NOTE_CHECK = """
            IF NEW.scope = 'note' AND NOT EXISTS (
                SELECT 1 FROM notes n JOIN memberships m
                  ON m.workspace_id = n.workspace_id AND m.user_id = n.owner_id
                WHERE n.workspace_id = NEW.workspace_id AND n.id = NEW.note_id
                  AND n.owner_id = NEW.user_id AND n.archived AND m.active) THEN
                RAISE EXCEPTION 'Note erasure requires the archived note''s active author'
                    USING ERRCODE = '42501';
            END IF;"""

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

NOTE_BRANCH = """
                IF FOUND AND g.scope = 'note' AND TG_TABLE_NAME = 'note_events' THEN
                    IF OLD.workspace_id = g.workspace_id AND OLD.note_id = g.note_id
                       AND OLD.actor_id = g.user_id THEN
                        RETURN OLD;
                    END IF;
                END IF;"""

WORK_CHECK = """
            IF NEW.scope = 'work' AND NOT EXISTS (
                SELECT 1 FROM work_items w JOIN memberships m
                  ON m.workspace_id = w.workspace_id AND m.user_id = w.creator_id
                WHERE w.workspace_id = NEW.workspace_id AND w.id = NEW.work_id
                  AND w.creator_id = NEW.user_id AND w.visibility = 'private'
                  AND w.kind IN ('task', 'event') AND w.status = 'canceled'
                  AND m.active AND m.role IN ('owner', 'member')) THEN
                RAISE EXCEPTION 'Work erasure requires the canceled private item''s active creator'
                    USING ERRCODE = '42501';
            END IF;"""

# Check the table in its own IF before reading audit_events columns from OLD.
# Unlike the note branch, re-check the item when its history is deleted, so a
# grant cannot outlive a concurrent reopen or share by a caller without the lock.
WORK_BRANCH = """
                IF FOUND AND g.scope = 'work' AND TG_TABLE_NAME = 'audit_events' THEN
                    IF OLD.workspace_id = g.workspace_id AND OLD.work_id = g.work_id
                       AND OLD.actor_id = g.user_id AND EXISTS (
                           SELECT 1 FROM work_items w
                           WHERE w.workspace_id = g.workspace_id AND w.id = g.work_id
                             AND w.creator_id = g.user_id AND w.visibility = 'private'
                             AND w.kind IN ('task', 'event') AND w.status = 'canceled') THEN
                        RETURN OLD;
                    END IF;
                END IF;"""


def check_function(work: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION check_erasure_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.transaction_id IS DISTINCT FROM pg_current_xact_id() THEN
                RAISE EXCEPTION 'Erasure grant must belong to the current transaction'
                    USING ERRCODE = '42501';
            END IF;{MEMBER_CHECK}{WORKSPACE_CHECK}{NOTE_CHECK}{WORK_CHECK if work else ""}
            RETURN NEW;
        END $$
    """


def guard_function(work: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION guard_history_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE g erasure_grants%ROWTYPE;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT * INTO g FROM erasure_grants WHERE transaction_id = pg_current_xact_id();
                {WORKSPACE_BRANCH}{MEMBER_BRANCH}{NOTE_BRANCH}{WORK_BRANCH if work else ""}
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """


def upgrade():
    op.execute("""ALTER TABLE erasure_grants ADD COLUMN work_id uuid,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check
            CHECK (scope IN ('member', 'workspace', 'note', 'work')),
        ADD CONSTRAINT erasure_grants_work_target
            CHECK ((scope = 'work') = (work_id IS NOT NULL))""")
    # An accepted suggestion may outlive its deleted task; others never name one.
    op.execute("""ALTER TABLE task_proposals DROP CONSTRAINT task_proposals_check,
        ADD CONSTRAINT task_proposals_work_accepted
            CHECK (work_id IS NULL OR state = 'accepted')""")
    op.execute(check_function(work=True))
    op.execute(guard_function(work=True))


def downgrade():
    op.execute("LOCK TABLE erasure_grants, task_proposals IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM erasure_grants) THEN
                RAISE EXCEPTION 'Cannot downgrade while erasure grants exist'
                    USING ERRCODE = '23514';
            END IF;
            IF EXISTS (SELECT 1 FROM task_proposals
                       WHERE state = 'accepted' AND work_id IS NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while accepted suggestions have deleted tasks'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""ALTER TABLE task_proposals DROP CONSTRAINT task_proposals_work_accepted,
        ADD CONSTRAINT task_proposals_check CHECK ((state = 'accepted') = (work_id IS NOT NULL))""")
    op.execute("""ALTER TABLE erasure_grants DROP CONSTRAINT erasure_grants_work_target,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check CHECK (scope IN ('member', 'workspace', 'note')),
        DROP COLUMN work_id""")
    # Recreate the functions after the column change so their row type matches.
    op.execute(guard_function(work=False))
    op.execute(check_function(work=False))

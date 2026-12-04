"""Let a person permanently delete their own unused Private inbox source.

Extends the erasure grant with a ``source`` scope naming one source. The
database accepts it only for a source no task uses as evidence, owned by an
active owner or member, and under it only that source's ``source_created``
audit row and its suggestion's ``proposal_events`` may be deleted. The note
branch now also requires a writing role and re-checks that the note is still
archived (FP-070). Earlier fragments are copied from 0024 so this migration
stays frozen (decision 0013).
"""

from alembic import op

revision = "0025_source_deletion"
down_revision = "0024_work_deletion"
branch_labels = None
depends_on = None

# Copied verbatim from 0024_work_deletion.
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

# FP-070: the note grant now needs a writing role, and the note branch re-checks
# that the note is still the author's archived note when its history is deleted.
NOTE_CHECK_ROLE = """
            IF NEW.scope = 'note' AND NOT EXISTS (
                SELECT 1 FROM notes n JOIN memberships m
                  ON m.workspace_id = n.workspace_id AND m.user_id = n.owner_id
                WHERE n.workspace_id = NEW.workspace_id AND n.id = NEW.note_id
                  AND n.owner_id = NEW.user_id AND n.archived AND m.active
                  AND m.role IN ('owner', 'member')) THEN
                RAISE EXCEPTION 'Note erasure requires the archived note''s active author'
                    USING ERRCODE = '42501';
            END IF;"""

NOTE_BRANCH_RECHECK = """
                IF FOUND AND g.scope = 'note' AND TG_TABLE_NAME = 'note_events' THEN
                    IF OLD.workspace_id = g.workspace_id AND OLD.note_id = g.note_id
                       AND OLD.actor_id = g.user_id AND EXISTS (
                           SELECT 1 FROM notes n
                           WHERE n.workspace_id = g.workspace_id AND n.id = g.note_id
                             AND n.owner_id = g.user_id AND n.archived) THEN
                        RETURN OLD;
                    END IF;
                END IF;"""

SOURCE_CHECK = """
            IF NEW.scope = 'source' AND NOT EXISTS (
                SELECT 1 FROM source_items s JOIN memberships m
                  ON m.workspace_id = s.workspace_id AND m.user_id = s.owner_id
                WHERE s.workspace_id = NEW.workspace_id AND s.id = NEW.source_id
                  AND s.owner_id = NEW.user_id AND m.active AND m.role IN ('owner', 'member')
                  AND NOT EXISTS (SELECT 1 FROM evidence_links e
                                  WHERE e.workspace_id = s.workspace_id AND e.source_id = s.id))
            THEN
                RAISE EXCEPTION 'Source erasure requires the unused source''s active owner'
                    USING ERRCODE = '42501';
            END IF;"""

# Check the table before reading its own columns from OLD, and re-check that the
# source is still the owner's and unused when its history is deleted.
SOURCE_BRANCH = """
                IF FOUND AND g.scope = 'source'
                   AND TG_TABLE_NAME IN ('audit_events', 'proposal_events') THEN
                    IF OLD.workspace_id = g.workspace_id AND OLD.actor_id = g.user_id AND EXISTS (
                        SELECT 1 FROM source_items s
                        WHERE s.workspace_id = g.workspace_id AND s.id = g.source_id
                          AND s.owner_id = g.user_id
                          AND NOT EXISTS (SELECT 1 FROM evidence_links e
                                          WHERE e.workspace_id = s.workspace_id
                                            AND e.source_id = s.id)) THEN
                        IF TG_TABLE_NAME = 'audit_events' THEN
                            IF OLD.source_id = g.source_id THEN
                                RETURN OLD;
                            END IF;
                        ELSIF EXISTS (
                            SELECT 1 FROM task_proposals p
                            WHERE p.workspace_id = g.workspace_id AND p.id = OLD.proposal_id
                              AND p.owner_id = g.user_id AND p.source_id = g.source_id) THEN
                            RETURN OLD;
                        END IF;
                    END IF;
                END IF;"""


def check_function(source: bool) -> str:
    note = NOTE_CHECK_ROLE if source else NOTE_CHECK
    return f"""
        CREATE OR REPLACE FUNCTION check_erasure_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.transaction_id IS DISTINCT FROM pg_current_xact_id() THEN
                RAISE EXCEPTION 'Erasure grant must belong to the current transaction'
                    USING ERRCODE = '42501';
            END IF;{MEMBER_CHECK}{WORKSPACE_CHECK}{note}{WORK_CHECK}{SOURCE_CHECK if source else ""}
            RETURN NEW;
        END $$
    """


def guard_function(source: bool) -> str:
    note = NOTE_BRANCH_RECHECK if source else NOTE_BRANCH
    return f"""
        CREATE OR REPLACE FUNCTION guard_history_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE g erasure_grants%ROWTYPE;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT * INTO g FROM erasure_grants WHERE transaction_id = pg_current_xact_id();
                {WORKSPACE_BRANCH}{MEMBER_BRANCH}{note}{WORK_BRANCH}{SOURCE_BRANCH if source else ""}
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """


def upgrade():
    op.execute("""ALTER TABLE erasure_grants ADD COLUMN source_id uuid,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check
            CHECK (scope IN ('member', 'workspace', 'note', 'work', 'source')),
        ADD CONSTRAINT erasure_grants_source_target
            CHECK ((scope = 'source') = (source_id IS NOT NULL))""")
    op.execute(check_function(source=True))
    op.execute(guard_function(source=True))


def downgrade():
    op.execute("LOCK TABLE erasure_grants IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM erasure_grants) THEN
                RAISE EXCEPTION 'Cannot downgrade while erasure grants exist'
                    USING ERRCODE = '23514';
            END IF;
        END $$
    """)
    op.execute("""ALTER TABLE erasure_grants DROP CONSTRAINT erasure_grants_source_target,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check
            CHECK (scope IN ('member', 'workspace', 'note', 'work')),
        DROP COLUMN source_id""")
    # Recreate the functions after the column change so their row type matches.
    op.execute(guard_function(source=False))
    op.execute(check_function(source=False))

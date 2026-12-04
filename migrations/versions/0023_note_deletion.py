"""Let a note's author permanently delete it after archiving it.

Extends the 0014/0015 erasure grant with a ``note`` scope that names one note.
The database checks that the grant's user wrote that note, that it is archived,
and that the author is still an active member. Under that grant only that note's
own history rows may be deleted; every other append-only rule is unchanged. The
member and workspace fragments are copied from 0015 so this migration stays
frozen (decision 0013).
"""

from alembic import op

revision = "0023_note_deletion"
down_revision = "0022_evidence_event_audience"
branch_labels = None
depends_on = None

# Copied verbatim from 0015_workspace_erasure.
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

NOTE_CHECK = """
            IF NEW.scope = 'note' AND NOT EXISTS (
                SELECT 1 FROM notes n JOIN memberships m
                  ON m.workspace_id = n.workspace_id AND m.user_id = n.owner_id
                WHERE n.workspace_id = NEW.workspace_id AND n.id = NEW.note_id
                  AND n.owner_id = NEW.user_id AND n.archived AND m.active) THEN
                RAISE EXCEPTION 'Note erasure requires the archived note''s active author'
                    USING ERRCODE = '42501';
            END IF;"""

# PL/pgSQL may evaluate every operand, so check the table before reading
# note_events columns from OLD.
NOTE_BRANCH = """
                IF FOUND AND g.scope = 'note' AND TG_TABLE_NAME = 'note_events' THEN
                    IF OLD.workspace_id = g.workspace_id AND OLD.note_id = g.note_id
                       AND OLD.actor_id = g.user_id THEN
                        RETURN OLD;
                    END IF;
                END IF;"""


def check_function(note: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION check_erasure_grant() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.transaction_id IS DISTINCT FROM pg_current_xact_id() THEN
                RAISE EXCEPTION 'Erasure grant must belong to the current transaction'
                    USING ERRCODE = '42501';
            END IF;{MEMBER_CHECK}{WORKSPACE_CHECK}{NOTE_CHECK if note else ""}
            RETURN NEW;
        END $$
    """


def guard_function(note: bool) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION guard_history_delete() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE g erasure_grants%ROWTYPE;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                SELECT * INTO g FROM erasure_grants WHERE transaction_id = pg_current_xact_id();
                {WORKSPACE_BRANCH}{MEMBER_BRANCH}{NOTE_BRANCH if note else ""}
            END IF;
            RAISE EXCEPTION 'Audit events are append-only';
        END $$
    """


def upgrade():
    op.execute("""ALTER TABLE erasure_grants ADD COLUMN note_id uuid,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check
            CHECK (scope IN ('member', 'workspace', 'note')),
        ADD CONSTRAINT erasure_grants_note_target
            CHECK ((scope = 'note') = (note_id IS NOT NULL))""")
    op.execute(check_function(note=True))
    op.execute(guard_function(note=True))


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
    op.execute("""ALTER TABLE erasure_grants DROP CONSTRAINT erasure_grants_note_target,
        DROP CONSTRAINT erasure_grants_scope_check,
        ADD CONSTRAINT erasure_grants_scope_check CHECK (scope IN ('member', 'workspace')),
        DROP COLUMN note_id""")
    # Recreate the functions after the column change so their row type matches.
    op.execute(guard_function(note=False))
    op.execute(check_function(note=False))

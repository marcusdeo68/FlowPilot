"""Erase a departed member's private data inside the caller's transaction.

The caller must already have marked the membership as left (inactive with
``left_at``). The database grant enforces that, scopes deletion to this member
and workspace, and must be released before commit.
"""

from uuid import UUID

from sqlalchemy import Connection, text

# A source survives only while an evidence link still points to it. After
# step 2 below, only links that share fields onto workspace-visible work remain.
_KEPT_LINK = """e.visibility <> 'private' AND EXISTS (
    SELECT 1 FROM work_items w WHERE w.workspace_id = e.workspace_id AND w.id = e.work_id
      AND w.visibility = 'workspace')"""


def preview_member(connection: Connection, workspace_id: UUID, user_id: UUID) -> dict:
    """Counts of what leaving deletes and keeps, using the same rules as the purge."""
    params = {"ws": workspace_id, "user": user_id}

    def count(sql: str) -> int:
        return connection.execute(text(sql), params).scalar_one()

    kept_sources = count(f"""SELECT count(DISTINCT s.id) FROM source_items s
        JOIN evidence_links e ON e.workspace_id = s.workspace_id AND e.source_id = s.id
        WHERE s.workspace_id = :ws AND s.owner_id = :user AND {_KEPT_LINK}""")
    return {
        "will_delete": {
            "notes": count("SELECT count(*) FROM notes WHERE workspace_id=:ws AND owner_id=:user"),
            "private_work": count("""SELECT count(*) FROM work_items WHERE workspace_id=:ws
                AND creator_id=:user AND visibility='private'"""),
            "sources": count(
                "SELECT count(*) FROM source_items WHERE workspace_id=:ws AND owner_id=:user"
            )
            - kept_sources,
        },
        "will_keep": {
            "shared_work": count("""SELECT count(*) FROM work_items WHERE workspace_id=:ws
                AND creator_id=:user AND visibility='workspace'"""),
            "shared_sources": kept_sources,
        },
    }


def purge_member(connection: Connection, workspace_id: UUID, user_id: UUID) -> dict:
    params = {"ws": workspace_id, "user": user_id}

    def run(sql: str) -> int:
        return connection.execute(text(sql), params).rowcount

    connection.execute(
        text(
            "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('member', :ws, :user)"
        ),
        params,
    )
    # 1. Pending invitations this member sent are revoked, with their event.
    revoked = (
        connection.execute(
            text("""UPDATE workspace_invitations SET status='revoked', version=2
            WHERE workspace_id=:ws AND inviter_id=:user AND status='pending' RETURNING id"""),
            params,
        )
        .scalars()
        .all()
    )
    for invitation_id in revoked:
        connection.execute(
            text("""INSERT INTO invitation_events (invitation_id, version, actor_id, operation)
            VALUES (:id, 2, :user, 'revoked')"""),
            {"id": invitation_id, "user": user_id},
        )
    # 2. Suggestions and evidence links that are not shared onto workspace work.
    run("DELETE FROM proposal_events WHERE workspace_id=:ws AND actor_id=:user")
    run("DELETE FROM task_proposals WHERE workspace_id=:ws AND owner_id=:user")
    links = run(f"""DELETE FROM evidence_links e WHERE e.workspace_id=:ws AND (
            (e.source_owner_id=:user AND NOT ({_KEPT_LINK}))
            OR e.work_id IN (SELECT id FROM work_items WHERE workspace_id=:ws
                             AND creator_id=:user AND visibility='private'))""")
    # 3. Private work, its checklist steps, and its history. Shared tasks keep
    #    their steps; deleted step text is not retained anywhere.
    run("""DELETE FROM task_checklist_steps WHERE workspace_id=:ws AND work_id IN (
            SELECT id FROM work_items WHERE workspace_id=:ws AND creator_id=:user
            AND visibility='private')""")
    run("""DELETE FROM audit_events WHERE workspace_id=:ws AND work_id IN (
            SELECT id FROM work_items WHERE workspace_id=:ws AND creator_id=:user
            AND visibility='private')""")
    private_work = run("""DELETE FROM work_items WHERE workspace_id=:ws AND creator_id=:user
        AND visibility='private'""")
    # 4. Sources no longer referenced by any evidence link.
    unlinked = """SELECT s.id FROM source_items s WHERE s.workspace_id=:ws AND s.owner_id=:user
        AND NOT EXISTS (SELECT 1 FROM evidence_links e
                        WHERE e.workspace_id=s.workspace_id AND e.source_id=s.id)"""
    run(f"DELETE FROM audit_events WHERE workspace_id=:ws AND source_id IN ({unlinked})")
    sources = run(f"DELETE FROM source_items WHERE workspace_id=:ws AND id IN ({unlinked})")
    # 5. Kept sources lose their private note link and every field nobody can
    #    read any more: the reference (never shared) and, unless some link shares
    #    the excerpt, the excerpt. A random label cannot clash with a manual one.
    run("""UPDATE source_items s SET note_id=NULL, note_version=NULL,
            reference='removed-source:' || gen_random_uuid()::text,
            excerpt=CASE WHEN EXISTS (SELECT 1 FROM evidence_links e
                    WHERE e.workspace_id=s.workspace_id AND e.source_id=s.id
                      AND e.visibility='excerpt_shared') THEN s.excerpt ELSE '(removed)' END
        WHERE s.workspace_id=:ws AND s.owner_id=:user""")
    # 6. Replies to their emails, with approvals and history (0121a). Drafts
    #    already saved stay in their Gmail.
    run("DELETE FROM reply_draft_events WHERE workspace_id=:ws AND user_id=:user")
    run("DELETE FROM reply_drafts WHERE workspace_id=:ws AND owner_id=:user")
    # 7. Private notes and their history.
    run("DELETE FROM note_events WHERE workspace_id=:ws AND actor_id=:user")
    notes = run("DELETE FROM notes WHERE workspace_id=:ws AND owner_id=:user")
    connection.execute(
        text("DELETE FROM erasure_grants WHERE transaction_id = pg_current_xact_id()")
    )
    return {
        "notes": notes,
        "private_work": private_work,
        "sources": sources,
        "evidence_links": links,
        "invitations_revoked": len(revoked),
    }


# Delete order respects every foreign key; a catalog test checks completeness.
_WORKSPACE_TABLES = (
    "reply_draft_events",
    "reply_drafts",
    "evidence_links",
    "proposal_events",
    "task_proposals",
    "audit_events",
    "source_items",
    "note_events",
    "notes",
    "task_checklist_steps",
    "work_items",
    "workspace_projects",
    "workspace_events",
)


def purge_workspace(connection: Connection, workspace_id: UUID, user_id: UUID) -> None:
    """Delete every row of one workspace and leave a minimal tombstone."""
    params = {"ws": workspace_id, "user": user_id}
    connection.execute(
        text(
            "INSERT INTO erasure_grants (scope, workspace_id, user_id) "
            "VALUES ('workspace', :ws, :user)"
        ),
        params,
    )
    connection.execute(
        text("""DELETE FROM invitation_events e USING workspace_invitations i
        WHERE e.invitation_id = i.id AND i.workspace_id = :ws"""),
        params,
    )
    connection.execute(text("DELETE FROM workspace_invitations WHERE workspace_id=:ws"), params)
    for table in _WORKSPACE_TABLES:
        connection.execute(text(f"DELETE FROM {table} WHERE workspace_id=:ws"), params)  # noqa: S608
    connection.execute(text("DELETE FROM memberships WHERE workspace_id=:ws"), params)
    connection.execute(text("DELETE FROM workspaces WHERE id=:ws"), params)
    connection.execute(
        text("""INSERT INTO workspace_erasures (id, workspace_id, erased_by)
        VALUES (gen_random_uuid(), :ws, :user)"""),
        params,
    )
    connection.execute(
        text("DELETE FROM erasure_grants WHERE transaction_id = pg_current_xact_id()")
    )

"""Import emails labelled "FlowPilot" into the Private inbox, one click at a time (0113).

Nothing here runs in the background. A click claims the connection (which is also
the cooldown), reads Gmail with no database transaction open, then stores every
reduced email in one transaction that first re-checks the connection and the
person's role. A per-account ledger keeps an email from being imported twice, even
after its source is deleted (decision 0055). Old unused imports are deleted by
``purge_expired`` and after each import (decision 0056).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from flowpilot_api.gmail_connections import (
    PROVIDER,
    GmailConnectionService,
    GmailStorageUnavailable,
    GmailUnavailable,
)
from flowpilot_api.gmail_text import reduce_message, to_source
from flowpilot_api.google_client import (
    GMAIL_READONLY,
    GoogleClient,
    GoogleGrantExpired,
    GoogleRateLimited,
    GoogleRejected,
    GoogleTooLarge,
    GoogleUnavailable,
)
from flowpilot_api.member_context import resolve_member
from flowpilot_api.token_crypto import Sealed, TokenUnreadable, token_aad
from flowpilot_api.work_service import (
    Principal,
    SourceInUse,
    SourceNotFound,
    WorkService,
    delete_source_rows,
)

IMPORT_LABEL = "FlowPilot"
IMPORT_LIMIT = 20
LIST_PAGE_SIZE = 500
LIST_PAGES = 5
BUDGET_SECONDS = 20.0

Stopped = Literal["busy", "unavailable", "deadline"]


class GmailNotConnected(Exception):
    pass


class GmailExpired(Exception):
    pass


class GmailImportTooSoon(Exception):
    pass


class GmailChangedDuringImport(Exception):
    """The connection was removed or replaced while Gmail was being read."""


@dataclass(frozen=True)
class ImportResult:
    imported: int
    skipped: int
    more: bool
    label_found: bool
    stopped: Stopped | None


@dataclass(frozen=True)
class _Claim:
    id: UUID
    user_id: UUID
    version: int
    account_email: str
    sealed: Sealed


class GmailImportService:
    def __init__(
        self,
        connections: GmailConnectionService,
        work: WorkService,
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.connections = connections
        self.work = work
        self.engine = work.engine
        self.clock = clock

    def _member(self, c: Connection, principal: Principal, workspace_id: UUID):
        return resolve_member(
            c,
            issuer=principal.issuer,
            subject=principal.subject,
            workspace_id=workspace_id,
            write=True,
        )

    def _claim(self, principal: Principal, workspace_id: UUID) -> _Claim:
        """Take the one import a minute this account may start."""
        with self.engine.begin() as c:
            member = self._member(c, principal, workspace_id)
            row = (
                c.execute(
                    text("""UPDATE provider_connections SET last_import_at=clock_timestamp()
                    WHERE user_id=:user AND provider='gmail' AND status='active'
                    AND (last_import_at IS NULL
                         OR last_import_at < clock_timestamp() - interval '60 seconds')
                    RETURNING id, version, account_email, key_id, token_nonce,
                        token_ciphertext"""),
                    {"user": member.user_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                status = c.execute(
                    text("""SELECT status FROM provider_connections
                    WHERE user_id=:user AND provider='gmail'"""),
                    {"user": member.user_id},
                ).scalar_one_or_none()
                if status is None:
                    raise GmailNotConnected
                raise GmailExpired if status == "expired" else GmailImportTooSoon
            return _Claim(
                row["id"],
                member.user_id,
                row["version"],
                row["account_email"],
                Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
            )

    def _access_token(self, claim: _Claim) -> tuple[GoogleClient, str]:
        keys, client = self.connections._require()
        try:
            token = keys.unseal(claim.sealed, token_aad(claim.id, claim.user_id, PROVIDER))
        except TokenUnreadable as exc:
            raise GmailUnavailable from exc
        try:
            grant = client.refresh(token)
        except GoogleGrantExpired as exc:
            # Only this answer proves the grant is gone; an outage never expires it.
            if self.connections.mark_expired(claim.id, claim.user_id, claim.version):
                raise GmailExpired from exc
            raise GmailChangedDuringImport from exc  # Reconnected or removed meanwhile.
        # A refresh may leave the scope out when it is unchanged (RFC 6749, 5.1).
        if grant.token_type.lower() != "bearer" or grant.scopes not in (
            frozenset(),
            frozenset({GMAIL_READONLY}),
        ):
            raise GmailUnavailable
        return client, grant.access_token

    def _new_ids(
        self, client: GoogleClient, token: str, label: str, user_id: UUID, deadline: float
    ) -> tuple[list[str], bool]:
        """Labelled messages not in the ledger, newest first, and whether more wait."""
        found: dict[str, None] = {}
        page_token = None
        for _ in range(LIST_PAGES):
            page = client.list_messages(token, label, page_token, LIST_PAGE_SIZE)
            with self.engine.connect() as c:
                known = set(
                    c.execute(
                        text("""SELECT message_id FROM gmail_imported_messages
                        WHERE user_id=:user AND message_id = ANY(:ids)"""),
                        {"user": user_id, "ids": list(page.ids)},
                    ).scalars()
                )
            found.update(dict.fromkeys(i for i in page.ids if i not in known))
            page_token = page.next_page_token
            if page_token is None or len(found) >= IMPORT_LIMIT or self.clock() > deadline:
                break
        more = len(found) > IMPORT_LIMIT or page_token is not None
        return list(found)[:IMPORT_LIMIT], more

    def _read(self, claim: _Claim) -> tuple[list[dict[str, str]], ImportResult]:
        """Read and reduce up to 20 new labelled emails. No transaction is open."""
        deadline = self.clock() + BUDGET_SECONDS
        try:
            client, token = self._access_token(claim)
            label = next(
                (x.id for x in client.labels(token) if x.type == "user" and x.name == IMPORT_LABEL),
                None,
            )
            if label is None:
                return [], ImportResult(0, 0, False, False, None)
            ids, more = self._new_ids(client, token, label, claim.user_id, deadline)
        except (GoogleUnavailable, GoogleRejected) as exc:
            raise GmailUnavailable from exc
        emails: list[dict[str, str]] = []
        skipped, stopped = 0, None
        for message_id in ids:
            if self.clock() > deadline:
                stopped = "deadline"
                break
            try:
                try:
                    message, large = client.get_message(token, message_id), False
                except GoogleTooLarge:
                    # Keep the headers, so one huge email never blocks the rest.
                    large = True
                    try:
                        message = client.get_message(token, message_id, headers_only=True)
                    except GoogleTooLarge:
                        message = {}  # Even its headers are huge: import a placeholder.
            except GoogleRateLimited:
                stopped = "busy"
                break
            except GoogleUnavailable:
                stopped = "unavailable"
                break
            except GoogleRejected:
                skipped += 1  # Gone or malformed; not recorded, so a later click retries.
                continue
            emails.append(to_source(message_id, reduce_message(message, too_large=large)))
        return emails, ImportResult(0, skipped, more or stopped is not None, True, stopped)

    def _store(
        self, principal: Principal, workspace_id: UUID, claim: _Claim, emails: list[dict[str, str]]
    ) -> int:
        stored = 0
        with self.engine.begin() as c:
            current = c.execute(
                text("""SELECT 1 FROM provider_connections WHERE id=:id AND status='active'
                AND account_email=:email FOR KEY SHARE"""),
                {"id": claim.id, "email": claim.account_email},
            ).first()
            if current is None:
                raise GmailChangedDuringImport
            member = self._member(c, principal, workspace_id)
            # Oldest first, so the newest email ends up at the top of the inbox.
            for email in reversed(emails):
                args = {"user": member.user_id, "message": email["reference"].partition(":")[2]}
                try:
                    with c.begin_nested():
                        if (
                            c.execute(
                                text("""INSERT INTO gmail_imported_messages (user_id, message_id)
                                VALUES (:user, :message) ON CONFLICT DO NOTHING
                                RETURNING message_id"""),
                                args,
                            ).first()
                            is None
                        ):
                            continue
                        source = self.work.insert_source(
                            c,
                            member,
                            reference=email["reference"],
                            summary=email["summary"],
                            excerpt=email["excerpt"],
                        )
                        # now() is one instant for the whole transaction; the inbox
                        # sorts by this time, so give each email its own.
                        c.execute(
                            text(
                                "UPDATE source_items SET created_at=clock_timestamp() WHERE id=:id"
                            ),
                            {"id": source},
                        )
                        c.execute(
                            text("""UPDATE gmail_imported_messages SET source_id=:source
                            WHERE user_id=:user AND message_id=:message"""),
                            {**args, "source": source},
                        )
                except IntegrityError:
                    continue  # A hand-made source already uses this reference.
                stored += 1
        return stored

    def import_labelled(self, principal: Principal, workspace_id: UUID) -> ImportResult:
        self.connections._require()
        try:
            claim = self._claim(principal, workspace_id)
            emails, result = self._read(claim)
            stored = self._store(principal, workspace_id, claim, emails) if emails else 0
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        try:
            purge_imported_sources(self.engine, user_id=claim.user_id, batch=10, batches=1)
            purge_tombstones(self.engine, user_id=claim.user_id)
        except SQLAlchemyError:
            pass  # The import is stored; the operator command purges later.
        return ImportResult(
            stored,
            result.skipped + len(emails) - stored,
            result.more,
            result.label_found,
            result.stopped,
        )


def export_imported(connection: Connection, user_id: UUID, limit: int) -> list[dict[str, Any]]:
    """The newest ledger rows: which messages were imported, never their text."""
    return [
        dict(row)
        for row in connection.execute(
            text("""SELECT message_id, source_id, imported_at FROM gmail_imported_messages
            WHERE user_id=:user ORDER BY imported_at DESC, message_id LIMIT :limit"""),
            {"user": user_id, "limit": limit},
        ).mappings()
    ]


# Only sources their owner could delete now: the database refuses any other erasure.
_OLD_SOURCES = """SELECT s.workspace_id, s.owner_id, s.id
    FROM gmail_imported_messages g JOIN source_items s ON s.id=g.source_id
    JOIN memberships m ON m.workspace_id=s.workspace_id AND m.user_id=s.owner_id
    WHERE g.imported_at < statement_timestamp() - interval '90 days'
    AND (CAST(:user AS uuid) IS NULL OR g.user_id=:user)
    AND m.active AND m.role IN ('owner', 'member')
    AND NOT EXISTS (SELECT 1 FROM evidence_links e
        WHERE e.workspace_id=s.workspace_id AND e.source_id=s.id)
    AND s.id <> ALL(CAST(:passed AS uuid[]))
    ORDER BY g.imported_at LIMIT :batch"""


def _delete_old_source(engine: Engine, workspace_id: UUID, owner_id: UUID, source_id: UUID) -> bool:
    with engine.begin() as c:
        member = c.execute(
            text("""SELECT 1 FROM memberships WHERE workspace_id=:workspace AND user_id=:user
            AND active AND role IN ('owner', 'member') FOR SHARE"""),
            {"workspace": workspace_id, "user": owner_id},
        ).first()
        if member is None:
            return False
        try:
            delete_source_rows(c, workspace_id, owner_id, source_id)
        except (SourceInUse, SourceNotFound):
            return False
    return True


def purge_imported_sources(
    engine: Engine, *, user_id: UUID | None = None, batch: int = 100, batches: int | None = None
) -> int:
    """Delete imported sources older than 90 days that no task uses, one at a time."""
    deleted, passed = 0, []
    while batches is None or batches > 0:
        with engine.connect() as c:
            rows = c.execute(
                text(_OLD_SOURCES), {"user": user_id, "passed": passed, "batch": batch}
            ).all()
        for workspace_id, owner_id, source_id in rows:
            if _delete_old_source(engine, workspace_id, owner_id, source_id):
                deleted += 1
            else:
                passed.append(source_id)  # Changed meanwhile; never look at it twice.
        if len(rows) < batch:
            break
        batches = None if batches is None else batches - 1
    return deleted


def purge_tombstones(engine: Engine, *, user_id: UUID | None = None) -> int:
    """Delete year-old records of emails whose source is gone."""
    with engine.begin() as c:
        return c.execute(
            text("""DELETE FROM gmail_imported_messages WHERE source_id IS NULL
            AND imported_at < statement_timestamp() - interval '365 days'
            AND (CAST(:user AS uuid) IS NULL OR user_id=:user)"""),
            {"user": user_id},
        ).rowcount


def purge_gmail_imports_all(engine: Engine) -> dict[str, int]:
    """Operator helper: old unused imported sources, then year-old tombstones."""
    return {"sources": purge_imported_sources(engine), "records": purge_tombstones(engine)}

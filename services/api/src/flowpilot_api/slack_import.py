"""Import Slack messages marked with the inbox tray emoji, one click at a time (0118).

Like the Gmail import, a click claims the connection, reads Slack with no database
transaction open, then stores everything in one transaction that first re-checks the
connection and the person's role. A per-account ledger keeps a message from being
imported twice while the connection lasts.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from flowpilot_api.gmail_import import purge_imported_sources, purge_tombstones
from flowpilot_api.member_context import resolve_member
from flowpilot_api.provider_connections import (
    Claim,
    ConnectionChanged,
    ConnectionExpired,
    ConnectionStorageUnavailable,
    ProviderUnavailable,
)
from flowpilot_api.slack_client import (
    ReactionPage,
    SlackClient,
    SlackRateLimited,
    SlackRejected,
    SlackTokenDead,
    SlackTooLarge,
    SlackUnavailable,
)
from flowpilot_api.slack_connections import SLACK, SlackConnectionService, forget_messages
from flowpilot_api.slack_text import SlackMessage, reduce_item, to_source
from flowpilot_api.token_crypto import Sealed
from flowpilot_api.work_service import Principal, WorkService

IMPORT_LIMIT = 20
PAGE_SIZE = 50
SMALL_PAGE = 5  # After a page that was too large.
LIST_PAGES = 10
BUDGET_SECONDS = 20.0

Stopped = Literal["busy", "unavailable", "deadline"]


@dataclass(frozen=True)
class SlackImportResult:
    imported: int
    more: bool
    stopped: Stopped | None


class SlackImportService:
    def __init__(
        self,
        connections: SlackConnectionService,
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

    def _known(self, user_id: UUID, messages: list[SlackMessage]) -> set[tuple[str, str]]:
        with self.engine.connect() as c:
            found = c.execute(
                text("""SELECT channel_id, message_ts FROM slack_imported_messages
                WHERE user_id=:user AND team_id=:team AND message_ts = ANY(:ts)"""),
                {
                    "user": user_id,
                    "team": self.connections.team_id,
                    "ts": [m.ts for m in messages],
                },
            ).all()
        return {(row.channel_id, row.message_ts) for row in found}

    @staticmethod
    def _page(client: SlackClient, token: str, cursor: str | None) -> ReactionPage:
        try:
            return client.reactions(token, cursor, PAGE_SIZE)
        except SlackTooLarge:
            return client.reactions(token, cursor, SMALL_PAGE)

    def _read(self, claim: Claim) -> tuple[list[SlackMessage], bool, Stopped | None]:
        """Up to 20 new marked messages, newest mark first. No transaction is open."""
        deadline = self.clock() + BUDGET_SECONDS
        _, client = self.connections.require()
        token = self.connections.unseal(claim)
        found: dict[tuple[str, str], SlackMessage] = {}
        cursor: str | None = None
        stopped: Stopped | None = None
        try:
            me = client.identity(token)
            if me.team_id != self.connections.team_id:
                raise ProviderUnavailable
            for number in range(LIST_PAGES):
                try:
                    page = self._page(client, token, cursor)
                except SlackTokenDead:
                    raise
                except (SlackUnavailable, SlackRejected) as exc:
                    if number == 0:
                        raise
                    stopped = "busy" if isinstance(exc, SlackRateLimited) else "unavailable"
                    break
                marked = [m for i in page.items if (m := reduce_item(i, me.user_id)) is not None]
                known = self._known(claim.user_id, marked) if marked else set()
                for m in marked:
                    if (m.channel, m.ts) not in known:
                        found.setdefault((m.channel, m.ts), m)
                cursor = page.next_cursor
                if cursor is None or len(found) >= IMPORT_LIMIT:
                    break
                if self.clock() > deadline:
                    stopped = "deadline"
                    break
        except SlackTokenDead as exc:
            # The person removed the app in Slack, or the account is gone. Expiring the
            # connection also deletes what was imported.
            if self.connections.mark_expired(claim.id, claim.user_id, claim.version):
                raise ConnectionExpired from exc
            raise ConnectionChanged from exc  # Reconnected or removed meanwhile.
        except (SlackUnavailable, SlackRejected) as exc:
            raise ProviderUnavailable from exc
        more = len(found) > IMPORT_LIMIT or cursor is not None
        return list(found.values())[:IMPORT_LIMIT], more, stopped

    def _store(
        self, principal: Principal, workspace_id: UUID, claim: Claim, messages: list[SlackMessage]
    ) -> int:
        stored = 0
        with self.engine.begin() as c:
            self.connections.require_unchanged(c, claim)
            member = self._member(c, principal, workspace_id)
            # Oldest mark first, so the newest ends up at the top of the inbox.
            for message in reversed(messages):
                key = {
                    "user": member.user_id,
                    "team": self.connections.team_id,
                    "channel": message.channel,
                    "ts": message.ts,
                }
                try:
                    with c.begin_nested():
                        claimed = c.execute(
                            text("""INSERT INTO slack_imported_messages
                            (user_id, team_id, channel_id, message_ts)
                            VALUES (:user, :team, :channel, :ts) ON CONFLICT DO NOTHING
                            RETURNING message_ts"""),
                            key,
                        ).first()
                        if claimed is None:
                            continue
                        fields = to_source(message)
                        source = self.work.insert_source(
                            c,
                            member,
                            reference=fields["reference"],
                            summary=fields["summary"],
                            excerpt=fields["excerpt"],
                        )
                        # now() is one instant for the whole transaction; the inbox sorts
                        # by this time, so give each message its own.
                        c.execute(
                            text(
                                "UPDATE source_items SET created_at=clock_timestamp() WHERE id=:id"
                            ),
                            {"id": source},
                        )
                        c.execute(
                            text("""UPDATE slack_imported_messages SET source_id=:source
                            WHERE user_id=:user AND team_id=:team AND channel_id=:channel
                            AND message_ts=:ts"""),
                            {**key, "source": source},
                        )
                except IntegrityError:
                    continue  # A hand-made source already uses this reference.
                stored += 1
        return stored

    def import_marked(self, principal: Principal, workspace_id: UUID) -> SlackImportResult:
        self.connections.require()
        try:
            with self.engine.begin() as c:
                member = self._member(c, principal, workspace_id)
                claim = self.connections.claim_import(c, member.user_id)
            messages, more, stopped = self._read(claim)
            stored = self._store(principal, workspace_id, claim, messages) if messages else 0
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        try:
            purge_imported_sources(
                self.engine,
                user_id=claim.user_id,
                batch=10,
                batches=1,
                ledger="slack_imported_messages",
            )
            purge_tombstones(self.engine, user_id=claim.user_id, ledger="slack_imported_messages")
        except SQLAlchemyError:
            pass  # The import is stored; the operator command purges later.
        return SlackImportResult(stored, more, stopped)


def export_imported(connection: Connection, user_id: UUID, limit: int) -> list[dict[str, Any]]:
    """The newest ledger rows: which messages were imported, never their text."""
    return [
        dict(row)
        for row in connection.execute(
            text("""SELECT team_id, channel_id, message_ts, source_id, imported_at
            FROM slack_imported_messages WHERE user_id=:user
            ORDER BY imported_at DESC, channel_id, message_ts LIMIT :limit"""),
            {"user": user_id, "limit": limit},
        ).mappings()
    ]


def purge_slack_imports_all(engine: Engine) -> dict[str, int]:
    """Operator helper: old unused imported sources, then year-old tombstones."""
    return {
        "sources": purge_imported_sources(engine, ledger="slack_imported_messages"),
        "records": purge_tombstones(engine, ledger="slack_imported_messages"),
    }


def forget_leftovers(engine: Engine) -> int:
    """Delete messages of people without an active connection. There should be none."""
    without = """SELECT DISTINCT l.user_id FROM slack_imported_messages l
        WHERE NOT EXISTS (SELECT 1 FROM provider_connections p
            WHERE p.user_id=l.user_id AND p.provider='slack' AND p.status='active')"""
    with engine.connect() as c:
        users = c.execute(text(without)).scalars().all()
    forgotten = 0
    for user_id in users:
        with engine.begin() as c:
            # Connecting takes this lock too, so the second look is final.
            c.execute(
                text("SELECT 1 FROM users WHERE id=:user FOR NO KEY UPDATE"), {"user": user_id}
            )
            if c.execute(text(without + " AND l.user_id=:user"), {"user": user_id}).first():
                forgotten += forget_messages(c, user_id)
    return forgotten


def count_active(engine: Engine) -> int:
    with engine.connect() as c:
        return c.execute(
            text("""SELECT count(*) FROM provider_connections
            WHERE provider='slack' AND status='active'""")
        ).scalar_one()


def expire_removed(
    service: SlackConnectionService,
    *,
    seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, int]:
    """Ask Slack about every connection, and end those whose app or account is gone.

    Slack requires deleting the data within 14 business days of a removal, and nothing
    tells FlowPilot about one. Returns how many ended and how many could not be checked.
    After ``seconds``, the connections that are left count as not checked.
    """
    _, client = service.require()
    with service.engine.connect() as c:
        rows = (
            c.execute(
                text("""SELECT id, user_id, version, key_id, token_nonce, token_ciphertext
                FROM provider_connections WHERE provider=:provider AND status='active'
                ORDER BY id"""),
                {"provider": SLACK.name},
            )
            .mappings()
            .all()
        )
    ended = unchecked = 0
    started = clock()
    for done, row in enumerate(rows):
        if seconds is not None and clock() - started >= seconds:
            return ended, unchecked + len(rows) - done
        sealed = Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"])
        try:
            client.identity(service.unseal_stored(row["id"], row["user_id"], sealed))
        except SlackTokenDead:
            ended += service.mark_expired(row["id"], row["user_id"], row["version"])
        except (SlackUnavailable, SlackRejected, ProviderUnavailable):
            unchecked += 1
    return ended, unchecked

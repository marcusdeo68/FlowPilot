"""Save a reply to an imported email as a Gmail draft, after the person approves it (0121a).

Nothing is ever sent. The steps follow the Gmail import: a short transaction checks
and locks, Google is called with no transaction open, and a second transaction
records the outcome only if nothing changed meanwhile.

An approval binds the person, the reply's version and a hash of everything that
would reach Gmail, and expires. Any edit makes a new version, so an old approval no
longer matches. Gmail has no idempotency key for drafts: each reply carries a fixed
``Message-ID`` marker, and an attempt with no usable answer is ``uncertain`` until
the person checks Gmail for that marker.
"""

import secrets
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from flowpilot_api.gmail_connections import GmailConnectionService
from flowpilot_api.gmail_draft_client import (
    CreatedDraft,
    DraftRefused,
    DraftUncertain,
    GmailDraftClient,
)
from flowpilot_api.gmail_drafts import GmailDraftConnectionService
from flowpilot_api.google_client import (
    GoogleNotFound,
    GoogleRejected,
    GoogleUnavailable,
)
from flowpilot_api.member_context import resolve_member
from flowpilot_api.provider_connections import (
    Claim,
    ConnectionChanged,
    ConnectionExpired,
    ConnectionStorageUnavailable,
    ProviderDisabled,
    ProviderUnavailable,
)
from flowpilot_api.reply_mime import (
    ReplyTarget,
    build_raw,
    clean_body,
    payload_hash,
    reply_target,
)
from flowpilot_api.work_service import Principal

APPROVAL_SECONDS = 15 * 60
LEASE_SECONDS = 60  # A save still "saving" after this is treated as uncertain.
QUIET_SECONDS = 120  # How long Google may still finish a lost request.
VERIFY_PAGES = 5
CREATE_BY_SECONDS = 30  # No create starts later than this into an attempt.
VERIFY_GETS = 30
EDITABLE = ("editing", "approved", "failed")


def _token(connections, claim: Claim):
    """A fresh access token. Any Google failure while refreshing is an outage here."""
    try:
        return connections.access_token(claim)
    except (GoogleUnavailable, GoogleRejected) as exc:
        raise ProviderUnavailable from exc


class ReplyNotFound(Exception):
    """No such reply, or the email is not this person's imported email."""


class ReplyExists(Exception):
    pass


class ReplyConflict(Exception):
    """The request does not fit the reply's state. ``reason`` is shown to the person."""

    def __init__(self, reason: str, retry_after: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


class EmailGone(Exception):
    """The email is no longer in the connected Gmail account."""


@dataclass(frozen=True)
class _Reply:
    row: dict[str, Any]

    @property
    def target(self) -> ReplyTarget:
        r = self.row
        return ReplyTarget(
            r["to_address"],
            r["reply_to_differs"],
            r["subject"],
            r["in_reply_to"],
            r["references_header"],
        )

    def digest(self, body: str | None = None, version: int | None = None) -> str:
        r = self.row
        return payload_hash(
            account=r["account_email"],
            target=self.target,
            body=r["body"] if body is None else body,
            thread_id=r["thread_id"],
            version=r["version"] if version is None else version,
        )


def _same(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a.casefold() == b.casefold()


class ReplyDraftService:
    def __init__(
        self,
        engine: Engine,
        gmail: GmailConnectionService,
        drafts: GmailDraftConnectionService,
        *,
        approval_seconds: int = APPROVAL_SECONDS,
        lease_seconds: int = LEASE_SECONDS,
        quiet_seconds: int = QUIET_SECONDS,
        create_by_seconds: float = CREATE_BY_SECONDS,
    ):
        self.engine = engine
        self.gmail = gmail
        self.drafts = drafts
        self.approval_seconds = approval_seconds
        self.lease_seconds = lease_seconds
        self.quiet_seconds = quiet_seconds
        self.create_by_seconds = create_by_seconds
        # A create starts by create_by_seconds. Its request is bounded by the HTTP
        # client's per-step timeouts plus the TOTAL_SECONDS read deadline, so it can
        # outlast the lease (the reply then shows "uncertain" until the outcome is
        # recorded), but it ends well inside the default quiet period.
        assert create_by_seconds < lease_seconds

    @property
    def enabled(self) -> bool:
        return self.gmail.enabled and self.drafts.enabled

    def _require(self) -> None:
        if not self.enabled:
            raise ProviderDisabled

    # Reading and locking

    def _message_id(
        self, c: Connection, principal: Principal, workspace_id: UUID, source_id: UUID
    ) -> tuple[UUID, str]:
        """The person's write membership, then their imported email's Gmail ID."""
        member = resolve_member(
            c,
            issuer=principal.issuer,
            subject=principal.subject,
            workspace_id=workspace_id,
            write=True,
        )
        message_id = c.execute(
            text("""SELECT g.message_id FROM source_items s
            JOIN gmail_imported_messages g ON g.source_id=s.id AND g.user_id=s.owner_id
            WHERE s.workspace_id=:workspace AND s.id=:source AND s.owner_id=:user
            FOR KEY SHARE OF s"""),
            {"workspace": workspace_id, "source": source_id, "user": member.user_id},
        ).scalar_one_or_none()
        if message_id is None:
            raise ReplyNotFound
        return member.user_id, message_id

    def _locked(
        self, c: Connection, principal: Principal, workspace_id: UUID, source_id: UUID
    ) -> tuple[UUID, _Reply]:
        user_id, _ = self._message_id(c, principal, workspace_id, source_id)
        row = (
            c.execute(
                text("""SELECT *, clock_timestamp() AS now FROM reply_drafts
                WHERE workspace_id=:workspace AND source_id=:source AND owner_id=:user
                FOR UPDATE"""),
                {"workspace": workspace_id, "source": source_id, "user": user_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ReplyNotFound
        return user_id, _Reply(dict(row))

    def _event(
        self, c: Connection, workspace_id: UUID, user_id: UUID, draft_id: UUID, operation: str
    ) -> None:
        c.execute(
            text("""INSERT INTO reply_draft_events (id, workspace_id, user_id, draft_id,
            operation) VALUES (:id, :workspace, :user, :draft, :operation)"""),
            {
                "id": uuid4(),
                "workspace": workspace_id,
                "user": user_id,
                "draft": draft_id,
                "operation": operation,
            },
        )

    def _view(self, c: Connection, reply: _Reply) -> dict[str, Any]:
        r = reply.row
        expires = None
        if r["state"] == "approved":
            expires = c.execute(
                text("SELECT expires_at FROM reply_draft_approvals WHERE id=:id"),
                {"id": r["approval_id"]},
            ).scalar_one_or_none()
        retry_after = None
        if r["state"] == "uncertain" and r["attempt_started_at"] is not None:
            waited = (r["now"] - r["attempt_started_at"]).total_seconds()
            retry_after = max(0, int(self.quiet_seconds - waited) + 1)
        return {
            "state": r["state"],
            "version": r["version"],
            "account_email": r["account_email"],
            "to": r["to_address"],
            "reply_to_differs": r["reply_to_differs"],
            "subject": r["subject"],
            "body": r["body"],
            "body_origin": r["body_origin"],
            "payload_sha256": reply.digest(),
            "approval_expires_at": expires,
            "saved_at": r["saved_at"],
            "threaded": r["threaded"],
            "retry_after": retry_after,
        }

    def _expire_lease(self, c: Connection, user_id: UUID, reply: _Reply) -> _Reply:
        """A save that never recorded its outcome may still have created the draft."""
        r = reply.row
        if r["state"] != "saving" or r["attempt_started_at"] is None:
            return reply
        if (r["now"] - r["attempt_started_at"]).total_seconds() < self.lease_seconds:
            return reply
        c.execute(
            text("""UPDATE reply_drafts SET state='uncertain', last_outcome='lease_expired',
            updated_at=clock_timestamp() WHERE id=:id"""),
            {"id": r["id"]},
        )
        self._event(c, r["workspace_id"], user_id, r["id"], "save_uncertain")
        return _Reply({**r, "state": "uncertain", "last_outcome": "lease_expired"})

    def _storage(self, call):
        try:
            return call()
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc

    # AI proposal (0121b). Called inside the AI service's own transactions.

    def ai_email_text(
        self, c: Connection, principal: Principal, workspace_id: UUID, source_id: UUID, version: int
    ) -> str:
        """The email's stored text, if the reply is empty, being edited and at ``version``."""
        self._require()
        _, reply = self._locked(c, principal, workspace_id, source_id)
        r = reply.row
        if r["body"]:
            raise ReplyConflict("not_empty")
        if r["state"] != "editing":
            raise ReplyConflict("locked")
        if r["version"] != version:
            raise ReplyConflict("stale")
        return c.execute(
            text("SELECT excerpt FROM source_items WHERE workspace_id=:workspace AND id=:source"),
            {"workspace": workspace_id, "source": source_id},
        ).scalar_one()

    def apply_ai_body(
        self,
        c: Connection,
        principal: Principal,
        workspace_id: UUID,
        source_id: UUID,
        version: int,
        body: str,
    ) -> dict[str, Any]:
        """Write the AI's text only if nothing changed since ``version`` was read."""
        self._require()
        body = clean_body(body)
        user_id, reply = self._locked(c, principal, workspace_id, source_id)
        r = reply.row
        if r["state"] != "editing" or r["version"] != version or r["body"]:
            raise ReplyConflict("changed")
        c.execute(
            text("""UPDATE reply_drafts SET body=:body, body_origin='ai', version=version+1,
            updated_at=clock_timestamp() WHERE id=:id"""),
            {"body": body, "id": r["id"]},
        )
        self._event(c, workspace_id, user_id, r["id"], "ai_filled")
        _, reply = self._locked(c, principal, workspace_id, source_id)
        return self._view(c, reply)

    # Steps the person takes

    def get(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> dict[str, Any]:
        self._require()

        def run():
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, self._expire_lease(c, user_id, reply))

        return self._storage(run)

    def prepare(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> dict[str, Any]:
        """Read the email's headers from Gmail again, then start an empty reply.

        Raises ``ReplyExists``, ``NotConnected``, ``ConnectionExpired``, ``ReplyConflict``
        (different accounts), ``EmailGone``, ``NoReplyAddress`` or ``ProviderUnavailable``.
        """
        self._require()

        def check() -> tuple[UUID, str, Claim, Claim]:
            with self.engine.begin() as c:
                user_id, message_id = self._message_id(c, principal, workspace_id, source_id)
                if c.execute(
                    text("SELECT 1 FROM reply_drafts WHERE workspace_id=:w AND source_id=:s"),
                    {"w": workspace_id, "s": source_id},
                ).first():
                    raise ReplyExists
                read, draft = self.gmail.current(c, user_id), self.drafts.current(c, user_id)
                if not _same(read.account.email, draft.account.email):
                    raise ReplyConflict("different_accounts")
                return user_id, message_id, read, draft

        user_id, message_id, read, draft = self._storage(check)
        client, token = _token(self.gmail, read)
        try:
            found = client.reply_headers(token, message_id)
        except GoogleNotFound as exc:
            raise EmailGone from exc
        except (GoogleUnavailable, GoogleRejected) as exc:
            raise ProviderUnavailable from exc
        target = reply_target(found.headers)  # Raises NoReplyAddress.

        def store() -> dict[str, Any]:
            with self.engine.begin() as c:
                again, _ = self._message_id(c, principal, workspace_id, source_id)
                now = self.drafts.current(c, again)
                if (
                    again != user_id
                    or now.id != draft.id
                    or not _same(now.account.email, draft.account.email)
                ):
                    raise ConnectionChanged
                draft_id = uuid4()
                try:
                    with c.begin_nested():
                        c.execute(
                            text("""INSERT INTO reply_drafts (id, workspace_id, source_id,
                            owner_id, gmail_message_id, thread_id, account_email, to_address,
                            reply_to_differs, subject, in_reply_to, references_header, marker)
                            VALUES (:id, :workspace, :source, :owner, :message, :thread,
                            :account, :to, :differs, :subject, :in_reply_to, :references,
                            :marker)"""),
                            {
                                "id": draft_id,
                                "workspace": workspace_id,
                                "source": source_id,
                                "owner": user_id,
                                "message": message_id,
                                "thread": found.thread_id,
                                "account": now.account.email,
                                "to": target.to,
                                "differs": target.reply_to_differs,
                                "subject": target.subject,
                                "in_reply_to": target.in_reply_to,
                                "references": target.references,
                                "marker": secrets.token_hex(16),
                            },
                        )
                except IntegrityError as exc:
                    raise ReplyExists from exc
                self._event(c, workspace_id, user_id, draft_id, "prepared")
                _, reply = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, reply)

        return self._storage(store)

    def edit(
        self, principal: Principal, workspace_id: UUID, source_id: UUID, version: int, body: str
    ) -> dict[str, Any]:
        """Change the text. A new version, so any approval no longer matches."""
        self._require()
        body = clean_body(body)

        def run():
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                reply = self._expire_lease(c, user_id, reply)
                r = reply.row
                if r["state"] not in EDITABLE:
                    raise ReplyConflict("locked")
                if r["version"] != version:
                    raise ReplyConflict("stale")
                c.execute(
                    text("""UPDATE reply_drafts SET body=:body, body_origin='person',
                    version=version+1, state='editing', approval_id=NULL,
                    updated_at=clock_timestamp() WHERE id=:id"""),
                    {"body": body, "id": r["id"]},
                )
                if r["state"] == "approved":
                    self._event(c, workspace_id, user_id, r["id"], "approval_invalidated")
                self._event(c, workspace_id, user_id, r["id"], "edited")
                _, reply = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, reply)

        return self._storage(run)

    def approve(
        self, principal: Principal, workspace_id: UUID, source_id: UUID, version: int, digest: str
    ) -> dict[str, Any]:
        """Approve exactly what the person saw: this version and this payload."""
        self._require()

        def run():
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                reply = self._expire_lease(c, user_id, reply)
                r = reply.row
                if r["state"] not in EDITABLE:
                    raise ReplyConflict("locked")
                if r["version"] != version or reply.digest() != digest:
                    raise ReplyConflict("stale")
                if not r["body"].strip():
                    raise ReplyConflict("empty")
                approval = uuid4()
                c.execute(
                    text("""INSERT INTO reply_draft_approvals (id, draft_id, user_id,
                    draft_version, payload_sha256, expires_at) VALUES (:id, :draft, :user,
                    :version, :digest, clock_timestamp() + make_interval(secs => :seconds))"""),
                    {
                        "id": approval,
                        "draft": r["id"],
                        "user": user_id,
                        "version": version,
                        "digest": digest,
                        "seconds": self.approval_seconds,
                    },
                )
                c.execute(
                    text("""UPDATE reply_drafts SET state='approved', approval_id=:approval,
                    updated_at=clock_timestamp() WHERE id=:id"""),
                    {"approval": approval, "id": r["id"]},
                )
                self._event(c, workspace_id, user_id, r["id"], "approved")
                _, reply = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, reply)

        return self._storage(run)

    def save(
        self,
        principal: Principal,
        workspace_id: UUID,
        source_id: UUID,
        version: int,
        digest: str,
        request_id: UUID,
    ) -> dict[str, Any]:
        """Create the approved draft in Gmail, once.

        The same ``request_id`` again returns the recorded outcome and never calls
        Google twice. After an earlier attempt, Gmail is searched for the draft first.
        """
        self._require()

        def begin() -> tuple[UUID, _Reply, Claim, bool] | dict[str, Any]:
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                reply = self._expire_lease(c, user_id, reply)
                r = reply.row
                if r["idempotency_key"] == request_id:
                    if r["state"] == "saving":
                        raise ReplyConflict("running", retry_after=5)
                    return self._view(c, reply)
                if r["state"] == "saving":
                    raise ReplyConflict("running", retry_after=5)
                if r["state"] != "approved":
                    raise ReplyConflict("not_approved")
                if r["version"] != version or reply.digest() != digest:
                    raise ReplyConflict("stale")
                valid = c.execute(
                    text("""SELECT 1 FROM reply_draft_approvals WHERE id=:id AND draft_id=:draft
                    AND user_id=:user AND draft_version=:version AND payload_sha256=:digest
                    AND expires_at > clock_timestamp()"""),
                    {
                        "id": r["approval_id"],
                        "draft": r["id"],
                        "user": user_id,
                        "version": version,
                        "digest": digest,
                    },
                ).first()
                if valid is None:
                    raise ReplyConflict("approval_expired")
                claim = self.drafts.current(c, user_id)
                if not _same(claim.account.email, r["account_email"]):
                    raise ReplyConflict("different_accounts")
                c.execute(
                    text("""UPDATE reply_drafts SET state='saving', attempts=attempts+1,
                    attempt_started_at=clock_timestamp(), idempotency_key=:key,
                    updated_at=clock_timestamp() WHERE id=:id"""),
                    {"key": request_id, "id": r["id"]},
                )
                self._event(c, workspace_id, user_id, r["id"], "save_started")
                # Every attempt that might have created a draft ends "uncertain", and an
                # uncertain reply cannot be saved again until Check Gmail resolves it.
                # So only a reply once checked and found absent can have a draft in
                # Gmail now (if that check missed it): search before creating again.
                # Kept on the row: events are deleted after a year (0122).
                return user_id, reply, claim, r["checked_absent"]

        clock = time.monotonic()  # Starts after the database's attempt_started_at.
        started = self._storage(begin)
        if isinstance(started, dict):
            return started
        user_id, reply, claim, retried = started
        try:
            outcome, created = self._attempt(claim, reply, retried, clock)
        except Exception:
            # Unknown whether Gmail was reached: record it as uncertain, never failed.
            with suppress(Exception):
                self._finish(principal, workspace_id, source_id, request_id, "error", None)
            raise
        return self._finish(principal, workspace_id, source_id, request_id, outcome, created)

    def _attempt(
        self, claim: Claim, reply: _Reply, retried: bool, clock: float
    ) -> tuple[str, CreatedDraft | None]:
        """Talk to Gmail with no transaction open. Returns the outcome label.

        Nothing reached Gmail unless the outcome is ``created`` or ``no_answer``.
        """
        try:
            client, token = _token(self.drafts, claim)
        except (ConnectionExpired, ConnectionChanged):
            return "access_ended", None
        except ProviderUnavailable:
            return "unavailable", None
        if retried:
            try:
                earlier, complete = self._find(client, token, reply)
            except (GoogleUnavailable, GoogleRejected):
                return "check_unavailable", None
            if earlier is not None:
                return "found", earlier
            if not complete:
                return "check_incomplete", None
        # A create that starts late could still be running when the person may check
        # Gmail (``quiet_seconds`` after the attempt began), so it does not start.
        if time.monotonic() - clock > self.create_by_seconds:
            return "too_slow", None
        r = reply.row
        try:
            created = client.create_draft(
                token, build_raw(reply.target, r["body"], r["marker"]), r["thread_id"]
            )
        except DraftRefused:
            return "refused", None
        except DraftUncertain:
            return "no_answer", None
        return "created", created

    def _finish(
        self,
        principal: Principal,
        workspace_id: UUID,
        source_id: UUID,
        request_id: UUID,
        outcome: str,
        created: CreatedDraft | None,
    ) -> dict[str, Any]:
        unknown = outcome in ("no_answer", "error")
        state = "saved" if created else "uncertain" if unknown else "failed"
        event = {"saved": "saved", "uncertain": "save_uncertain", "failed": "save_failed"}[state]

        def run():
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                r = reply.row
                # Deleted, or overtaken by a crash recovery: record nothing.
                if r["state"] not in ("saving", "uncertain") or r["idempotency_key"] != request_id:
                    return self._view(c, reply)
                self._record(c, user_id, r, state, outcome, created)
                self._event(c, workspace_id, user_id, r["id"], event)
                _, reply = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, reply)

        return self._storage(run)  # ReplyNotFound if the source was deleted meanwhile.

    def _record(
        self,
        c: Connection,
        user_id: UUID,
        r: dict[str, Any],
        state: str,
        outcome: str,
        created: CreatedDraft | None,
    ) -> None:
        c.execute(
            text("""UPDATE reply_drafts SET state=:state, last_outcome=:outcome,
            provider_draft_id=:draft, provider_message_id=:message, threaded=:threaded,
            saved_at=CASE WHEN :saved THEN clock_timestamp() END,
            approval_id=NULL, updated_at=clock_timestamp() WHERE id=:id"""),
            {
                "state": state,
                "outcome": outcome,
                "draft": created.draft_id if created else None,
                "message": created.message_id if created else None,
                "threaded": created.thread_id == r["thread_id"] if created else None,
                "saved": created is not None,
                "id": r["id"],
            },
        )

    def verify(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> dict[str, Any]:
        """After an uncertain save, look in Gmail for the draft's marker."""
        self._require()

        def begin() -> tuple[_Reply, Claim]:
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                reply = self._expire_lease(c, user_id, reply)
                r = reply.row
                if r["state"] != "uncertain":
                    raise ReplyConflict("not_uncertain")
                waited = (r["now"] - r["attempt_started_at"]).total_seconds()
                if waited < self.quiet_seconds:
                    raise ReplyConflict("too_early", int(self.quiet_seconds - waited) + 1)
                claim = self.drafts.current(c, user_id)
                if not _same(claim.account.email, r["account_email"]):
                    raise ReplyConflict("different_accounts")
                return reply, claim

        reply, claim = self._storage(begin)
        client, token = _token(self.drafts, claim)
        try:
            found, complete = self._find(client, token, reply)
        except (GoogleUnavailable, GoogleRejected) as exc:
            raise ProviderUnavailable from exc
        if found is None and not complete:
            # Too many drafts to look through: never report "absent" on a partial search.
            raise ReplyConflict("search_incomplete")

        def record():
            with self.engine.begin() as c:
                user_id, now = self._locked(c, principal, workspace_id, source_id)
                r = now.row
                if r["state"] != "uncertain" or r["attempts"] != reply.row["attempts"]:
                    return self._view(c, now)
                self._record(
                    c,
                    user_id,
                    r,
                    "saved" if found else "failed",
                    "found" if found else "absent",
                    found,
                )
                if found is None:
                    c.execute(
                        text("UPDATE reply_drafts SET checked_absent=true WHERE id=:id"),
                        {"id": r["id"]},
                    )
                self._event(
                    c,
                    workspace_id,
                    user_id,
                    r["id"],
                    "verified_present" if found else "verified_absent",
                )
                _, now = self._locked(c, principal, workspace_id, source_id)
                return self._view(c, now)

        return self._storage(record)

    def _find(
        self, client: GmailDraftClient, token: str, reply: _Reply
    ) -> tuple[CreatedDraft | None, bool]:
        """The draft carrying this reply's marker, and whether every draft was checked.

        Drafts in the email's thread are checked first, then the rest: Gmail may file
        a draft in another thread (FP-083). The search is bounded, and only a search
        that checked every draft may report the draft absent. That needs Gmail's whole
        list in one page: across pages, a draft added or deleted meanwhile can shift a
        page boundary and hide another draft.
        """
        listed: list[CreatedDraft] = []
        page_token, pages = None, 0
        for _ in range(VERIFY_PAGES):
            page = client.list_drafts(token, page_token)
            pages += 1
            listed.extend(page.drafts)
            page_token = page.next_page_token
            if page_token is None:
                break
        complete = pages == 1 and page_token is None and len(listed) <= VERIFY_GETS
        thread = reply.row["thread_id"]
        ordered = sorted(listed, key=lambda draft: draft.thread_id != thread)
        marker = f"<{reply.row['marker']}@flowpilot.invalid>"
        for draft in ordered[:VERIFY_GETS]:
            try:
                header = client.draft_message_id(token, draft.draft_id)
            except GoogleNotFound:
                # Listed but not readable (deleted meanwhile, or trashed): it was not
                # checked, so the search cannot report the draft absent.
                complete = False
                continue
            if header is not None and header.strip() == marker:
                return draft, True
        return None, complete

    def delete(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> None:
        """Forget FlowPilot's copy. A draft saved in Gmail stays there."""
        self._require()

        def run():
            with self.engine.begin() as c:
                user_id, reply = self._locked(c, principal, workspace_id, source_id)
                reply = self._expire_lease(c, user_id, reply)
                r = reply.row
                if r["state"] == "saving":
                    raise ReplyConflict("unresolved", retry_after=5)
                if r["state"] == "uncertain":
                    # After the quiet period the person may give up on it: a draft
                    # that was saved stays in Gmail either way.
                    waited = (r["now"] - r["attempt_started_at"]).total_seconds()
                    if waited < self.quiet_seconds:
                        raise ReplyConflict("unresolved", int(self.quiet_seconds - waited) + 1)
                c.execute(text("DELETE FROM reply_drafts WHERE id=:id"), {"id": reply.row["id"]})
                self._event(c, workspace_id, user_id, reply.row["id"], "deleted")

        self._storage(run)


def export_replies(
    c: Connection, workspace_id: UUID, user_id: UUID, limit: int
) -> dict[str, list[dict[str, Any]]]:
    """This person's replies in this workspace, their approvals and recent events."""
    replies = [
        dict(row)
        for row in c.execute(
            text("""SELECT id, source_id, account_email, to_address, reply_to_differs, subject,
            body, body_origin, version, state, attempts, last_outcome, checked_absent, provider_draft_id,
            threaded, saved_at, created_at, updated_at FROM reply_drafts
            WHERE workspace_id=:workspace AND owner_id=:user ORDER BY created_at, id
            LIMIT :limit"""),
            {"workspace": workspace_id, "user": user_id, "limit": limit},
        ).mappings()
    ]
    approvals = [
        dict(row)
        for row in c.execute(
            text("""SELECT a.draft_id, a.draft_version, a.payload_sha256, a.approved_at,
            a.expires_at FROM reply_draft_approvals a JOIN reply_drafts d ON d.id=a.draft_id
            WHERE d.workspace_id=:workspace AND a.user_id=:user
            ORDER BY a.approved_at, a.id LIMIT :limit"""),
            {"workspace": workspace_id, "user": user_id, "limit": limit},
        ).mappings()
    ]
    events = [
        dict(row)
        for row in c.execute(
            text("""SELECT draft_id, operation, occurred_at FROM reply_draft_events
            WHERE workspace_id=:workspace AND user_id=:user
            ORDER BY occurred_at DESC, id DESC LIMIT :limit"""),
            {"workspace": workspace_id, "user": user_id, "limit": limit},
        ).mappings()
    ]
    return {"replies": replies, "approvals": approvals, "reply_events": events}


def purge_reply_events(engine: Engine, *, batch: int = 1000) -> int:
    """Delete reply events over 365 days old. They hold no content."""
    total, deleted = 0, batch
    while deleted == batch:
        with engine.begin() as c:
            deleted = c.execute(
                text("""DELETE FROM reply_draft_events WHERE id IN (SELECT id
                FROM reply_draft_events WHERE occurred_at < statement_timestamp()
                - interval '365 days' LIMIT :batch)"""),
                {"batch": batch},
            ).rowcount
        total += deleted
    return total


def delete_replies_for_user(c: Connection, user_id: UUID) -> tuple[int, int]:
    """Operator deletion: the person's replies (approvals go with them) and events."""
    replies = c.execute(
        text("DELETE FROM reply_drafts WHERE owner_id=:user"), {"user": user_id}
    ).rowcount
    events = c.execute(
        text("DELETE FROM reply_draft_events WHERE user_id=:user"), {"user": user_id}
    ).rowcount
    return replies, events

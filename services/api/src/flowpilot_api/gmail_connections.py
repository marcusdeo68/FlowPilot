"""Connect and disconnect one person's Gmail account, read-only (0111).

Off unless ``FLOWPILOT_GMAIL=1``. A connection belongs to the signed-in account, never
to a workspace, and no other member can see or use it. Starting a connection stores
only digests of a fresh OAuth ``state`` and PKCE verifier, bound to the browser
session that started it; the verifier itself waits in a path-scoped cookie. Finishing
consumes that record exactly once, exchanges the code, requires exactly the
``gmail.readonly`` scope, and stores the refresh token only as AES-256-GCM ciphertext.
Disconnecting deletes the stored token first, then asks Google to revoke the grant.
"""

import base64
import hashlib
import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.browser_sessions import credential_digest
from flowpilot_api.google_client import (
    AUTHORIZE_URL,
    GMAIL_READONLY,
    GoogleClient,
    GoogleRejected,
    GoogleUnavailable,
    HttpGoogleClient,
)
from flowpilot_api.token_crypto import Sealed, TokenKeys, TokenUnreadable, token_aad
from flowpilot_api.work_service import Principal

GMAIL_PATH = "/api/v2/connections/gmail"
PENDING_COOKIE = "flowpilot_gmail"
PENDING_SECONDS = 600
PROVIDER = "gmail"
# Shown next to Connect; a start must name the version the person saw.
DISCLOSURE_VERSION = 1
DISCLOSURE = (
    "Connecting lets FlowPilot read your Gmail. Google grants read access to the whole"
    " mailbox; FlowPilot only imports emails you give the label FlowPilot, and never"
    " changes, sends or deletes anything in Gmail. You can disconnect at any time."
)
_CLIENT_ID = re.compile(r"[0-9A-Za-z._-]{1,250}\.apps\.googleusercontent\.com")
_SECRET = re.compile(r"[\x21-\x7e]{8,200}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_USER = "SELECT id FROM users WHERE issuer=:issuer AND subject=:subject"
EXPORT_LIMIT = 1000


class GmailDisabled(Exception):
    pass


class GmailNotRegistered(Exception):
    """The account has no FlowPilot profile yet, so it cannot own a connection."""


class InvalidConnectTransaction(Exception):
    """Unknown, expired, reused, or another session's pending connection."""


class GmailStorageUnavailable(Exception):
    pass


class StaleGmailDisclosure(Exception):
    pass


class GmailGrantRefused(Exception):
    """Google answered, but the grant cannot be used. ``reason`` is a fixed label."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class GmailUnavailable(Exception):
    pass


def _digest(value: str) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise InvalidConnectTransaction
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(bytes.fromhex(_digest(verifier))).decode().rstrip("=")


@dataclass(frozen=True)
class GmailSettings:
    enabled: bool
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    keys: TokenKeys | None = field(default=None, repr=False)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "GmailSettings":
        env = os.environ if environ is None else environ
        flag = env.get("FLOWPILOT_GMAIL", "0")
        if flag not in ("0", "1"):
            raise ValueError("Set FLOWPILOT_GMAIL to 0 or 1")
        if flag == "0":
            return cls(enabled=False)
        client_id = env.get("FLOWPILOT_GOOGLE_CLIENT_ID", "")
        if not _CLIENT_ID.fullmatch(client_id):
            raise ValueError("Gmail connections require a Google FLOWPILOT_GOOGLE_CLIENT_ID")
        secret = env.get("FLOWPILOT_GOOGLE_CLIENT_SECRET", "")
        if not _SECRET.fullmatch(secret):
            raise ValueError("Gmail connections require FLOWPILOT_GOOGLE_CLIENT_SECRET")
        return cls(True, client_id, secret, TokenKeys.from_environment(env))


@dataclass(frozen=True)
class PendingConnection:
    authorization_url: str = field(repr=False)
    verifier: str = field(repr=False)


class GmailConnectionService:
    def __init__(
        self,
        engine: Engine,
        settings: GmailSettings,
        *,
        origin: str | None,
        client: GoogleClient | None = None,
    ):
        self.engine = engine
        self.settings = settings
        self.redirect = ""
        self.client: GoogleClient | None = None
        if not settings.enabled:
            return
        if origin is None:
            raise ValueError("Gmail connections require FLOWPILOT_BROWSER_ORIGIN")
        self.redirect = origin + GMAIL_PATH + "/callback"
        self.client = client or HttpGoogleClient(settings.client_id, settings.client_secret)

    @classmethod
    def from_environment(cls, engine: Engine, origin: str | None) -> "GmailConnectionService":
        return cls(engine, GmailSettings.from_environment(), origin=origin)

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def _require(self) -> tuple[TokenKeys, GoogleClient]:
        if not self.settings.enabled or self.settings.keys is None or self.client is None:
            raise GmailDisabled
        return self.settings.keys, self.client

    def _user_id(self, connection: Connection, principal: Principal, *, lock=False) -> UUID:
        query = _USER + (" FOR NO KEY UPDATE" if lock else "")
        user_id = connection.execute(
            text(query), {"issuer": principal.issuer, "subject": principal.subject}
        ).scalar_one_or_none()
        if user_id is None:
            raise GmailNotRegistered
        return user_id

    def status(self, principal: Principal) -> dict[str, Any]:
        self._require()
        try:
            with self.engine.connect() as c:
                user_id = c.execute(
                    text(_USER), {"issuer": principal.issuer, "subject": principal.subject}
                ).scalar_one_or_none()
                row = (
                    None
                    if user_id is None
                    else c.execute(
                        text("""SELECT account_email, status, connected_at, last_import_at
                        FROM provider_connections WHERE user_id=:user AND provider='gmail'"""),
                        {"user": user_id},
                    )
                    .mappings()
                    .first()
                )
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        result: dict[str, Any] = {
            "available": True,
            "disclosure_version": DISCLOSURE_VERSION,
            "disclosure": DISCLOSURE,
            "connected": row is not None,
        }
        if row is not None:
            result |= dict(row)
        return result

    def start(
        self, principal: Principal, session_credential: str, disclosure_version: int
    ) -> PendingConnection:
        self._require()
        if disclosure_version != DISCLOSURE_VERSION:
            raise StaleGmailDisclosure
        session = credential_digest(session_credential)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                # Only the newest pending connection of an account can finish.
                c.execute(
                    text("""UPDATE gmail_connect_transactions SET consumed_at=clock_timestamp()
                    WHERE user_id=:user AND consumed_at IS NULL"""),
                    {"user": user_id},
                )
                c.execute(
                    text("""INSERT INTO gmail_connect_transactions
                    (id, user_id, state_hash, verifier_hash, session_digest, redirect_uri,
                     client_id)
                    VALUES (:id, :user, :state, :verifier, :session, :redirect, :client)"""),
                    {
                        "id": uuid4(),
                        "user": user_id,
                        "state": _digest(state),
                        "verifier": _digest(verifier),
                        "session": session,
                        "redirect": self.redirect,
                        "client": self.settings.client_id,
                    },
                )
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        url = (
            AUTHORIZE_URL
            + "?"
            + urlencode(
                {
                    "response_type": "code",
                    "client_id": self.settings.client_id,
                    "redirect_uri": self.redirect,
                    "scope": GMAIL_READONLY,
                    "access_type": "offline",
                    "prompt": "consent",
                    "state": state,
                    "code_challenge": challenge(verifier),
                    "code_challenge_method": "S256",
                }
            )
        )
        return PendingConnection(url, verifier)

    def consume(
        self, principal: Principal, session_credential: str, state: str, verifier: str
    ) -> None:
        """Claim the pending connection once, for this account and browser session only."""
        self._require()
        params: dict[str, object] = {
            "state": _digest(state),
            "verifier": _digest(verifier),
            "session": credential_digest(session_credential),
            "redirect": self.redirect,
            "client": self.settings.client_id,
        }
        try:
            with self.engine.begin() as c:
                params["user"] = self._user_id(c, principal)
                c.execute(
                    text("""SELECT id FROM gmail_connect_transactions
                    WHERE state_hash=:state FOR UPDATE"""),
                    params,
                ).all()
                claimed = c.execute(
                    text("""UPDATE gmail_connect_transactions SET consumed_at=clock_timestamp()
                    WHERE state_hash=:state AND verifier_hash=:verifier AND user_id=:user
                    AND session_digest=:session AND redirect_uri=:redirect
                    AND client_id=:client AND consumed_at IS NULL
                    AND expires_at > clock_timestamp() RETURNING id"""),
                    params,
                ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        if claimed is None:
            raise InvalidConnectTransaction

    def finish(self, principal: Principal, code: str, verifier: str) -> str:
        """Exchange a claimed code and store the sealed refresh token. Returns the address."""
        keys, client = self._require()
        try:
            grant = client.exchange_code(code, verifier, self.redirect)
            if grant.token_type.lower() != "bearer":
                raise GmailGrantRefused("token_type")
            # Only the read scope: anything missing or extra is refused, nothing stored.
            if grant.scopes != frozenset({GMAIL_READONLY}):
                raise GmailGrantRefused("scope")
            if grant.refresh_token is None:
                raise GmailGrantRefused("no_refresh_token")
            address = client.profile(grant.access_token)
        except GoogleUnavailable as exc:
            raise GmailUnavailable from exc
        except GoogleRejected as exc:
            raise GmailGrantRefused("rejected") from exc
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                previous = (
                    c.execute(
                        text("""SELECT id, account_email, key_id, token_nonce, token_ciphertext
                        FROM provider_connections
                        WHERE user_id=:user AND provider='gmail' FOR UPDATE"""),
                        {"user": user_id},
                    )
                    .mappings()
                    .first()
                )
                existing = previous["id"] if previous is not None else None
                connection_id = existing or uuid4()
                sealed = keys.seal(grant.refresh_token, token_aad(connection_id, user_id, PROVIDER))
                values = {
                    "id": connection_id,
                    "user": user_id,
                    "email": address,
                    "scopes": GMAIL_READONLY,
                    "key": sealed.key_id,
                    "nonce": sealed.nonce,
                    "token": sealed.ciphertext,
                }
                if existing is None:
                    c.execute(
                        text("""INSERT INTO provider_connections
                        (id, user_id, provider, account_email, scopes, status, key_id,
                         token_nonce, token_ciphertext)
                        VALUES (:id, :user, 'gmail', :email, :scopes, 'active', :key,
                                :nonce, :token)"""),
                        values,
                    )
                else:
                    # Google keeps one grant per account and project: for the same
                    # Google account the older refresh token is replaced, never
                    # revoked, because revoking it would also revoke the new grant.
                    # A different account's old grant is revoked after commit.
                    c.execute(
                        text("""UPDATE provider_connections SET account_email=:email,
                        status='active', key_id=:key, token_nonce=:nonce,
                        token_ciphertext=:token, connected_at=clock_timestamp(),
                        version=version+1 WHERE id=:id"""),
                        values,
                    )
                self._event(
                    c, user_id, connection_id, "connected" if existing is None else "reconnected"
                )
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        if (
            previous is not None
            and previous["token_ciphertext"] is not None
            and previous["account_email"].lower() != address.lower()
        ):
            self._revoke_replaced(keys, client, previous, user_id)
        return address

    def _revoke_replaced(
        self, keys: TokenKeys, client: GoogleClient, previous: Any, user_id: UUID
    ) -> None:
        """Best effort: revoke the grant of the Google account this reconnect replaced."""
        try:
            token = keys.unseal(
                Sealed(previous["key_id"], previous["token_nonce"], previous["token_ciphertext"]),
                token_aad(previous["id"], user_id, PROVIDER),
            )
            revoked = client.revoke(token)
        except TokenUnreadable:
            revoked = False
        try:
            with self.engine.begin() as c:
                self._event(c, user_id, previous["id"], "revoked" if revoked else "revoke_failed")
        except SQLAlchemyError:
            pass  # The new connection is stored; only the outcome record is missing.

    @staticmethod
    def _event(c: Connection, user_id: UUID, connection_id: UUID, operation: str) -> None:
        c.execute(
            text("""INSERT INTO provider_connection_events
            (id, user_id, connection_id, provider, operation)
            VALUES (:id, :user, :connection, 'gmail', :operation)"""),
            {"id": uuid4(), "user": user_id, "connection": connection_id, "operation": operation},
        )

    def disconnect(self, principal: Principal) -> dict[str, bool]:
        """Delete the stored token, then ask Google to revoke the grant (best effort)."""
        keys, client = self._require()
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                row = (
                    c.execute(
                        text("""DELETE FROM provider_connections
                        WHERE user_id=:user AND provider='gmail'
                        RETURNING id, key_id, token_nonce, token_ciphertext"""),
                        {"user": user_id},
                    )
                    .mappings()
                    .first()
                )
                if row is None:
                    return {"disconnected": False, "revoked": False}
                self._event(c, user_id, row["id"], "disconnected")
        except SQLAlchemyError as exc:
            raise GmailStorageUnavailable from exc
        revoked = False
        if row["token_ciphertext"] is not None:
            try:
                token = keys.unseal(
                    Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
                    token_aad(row["id"], user_id, PROVIDER),
                )
                revoked = client.revoke(token)
            except TokenUnreadable:
                revoked = False
        try:
            with self.engine.begin() as c:
                self._event(c, user_id, row["id"], "revoked" if revoked else "revoke_failed")
        except SQLAlchemyError:
            pass  # The connection is already gone; only the outcome record is missing.
        return {"disconnected": True, "revoked": revoked}


def export_rows(connection: Connection, user_id: UUID, limit: int = EXPORT_LIMIT) -> dict[str, Any]:
    """The account's Gmail connection metadata and newest events; never a token."""
    current = (
        connection.execute(
            text("""SELECT provider, account_email, scopes, status, connected_at, last_import_at
            FROM provider_connections WHERE user_id=:user ORDER BY provider"""),
            {"user": user_id},
        )
        .mappings()
        .all()
    )
    events = (
        connection.execute(
            text("""SELECT provider, operation, occurred_at FROM provider_connection_events
            WHERE user_id=:user ORDER BY occurred_at DESC, id DESC LIMIT :limit"""),
            {"user": user_id, "limit": limit},
        )
        .mappings()
        .all()
    )
    return {"connections": [dict(r) for r in current], "events": [dict(r) for r in events]}


@dataclass(frozen=True)
class DeletedGmailData:
    connections: int
    pending: int
    events: int
    revoked: bool


def delete_for_subject(
    engine: Engine,
    issuer: str,
    subject: str,
    *,
    keys: TokenKeys | None = None,
    client: GoogleClient | None = None,
) -> DeletedGmailData:
    """Operator deletion of one identity's connection, pending starts and events.

    Rows are deleted in one transaction first; revoking at Google afterwards is best
    effort and needs the token keys and a Google client.
    """
    identity = {"issuer": issuer, "subject": subject}
    with engine.begin() as c:
        rows = (
            c.execute(
                text("""DELETE FROM provider_connections p USING users u
                WHERE p.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject
                RETURNING p.id, p.user_id, p.key_id, p.token_nonce, p.token_ciphertext"""),
                identity,
            )
            .mappings()
            .all()
        )
        pending = c.execute(
            text("""DELETE FROM gmail_connect_transactions t USING users u
            WHERE t.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject"""),
            identity,
        ).rowcount
        events = c.execute(
            text("""DELETE FROM provider_connection_events e USING users u
            WHERE e.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject"""),
            identity,
        ).rowcount
    revoked = False
    if keys is not None and client is not None:
        for row in rows:
            if row["token_ciphertext"] is None:
                continue
            try:
                token = keys.unseal(
                    Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
                    token_aad(row["id"], row["user_id"], PROVIDER),
                )
            except TokenUnreadable:
                continue
            revoked = client.revoke(token) or revoked
    return DeletedGmailData(len(rows), pending, events, revoked)


_OLD_CONNECT = """SELECT id FROM gmail_connect_transactions
    WHERE created_at < statement_timestamp() - interval '1 day'
    ORDER BY created_at LIMIT :batch"""
_OLD_EVENTS = """SELECT id FROM provider_connection_events
    WHERE occurred_at < statement_timestamp() - interval '365 days'
    ORDER BY occurred_at LIMIT :batch"""


def purge_gmail_records(connection: Connection, *, batch: int = 1000) -> dict[str, int]:
    """Delete pending connections older than a day and events older than 365 days."""
    if not 1 <= batch <= 10_000:
        raise ValueError("Batch must be between 1 and 10000")
    counts = {}
    for name, query, table in (
        ("gmail_connect_transactions", _OLD_CONNECT, "gmail_connect_transactions"),
        ("provider_connection_events", _OLD_EVENTS, "provider_connection_events"),
    ):
        ids = connection.execute(text(query), {"batch": batch}).scalars().all()
        counts[name] = (
            connection.execute(
                text(f"DELETE FROM {table} WHERE id = ANY(:ids)"), {"ids": ids}
            ).rowcount
            if ids
            else 0
        )
    return counts


def purge_gmail_all(engine: Engine, *, batch: int = 1000) -> dict[str, int]:
    """Operator helper: purge in batches until no Gmail record is past retention."""
    totals = {"gmail_connect_transactions": 0, "provider_connection_events": 0}
    while True:
        with engine.begin() as connection:
            counts = purge_gmail_records(connection, batch=batch)
        for name, count in counts.items():
            totals[name] += count
        if not any(counts.values()):
            return totals

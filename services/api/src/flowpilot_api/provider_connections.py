"""Connect one person's outside account, whichever provider it is (0111, 0116).

A connection belongs to the signed-in account, never to a workspace, and no other
member can see or use it. Starting a connection stores only digests of a fresh OAuth
``state`` and PKCE verifier, bound to the browser session that started it; the
verifier itself waits in a path-scoped cookie. Finishing consumes that record exactly
once, lets the provider's own service check the grant, and stores the long-lived token
only as AES-256-GCM ciphertext. Disconnecting deletes the stored token first, then
asks the provider to revoke the grant.

Every statement names its provider, so one connection never starts, exports, deletes
or purges another provider's rows. Only ``reseal_tokens`` deliberately covers them all,
because they share the encryption keys (0115). A provider supplies a ``ProviderSpec`` and a
``ConnectionService`` subclass.
"""

import base64
import hashlib
import re
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Generic, Protocol, TypeVar
from urllib.parse import urlencode
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.browser_sessions import credential_digest
from flowpilot_api.token_crypto import Sealed, TokenKeys, TokenUnreadable, token_aad
from flowpilot_api.work_service import Principal

PENDING_SECONDS = 600
EXPORT_LIMIT = 1000
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_USER = "SELECT id FROM users WHERE issuer=:issuer AND subject=:subject"


class ProviderDisabled(Exception):
    pass


class AccountNotRegistered(Exception):
    """The account has no FlowPilot profile yet, so it cannot own a connection."""


class InvalidConnectTransaction(Exception):
    """Unknown, expired, reused, or another session's pending connection."""


class ConnectionStorageUnavailable(Exception):
    pass


class StaleDisclosure(Exception):
    pass


class AlreadyConnected(Exception):
    """This provider's active connection must be ended before connecting again."""


class GrantRefused(Exception):
    """The provider answered, but the grant cannot be used. ``reason`` is a fixed label."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ProviderUnavailable(Exception):
    pass


class NotConnected(Exception):
    pass


class ConnectionExpired(Exception):
    pass


class ImportTooSoon(Exception):
    pass


class ConnectionChanged(Exception):
    """The connection was removed or replaced while the provider was being read."""


@dataclass(frozen=True)
class ProviderSpec:
    """Everything fixed about one provider. ``name`` is its database value and path."""

    name: str
    label: str  # The connected service, as people know it.
    company: str  # Who asks for consent and revokes it.
    scope: str  # The exact scope text stored with the connection.
    authorize_url: str
    authorize_params: tuple[tuple[str, str], ...]
    issuer: str | None  # The only ``iss`` a callback may carry; None allows none.
    scope_needed: str  # Shown when the person did not grant exactly this scope.
    # Shown next to Connect; a start must name the version the person saw.
    disclosure_version: int
    disclosure: str
    pkce: bool = True  # Whether the provider is sent the PKCE challenge.
    replaceable: bool = True  # Whether connecting again may replace an active connection.

    @property
    def path(self) -> str:
        return "/api/v2/connections/" + self.name

    @property
    def cookie(self) -> str:
        return "flowpilot_" + self.name


@dataclass(frozen=True)
class ProviderSettings:
    enabled: bool
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    keys: TokenKeys | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Account:
    """Which account was connected: an address, a display name, or both."""

    email: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class Granted:
    token: str = field(repr=False)
    account: Account


@dataclass(frozen=True)
class PendingConnection:
    authorization_url: str = field(repr=False)
    verifier: str = field(repr=False)


@dataclass(frozen=True)
class Claim:
    """One import's hold on a connection, as it was when the person clicked."""

    id: UUID
    user_id: UUID
    version: int
    account: Account
    sealed: Sealed


class ProviderClient(Protocol):
    def revoke(self, token: str) -> bool: ...


C = TypeVar("C", bound=ProviderClient)


def _digest(value: str) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise InvalidConnectTransaction
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(bytes.fromhex(_digest(verifier))).decode().rstrip("=")


class ConnectionService(ABC, Generic[C]):
    spec: ClassVar[ProviderSpec]

    def __init__(
        self,
        engine: Engine,
        settings: ProviderSettings,
        *,
        origin: str | None,
        client: C | None = None,
    ):
        self.engine = engine
        self.settings = settings
        self.redirect = ""
        self.client: C | None = None
        if not settings.enabled:
            return
        if origin is None:
            raise ValueError(f"{self.spec.label} connections require FLOWPILOT_BROWSER_ORIGIN")
        self.redirect = origin + self.spec.path + "/callback"
        self.client = client or self._http_client(settings)

    @abstractmethod
    def _http_client(self, settings: ProviderSettings) -> C:
        """The real client. Tests pass a fake to the constructor instead."""

    @abstractmethod
    def _grant(self, client: C, code: str, verifier: str) -> Granted:
        """Exchange a code and check everything about the grant before it is stored.

        Raises ``GrantRefused`` or ``ProviderUnavailable``.
        """

    def _authorize_extra(self) -> dict[str, str]:
        """Consent-page parameters that depend on the settings."""
        return {}

    def _forget(self, c: Connection, user_id: UUID) -> None:  # noqa: B027
        """Delete what was imported, when the access ends. Google's imports are kept."""

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def require(self) -> tuple[TokenKeys, C]:
        if not self.settings.enabled or self.settings.keys is None or self.client is None:
            raise ProviderDisabled
        return self.settings.keys, self.client

    def _user_id(self, connection: Connection, principal: Principal, *, lock=False) -> UUID:
        query = _USER + (" FOR NO KEY UPDATE" if lock else "")
        user_id = connection.execute(
            text(query), {"issuer": principal.issuer, "subject": principal.subject}
        ).scalar_one_or_none()
        if user_id is None:
            raise AccountNotRegistered
        return user_id

    def status(self, principal: Principal) -> dict[str, Any]:
        self.require()
        try:
            with self.engine.connect() as c:
                row = (
                    c.execute(
                        text("""SELECT p.account_email, p.account_name, p.status,
                            p.connected_at, p.last_import_at
                        FROM provider_connections p JOIN users u ON u.id=p.user_id
                        WHERE u.issuer=:issuer AND u.subject=:subject
                        AND p.provider=:provider"""),
                        {
                            "issuer": principal.issuer,
                            "subject": principal.subject,
                            "provider": self.spec.name,
                        },
                    )
                    .mappings()
                    .first()
                )
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        result: dict[str, Any] = {
            "available": True,
            "disclosure_version": self.spec.disclosure_version,
            "disclosure": self.spec.disclosure,
            "connected": row is not None,
        }
        if row is not None:
            result |= dict(row)
        return result

    def start(
        self, principal: Principal, session_credential: str, disclosure_version: int
    ) -> PendingConnection:
        self.require()
        if disclosure_version != self.spec.disclosure_version:
            raise StaleDisclosure
        session = credential_digest(session_credential)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                if (
                    not self.spec.replaceable
                    and c.execute(
                        text("""SELECT 1 FROM provider_connections
                        WHERE user_id=:user AND provider=:provider AND status='active'"""),
                        {"user": user_id, "provider": self.spec.name},
                    ).first()
                ):
                    raise AlreadyConnected  # Before the person is asked for consent.
                # Only the newest pending connection of an account and provider can finish.
                c.execute(
                    text("""UPDATE gmail_connect_transactions SET consumed_at=clock_timestamp()
                    WHERE user_id=:user AND provider=:provider AND consumed_at IS NULL"""),
                    {"user": user_id, "provider": self.spec.name},
                )
                c.execute(
                    text("""INSERT INTO gmail_connect_transactions
                    (id, user_id, provider, state_hash, verifier_hash, session_digest,
                     redirect_uri, client_id)
                    VALUES (:id, :user, :provider, :state, :verifier, :session, :redirect,
                            :client)"""),
                    {
                        "id": uuid4(),
                        "user": user_id,
                        "provider": self.spec.name,
                        "state": _digest(state),
                        "verifier": _digest(verifier),
                        "session": session,
                        "redirect": self.redirect,
                        "client": self.settings.client_id,
                    },
                )
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        query = {
            "client_id": self.settings.client_id,
            "redirect_uri": self.redirect,
            **dict(self.spec.authorize_params),
            **self._authorize_extra(),
            "state": state,
        }
        if self.spec.pkce:
            query |= {"code_challenge": challenge(verifier), "code_challenge_method": "S256"}
        return PendingConnection(self.spec.authorize_url + "?" + urlencode(query), verifier)

    def consume(
        self, principal: Principal, session_credential: str, state: str, verifier: str
    ) -> None:
        """Claim the pending connection once, for this account and browser session only."""
        self.require()
        params: dict[str, object] = {
            "provider": self.spec.name,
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
                    AND provider=:provider AND session_digest=:session
                    AND redirect_uri=:redirect AND client_id=:client AND consumed_at IS NULL
                    AND expires_at > clock_timestamp() RETURNING id"""),
                    params,
                ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        if claimed is None:
            raise InvalidConnectTransaction

    def finish(self, principal: Principal, code: str, verifier: str) -> Account:
        """Exchange a claimed code and store the sealed token. Returns the account."""
        keys, client = self.require()
        granted = self._grant(client, code, verifier)
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                existing = c.execute(
                    text("""SELECT id, status FROM provider_connections
                    WHERE user_id=:user AND provider=:provider FOR UPDATE"""),
                    {"user": user_id, "provider": self.spec.name},
                ).first()
                if existing and existing.status == "active" and not self.spec.replaceable:
                    raise GrantRefused("connected")
                connection_id = existing.id if existing else uuid4()
                sealed = keys.seal(granted.token, token_aad(connection_id, user_id, self.spec.name))
                values = {
                    "id": connection_id,
                    "user": user_id,
                    "provider": self.spec.name,
                    "email": granted.account.email,
                    "name": granted.account.name,
                    "scopes": self.spec.scope,
                    "key": sealed.key_id,
                    "nonce": sealed.nonce,
                    "token": sealed.ciphertext,
                }
                if existing is None:
                    c.execute(
                        text("""INSERT INTO provider_connections
                        (id, user_id, provider, account_email, account_name, scopes, status,
                         key_id, token_nonce, token_ciphertext)
                        VALUES (:id, :user, :provider, :email, :name, :scopes, 'active', :key,
                                :nonce, :token)"""),
                        values,
                    )
                else:
                    # The older token is replaced here, never revoked: Google keeps one
                    # grant per account and project, so revoking the older token would
                    # also revoke the grant just made.
                    c.execute(
                        text("""UPDATE provider_connections SET account_email=:email,
                        account_name=:name, status='active', key_id=:key, token_nonce=:nonce,
                        token_ciphertext=:token, connected_at=clock_timestamp(),
                        version=version+1 WHERE id=:id"""),
                        values,
                    )
                self._event(
                    c, user_id, connection_id, "connected" if existing is None else "reconnected"
                )
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        return granted.account

    def _event(self, c: Connection, user_id: UUID, connection_id: UUID, operation: str) -> None:
        c.execute(
            text("""INSERT INTO provider_connection_events
            (id, user_id, connection_id, provider, operation)
            VALUES (:id, :user, :connection, :provider, :operation)"""),
            {
                "id": uuid4(),
                "user": user_id,
                "connection": connection_id,
                "provider": self.spec.name,
                "operation": operation,
            },
        )

    def claim_import(self, c: Connection, user_id: UUID) -> Claim:
        """Take the one import a minute this account may start with this provider.

        The conditional update is both the cooldown and the guard against two clicks
        running together. ``last_import_at`` is therefore the last attempt.
        """
        key = {"user": user_id, "provider": self.spec.name}
        row = (
            c.execute(
                text("""UPDATE provider_connections SET last_import_at=clock_timestamp()
                WHERE user_id=:user AND provider=:provider AND status='active'
                AND (last_import_at IS NULL
                     OR last_import_at < clock_timestamp() - interval '60 seconds')
                RETURNING id, version, account_email, account_name, key_id, token_nonce,
                    token_ciphertext"""),
                key,
            )
            .mappings()
            .first()
        )
        if row is None:
            status = c.execute(
                text("""SELECT status FROM provider_connections
                WHERE user_id=:user AND provider=:provider"""),
                key,
            ).scalar_one_or_none()
            if status is None:
                raise NotConnected
            raise ConnectionExpired if status == "expired" else ImportTooSoon
        return Claim(
            row["id"],
            user_id,
            row["version"],
            Account(row["account_email"], row["account_name"]),
            Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
        )

    def current(self, c: Connection, user_id: UUID) -> Claim:
        """The active connection, without the import cooldown (0121a).

        Raises ``NotConnected`` or ``ConnectionExpired``.
        """
        row = (
            c.execute(
                text("""SELECT id, version, status, account_email, account_name, key_id,
                    token_nonce, token_ciphertext
                FROM provider_connections WHERE user_id=:user AND provider=:provider"""),
                {"user": user_id, "provider": self.spec.name},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise NotConnected
        if row["status"] != "active":
            raise ConnectionExpired
        return Claim(
            row["id"],
            user_id,
            row["version"],
            Account(row["account_email"], row["account_name"]),
            Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
        )

    def unseal(self, claim: Claim) -> str:
        return self.unseal_stored(claim.id, claim.user_id, claim.sealed)

    def unseal_stored(self, connection_id: UUID, user_id: UUID, sealed: Sealed) -> str:
        keys, _ = self.require()
        try:
            return keys.unseal(sealed, token_aad(connection_id, user_id, self.spec.name))
        except TokenUnreadable as exc:
            raise ProviderUnavailable from exc

    def require_unchanged(self, c: Connection, claim: Claim) -> None:
        """Hold the connection until the caller has stored its import.

        A disconnect or an expiry then waits, and deletes what was just stored if it must.
        Re-sealing the token does not have to wait.

        Reconnecting the same address meanwhile is harmless. Without an address to
        compare, any reconnect counts as a change.
        """
        current = c.execute(
            text("""SELECT 1 FROM provider_connections WHERE id=:id AND status='active'
            AND (account_email=:email OR (account_email IS NULL AND version=:version))
            FOR KEY SHARE"""),
            {"id": claim.id, "email": claim.account.email, "version": claim.version},
        ).first()
        if current is None:
            raise ConnectionChanged

    def mark_expired(self, connection_id: UUID, user_id: UUID, version: int) -> bool:
        """Drop a token the provider no longer accepts, unless the person reconnected since."""
        with self.engine.begin() as c:
            # FOR UPDATE waits for an import that is storing (see require_unchanged); the
            # update alone would not, and would miss what that import adds.
            c.execute(
                text("SELECT 1 FROM provider_connections WHERE id=:id FOR UPDATE"),
                {"id": connection_id},
            )
            changed = c.execute(
                text("""UPDATE provider_connections SET status='expired', key_id=NULL,
                token_nonce=NULL, token_ciphertext=NULL, version=version+1
                WHERE id=:id AND version=:version AND status='active'"""),
                {"id": connection_id, "version": version},
            ).rowcount
            if changed:
                self._event(c, user_id, connection_id, "expired")
                self._forget(c, user_id)
        return bool(changed)

    def disconnect(self, principal: Principal) -> dict[str, bool]:
        """Delete the stored token, then ask the provider to revoke it (best effort)."""
        keys, client = self.require()
        try:
            with self.engine.begin() as c:
                user_id = self._user_id(c, principal, lock=True)
                row = (
                    c.execute(
                        text("""DELETE FROM provider_connections
                        WHERE user_id=:user AND provider=:provider
                        RETURNING id, user_id, key_id, token_nonce, token_ciphertext"""),
                        {"user": user_id, "provider": self.spec.name},
                    )
                    .mappings()
                    .first()
                )
                if row is None:
                    return {"disconnected": False, "revoked": False}
                self._event(c, user_id, row["id"], "disconnected")
                self._forget(c, user_id)
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc
        revoked = _revoke(row, self.spec.name, keys, client)
        try:
            with self.engine.begin() as c:
                self._event(c, user_id, row["id"], "revoked" if revoked else "revoke_failed")
        except SQLAlchemyError:
            pass  # The connection is already gone; only the outcome record is missing.
        return {"disconnected": True, "revoked": revoked}


def _revoke(row: Any, provider: str, keys: TokenKeys, client: ProviderClient) -> bool:
    if row["token_ciphertext"] is None:
        return False
    try:
        token = keys.unseal(
            Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]),
            token_aad(row["id"], row["user_id"], provider),
        )
    except TokenUnreadable:
        return False
    return client.revoke(token)


def export_rows(
    connection: Connection, user_id: UUID, provider: str, limit: int = EXPORT_LIMIT
) -> dict[str, Any]:
    """One provider's connection metadata and newest events; never a token."""
    key = {"user": user_id, "provider": provider}
    current = (
        connection.execute(
            text("""SELECT provider, account_email, account_name, scopes, status, connected_at,
                last_import_at
            FROM provider_connections WHERE user_id=:user AND provider=:provider"""),
            key,
        )
        .mappings()
        .all()
    )
    events = (
        connection.execute(
            text("""SELECT provider, operation, occurred_at FROM provider_connection_events
            WHERE user_id=:user AND provider=:provider
            ORDER BY occurred_at DESC, id DESC LIMIT :limit"""),
            {**key, "limit": limit},
        )
        .mappings()
        .all()
    )
    return {"connections": [dict(r) for r in current], "events": [dict(r) for r in events]}


@dataclass(frozen=True)
class DeletedConnections:
    """What one operator deletion removed. The tokens in ``rows`` are not revoked yet."""

    pending: int
    events: int
    rows: tuple[Any, ...] = field(repr=False)


def delete_connections(
    c: Connection, issuer: str, subject: str, provider: str
) -> DeletedConnections:
    """Delete one identity's records for one provider, in the caller's transaction."""
    params = {"issuer": issuer, "subject": subject, "provider": provider}
    rows = (
        c.execute(
            text("""DELETE FROM provider_connections p USING users u
            WHERE p.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject
            AND p.provider=:provider
            RETURNING p.id, p.user_id, p.key_id, p.token_nonce, p.token_ciphertext"""),
            params,
        )
        .mappings()
        .all()
    )
    pending, events = (
        c.execute(
            text(f"""DELETE FROM {table} t USING users u
            WHERE t.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject
            AND t.provider=:provider"""),  # noqa: S608
            params,
        ).rowcount
        for table in ("gmail_connect_transactions", "provider_connection_events")
    )
    return DeletedConnections(pending, events, tuple(rows))


def revoke_deleted(
    deleted: DeletedConnections,
    provider: str,
    keys: TokenKeys | None,
    client: ProviderClient | None,
) -> bool:
    """Best effort, after the deletion committed: True when the provider confirmed one."""
    if keys is None or client is None:
        return False
    return any([_revoke(row, provider, keys, client) for row in deleted.rows])


_OLD_CONNECT = """DELETE FROM gmail_connect_transactions WHERE id IN (
    SELECT id FROM gmail_connect_transactions WHERE provider=:provider
    AND created_at < statement_timestamp() - interval '1 day'
    ORDER BY created_at LIMIT :batch)"""
_OLD_EVENTS = """DELETE FROM provider_connection_events WHERE id IN (
    SELECT id FROM provider_connection_events WHERE provider=:provider
    AND occurred_at < statement_timestamp() - interval '365 days'
    ORDER BY occurred_at LIMIT :batch)"""


def purge_connection_records(
    engine: Engine, provider: str, *, batch: int = 1000
) -> tuple[int, int]:
    """Delete pending connections over a day old and events over 365 days old, in batches."""
    if not 1 <= batch <= 10_000:
        raise ValueError("Batch must be between 1 and 10000")
    totals = []
    for statement in (_OLD_CONNECT, _OLD_EVENTS):
        total, deleted = 0, batch
        while deleted == batch:
            with engine.begin() as c:
                deleted = c.execute(
                    text(statement), {"provider": provider, "batch": batch}
                ).rowcount
            total += deleted
        totals.append(total)
    return totals[0], totals[1]


@dataclass(frozen=True)
class ResealReport:
    resealed: int
    current: int  # Already sealed with the first key, and it opens them.
    unreadable: int
    in_use: frozenset[str]  # Key IDs of every token stored at the end.

    def removable(self, keys: TokenKeys) -> tuple[str, ...] | None:
        """Key IDs no stored token needs, or None while that isn't certain."""
        if self.unreadable or not self.in_use <= {keys.active_id}:
            return None
        return tuple(key_id for key_id, _ in keys.keys if key_id != keys.active_id)


def _reseal(engine: Engine, connection_id: UUID, keys: TokenKeys) -> str:
    with engine.begin() as c:
        c.execute(text("SET LOCAL lock_timeout = '5s'"))
        # Only this row is locked, never its user, so no lock cycle is possible.
        row = (
            c.execute(
                text("""SELECT id, user_id, provider, key_id, token_nonce, token_ciphertext
                FROM provider_connections WHERE id=:id AND token_ciphertext IS NOT NULL
                FOR NO KEY UPDATE"""),
                {"id": connection_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            return "gone"
        aad = token_aad(row["id"], row["user_id"], row["provider"])
        try:
            token = keys.unseal(
                Sealed(row["key_id"], row["token_nonce"], row["token_ciphertext"]), aad
            )
        except TokenUnreadable:
            return "unreadable"
        if row["key_id"] == keys.active_id:
            return "current"
        sealed = keys.seal(token, aad)
        # The version stays: a running import would take a new one for another account.
        c.execute(
            text("""UPDATE provider_connections SET key_id=:key, token_nonce=:nonce,
            token_ciphertext=:ciphertext WHERE id=:id"""),
            {
                "key": sealed.key_id,
                "nonce": sealed.nonce,
                "ciphertext": sealed.ciphertext,
                "id": connection_id,
            },
        )
        return "resealed"


def reseal_tokens(engine: Engine, keys: TokenKeys) -> ResealReport:
    """Operator helper: seal every provider's stored token with the first key.

    Each token has its own transaction, so stopping partway leaves every token readable
    with the configured keys and running it again finishes the rest.
    """
    stored = "FROM provider_connections WHERE token_ciphertext IS NOT NULL"
    with engine.connect() as c:
        ids = c.execute(text(f"SELECT id {stored} ORDER BY id")).scalars().all()  # noqa: S608
    results = [_reseal(engine, connection_id, keys) for connection_id in ids]
    with engine.connect() as c:
        in_use = c.execute(text(f"SELECT DISTINCT key_id {stored}")).scalars().all()  # noqa: S608
    return ResealReport(
        results.count("resealed"),
        results.count("current"),
        results.count("unreadable"),
        frozenset(in_use),
    )

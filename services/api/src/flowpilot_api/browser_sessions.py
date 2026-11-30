"""Opaque, absolute-expiry sessions; no provider tokens or membership snapshots."""

import hashlib
import hmac
import os
import re
import secrets
import time
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.identity import AccessIdentity, IdentityConfig
from flowpilot_api.work_service import Principal

COOKIE_NAME = "flowpilot_session"
COOKIE_PATH = "/api/v2"
MIN_SESSION_SECONDS = 3600
MAX_SESSION_SECONDS = 12 * 3600


def session_seconds_from_environment() -> int | None:
    value = os.environ.get("FLOWPILOT_SESSION_HOURS")
    if value is None:
        return None
    # ASCII digits only: str.isdigit and \d would accept other numeral systems.
    if not re.fullmatch(r"[1-9]|1[0-2]", value):
        raise ValueError("FLOWPILOT_SESSION_HOURS must be a whole number from 1 to 12")
    return int(value) * 3600


class InvalidSession(Exception):
    pass


class SessionUnavailable(Exception):
    pass


@dataclass(frozen=True)
class BrowserConfig:
    origin: str
    hosted: bool = False

    def __post_init__(self):
        if self.hosted:
            label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
            suffix = r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?"
            host = self.origin.removeprefix("https://")
            if (
                host == self.origin
                or len(host) > 253
                or not re.fullmatch(rf"(?:{label}\.)+{suffix}", host)
                or host.endswith(".localhost")
            ):
                raise ValueError("Hosted browser origin must be a canonical HTTPS DNS origin")
            return
        match = re.fullmatch(
            r"(https?)://(localhost|127\.0\.0\.1)(?::([1-9][0-9]{0,4}))?", self.origin
        )
        if not match:
            raise ValueError("Browser origin must be an exact canonical loopback HTTP(S) origin")
        scheme, _, port = match.groups()
        if port and (int(port) > 65535 or int(port) == (443 if scheme == "https" else 80)):
            raise ValueError("Browser origin requires a valid port; omit the scheme's default port")

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https:")

    @property
    def authority(self) -> str:
        return self.origin.split("://", 1)[1]


def credential_digest(credential: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", credential):
        raise InvalidSession
    return hashlib.sha256(credential.encode("ascii")).hexdigest()


def csrf_token(credential: str) -> str:
    credential_digest(credential)
    return hmac.new(credential.encode("ascii"), b"flowpilot session csrf v1", "sha256").hexdigest()


@dataclass(frozen=True)
class IssuedSession:
    credential: str
    expires_at: int


class BrowserSessions:
    def __init__(
        self,
        engine: Engine,
        identity: IdentityConfig,
        browser: BrowserConfig,
        lifetime_seconds: int | None = None,
    ):
        if lifetime_seconds is not None and not (
            MIN_SESSION_SECONDS <= lifetime_seconds <= MAX_SESSION_SECONDS
        ):
            raise ValueError("Session lifetime must be between 1 and 12 hours")
        self.engine = engine
        self.identity = identity
        self.browser = browser
        self.lifetime_seconds = lifetime_seconds

    def _binding(self, credential: str) -> dict:
        return {
            "digest": credential_digest(credential),
            "issuer": self.identity.issuer,
            "audience": self.identity.audience,
            "origin": self.browser.origin,
        }

    def issue(self, identity: AccessIdentity) -> str:
        return self.start(identity).credential

    def start(self, identity: AccessIdentity) -> IssuedSession:
        # Issuance needs a currently valid token. Without a configured lifetime the
        # session ends with the token; with one it lasts a fixed time from issuance.
        # Expiry is absolute either way: sessions are never renewed.
        if identity.expires_at <= time.time() or identity.principal.issuer != self.identity.issuer:
            raise InvalidSession
        expires_at = (
            identity.expires_at
            if self.lifetime_seconds is None
            else int(time.time()) + self.lifetime_seconds
        )
        credential = secrets.token_urlsafe(32)
        params = self._binding(credential) | {
            "id": uuid4(),
            "subject": identity.principal.subject,
            "scopes": sorted(identity.scopes),
            "expiry": expires_at,
            "audit": uuid4(),
        }
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    text("""
                    INSERT INTO browser_sessions
                    (id, credential_hash, issuer, subject, audience, origin, scopes, expires_at)
                    VALUES (:id, :digest, :issuer, :subject, :audience, :origin, :scopes, :expiry)
                """),
                    params,
                )
                connection.execute(
                    text("""
                    INSERT INTO browser_session_audit (id, session_id, operation)
                    VALUES (:audit, :id, 'created')
                """),
                    params,
                )
        except SQLAlchemyError as exc:
            raise SessionUnavailable from exc
        return IssuedSession(credential, expires_at)

    def resolve(self, credential: str) -> AccessIdentity:
        params = self._binding(credential)
        try:
            with self.engine.connect() as connection:
                row = (
                    connection.execute(
                        text("""
                    SELECT issuer, subject, scopes, expires_at FROM browser_sessions
                    WHERE credential_hash=:digest AND issuer=:issuer AND audience=:audience
                    AND origin=:origin AND revoked_at IS NULL
                """),
                        params,
                    )
                    .mappings()
                    .one_or_none()
                )
        except SQLAlchemyError as exc:
            raise SessionUnavailable from exc
        if row is None or row["expires_at"] <= time.time():
            raise InvalidSession
        return AccessIdentity(
            Principal(row["issuer"], row["subject"]), frozenset(row["scopes"]), row["expires_at"]
        )

    def revoke(self, credential: str) -> None:
        # Idempotent, including expired sessions. Concurrent revokes emit one event.
        params = self._binding(credential) | {"audit": uuid4()}
        try:
            with self.engine.begin() as connection:
                session_id = connection.execute(
                    text("""
                    UPDATE browser_sessions SET revoked_at=clock_timestamp()
                    WHERE credential_hash=:digest AND issuer=:issuer AND audience=:audience
                    AND origin=:origin AND revoked_at IS NULL RETURNING id
                """),
                    params,
                ).scalar_one_or_none()
                if session_id is not None:
                    connection.execute(
                        text("""
                        INSERT INTO browser_session_audit (id, session_id, operation)
                        VALUES (:audit, :id, 'revoked')
                    """),
                        {"audit": params["audit"], "id": session_id},
                    )
        except SQLAlchemyError as exc:
            raise SessionUnavailable from exc


def revoke_subject_sessions(engine: Engine, issuer: str, subject: str) -> int:
    """Revoke every active session for one identity, with one audit row each."""
    try:
        with engine.begin() as connection:
            ids = (
                connection.execute(
                    text("""
                UPDATE browser_sessions SET revoked_at=clock_timestamp()
                WHERE issuer=:issuer AND subject=:subject AND revoked_at IS NULL
                AND expires_at > extract(epoch FROM clock_timestamp())
                RETURNING id
            """),
                    {"issuer": issuer, "subject": subject},
                )
                .scalars()
                .all()
            )
            for session_id in ids:
                connection.execute(
                    text("""
                    INSERT INTO browser_session_audit (id, session_id, operation)
                    VALUES (:audit, :id, 'revoked')
                """),
                    {"audit": uuid4(), "id": session_id},
                )
    except SQLAlchemyError as exc:
        raise SessionUnavailable from exc
    return len(ids)

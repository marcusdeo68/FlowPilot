"""What every Google connection checks: settings, the grant, and access tokens (0116).

Gmail, Google Calendar and Gmail drafts use separate Google Cloud projects, because
revoking one Google grant removes every scope the same project was given.
"""

import re
from abc import abstractmethod
from collections.abc import Mapping
from typing import Protocol, TypeVar

from flowpilot_api.google_client import (
    GoogleGrantExpired,
    GoogleRejected,
    GoogleUnavailable,
    TokenGrant,
)
from flowpilot_api.provider_connections import (
    Account,
    Claim,
    ConnectionChanged,
    ConnectionExpired,
    ConnectionService,
    Granted,
    GrantRefused,
    ProviderUnavailable,
)
from flowpilot_api.token_crypto import TokenKeys

_CLIENT_ID = re.compile(r"[0-9A-Za-z._-]{1,250}\.apps\.googleusercontent\.com")
_SECRET = re.compile(r"[\x21-\x7e]{8,200}")


def google_settings(
    env: Mapping[str, str], *, label: str, flag: str, client_id: str, client_secret: str
) -> tuple[str, str, TokenKeys] | None:
    """The client and token keys named by these variables, or None while the flag is 0."""
    value = env.get(flag, "0")
    if value not in ("0", "1"):
        raise ValueError(f"Set {flag} to 0 or 1")
    if value == "0":
        return None
    identifier, secret = env.get(client_id, ""), env.get(client_secret, "")
    if not _CLIENT_ID.fullmatch(identifier):
        raise ValueError(f"{label} connections require a Google {client_id}")
    if not _SECRET.fullmatch(secret):
        raise ValueError(f"{label} connections require {client_secret}")
    return identifier, secret, TokenKeys.from_environment(env)


def require_own_project(env: Mapping[str, str], label: str, client_id: str, other: str) -> None:
    """Refuse two client IDs, named by these variables, from one Google Cloud project.

    A client ID starts with its project's number, then "-" or, in old ones, ".". One
    project for both would make disconnecting either remove the other.
    """
    mine, theirs = (re.split("[-.]", env.get(name, ""))[0] for name in (client_id, other))
    if mine == theirs:
        raise ValueError(
            f"{label} needs its own Google Cloud project and client:"
            f" {client_id} and {other} are from the same project"
        )


class GoogleOAuth(Protocol):
    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant: ...

    def refresh(self, refresh_token: str) -> TokenGrant: ...

    def revoke(self, token: str) -> bool: ...


G = TypeVar("G", bound=GoogleOAuth)


class GoogleConnectionService(ConnectionService[G]):
    @abstractmethod
    def _account(self, client: G, access_token: str) -> Account:
        """Ask Google which account this is. May raise the Google client's errors."""

    def _grant(self, client: G, code: str, verifier: str) -> Granted:
        try:
            grant = client.exchange_code(code, verifier, self.redirect)
            if grant.token_type.lower() != "bearer":
                raise GrantRefused("token_type")
            # Only the read scope: anything missing or extra is refused, nothing stored.
            if grant.scopes != frozenset({self.spec.scope}):
                raise GrantRefused("scope")
            if grant.refresh_token is None:
                raise GrantRefused("no_refresh_token")
            return Granted(grant.refresh_token, self._account(client, grant.access_token))
        except GoogleUnavailable as exc:
            raise ProviderUnavailable from exc
        except GoogleRejected as exc:
            raise GrantRefused("rejected") from exc

    def access_token(self, claim: Claim) -> tuple[G, str]:
        """A short-lived token for this import; it is never stored.

        Raises ``ConnectionExpired``, ``ConnectionChanged``, ``ProviderUnavailable`` or the client's errors.
        """
        _, client = self.require()
        try:
            grant = client.refresh(self.unseal(claim))
        except GoogleGrantExpired as exc:
            # Only this answer proves the grant is gone; an outage never expires it.
            if self.mark_expired(claim.id, claim.user_id, claim.version):
                raise ConnectionExpired from exc
            raise ConnectionChanged from exc  # Reconnected or removed meanwhile.
        # A refresh may leave the scope out when it is unchanged (RFC 6749, 5.1).
        if grant.token_type.lower() != "bearer" or grant.scopes not in (
            frozenset(),
            frozenset({self.spec.scope}),
        ):
            raise ProviderUnavailable
        return client, grant.access_token

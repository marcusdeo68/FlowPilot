"""Slack OAuth and the one read of the Slack import (0118).

Fixed Slack endpoints only, with the same limits as ``google_client.py``. Slack reports
most failures with HTTP 200 and ``"ok": false``, so every answer is checked for both.
Slack's error text is compared with known codes and never copied into an exception.
``FakeSlackClient`` stands in for it in tests; configuration can never choose it.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from flowpilot_api.google_client import (
    INVALID_JSON,
    TIMEOUT_SECONDS,
    TOTAL_SECONDS,
    bounded_text,
    items,
    json_object,
)

SLACK_API = "https://slack.com/api/"
AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
SLACK_SCOPE = "reactions:read"
# Slack adds ``identify`` by itself to every user token.
ALLOWED_SCOPES = (frozenset({SLACK_SCOPE}), frozenset({SLACK_SCOPE, "identify"}))
MAX_SMALL_RESPONSE = 64 * 1024
MAX_LIST_RESPONSE = 4 * 1024 * 1024
TEAM_ID = re.compile(r"T[A-Z0-9]{2,30}")
USER_ID = re.compile(r"[UW][A-Z0-9]{2,30}")
# The codes Slack documents for a removed app, or a deleted account or workspace. They
# delete what was imported, so a code with any other cause must not be here: for example,
# ``invalid_auth`` is also the answer to a request from a disallowed IP address.
_DEAD = frozenset(["token_revoked", "account_inactive"])


class SlackUnavailable(Exception):
    """Slack could not be reached, timed out, or answered with a server error."""


class SlackRateLimited(SlackUnavailable):
    pass


class SlackTooLarge(SlackUnavailable):
    """The response is over its size cap."""


class SlackRejected(Exception):
    """Slack refused the request, or its answer could not be used."""


class SlackTokenDead(SlackRejected):
    """The token no longer works: revoked, expired, or its account is gone."""


@dataclass(frozen=True)
class SlackGrant:
    token: str = field(repr=False)
    scopes: frozenset[str]
    user_id: str
    team_id: str
    team_name: str


@dataclass(frozen=True)
class SlackIdentity:
    user_id: str
    team_id: str


@dataclass(frozen=True)
class ReactionPage:
    items: tuple[dict[str, Any], ...]
    next_cursor: str | None


class SlackClient(Protocol):
    def exchange_code(self, code: str, redirect_uri: str) -> SlackGrant: ...

    def identity(self, token: str) -> SlackIdentity: ...

    def reactions(self, token: str, cursor: str | None, limit: int) -> ReactionPage: ...

    def revoke(self, token: str) -> bool: ...


def _match(value: Any, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("Invalid identifier")
    return value


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


def parse_grant(payload: dict[str, Any]) -> SlackGrant:
    """A user token for one workspace. A bot token or an organization install is refused."""
    if payload.get("access_token") is not None or payload.get("is_enterprise_install"):
        raise ValueError("Unexpected grant")
    user, team = _object(payload.get("authed_user")), _object(payload.get("team"))
    if user.get("token_type") != "user" or user.get("refresh_token") is not None:
        raise ValueError("Unexpected token type")
    name = team.get("name")
    if not isinstance(name, str):
        raise ValueError("Invalid workspace name")
    return SlackGrant(
        token=bounded_text(user.get("access_token"), 2048),
        scopes=frozenset(bounded_text(user.get("scope"), 4096).split(",")),
        user_id=_match(user.get("id"), USER_ID),
        team_id=_match(team.get("id"), TEAM_ID),
        team_name=name,
    )


class HttpSlackClient:
    def __init__(self, client_id: str, client_secret: str, *, transport: Any = None):
        import httpx2

        self._httpx = httpx2
        self._client = (client_id, client_secret)
        options: dict[str, Any] = {
            "trust_env": False,  # No proxy, netrc or certificate overrides from the environment.
            "follow_redirects": False,
            "timeout": TIMEOUT_SECONDS,
        }
        if transport is not None:  # Tests pass httpx2.MockTransport; nothing else does.
            options["transport"] = transport
        self._http = httpx2.Client(**options)

    def __repr__(self) -> str:
        return "HttpSlackClient()"

    def _call(self, method: str, name: str, limit: int, **kwargs: Any) -> dict[str, Any]:
        """One Slack method. Returns only an answer that says ``"ok": true``."""
        deadline = time.monotonic() + TOTAL_SECONDS
        try:
            with self._http.stream(method, SLACK_API + name, **kwargs) as response:
                status, body = response.status_code, bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise SlackTooLarge("response_too_large")
                    if time.monotonic() > deadline:
                        raise SlackUnavailable("timeout")
        except self._httpx.TimeoutException:
            raise SlackUnavailable("timeout") from None
        except self._httpx.HTTPError:
            raise SlackUnavailable("connection") from None
        if status == 429:
            raise SlackRateLimited("status_429")
        if status >= 500:
            raise SlackUnavailable(f"status_{status}")
        if status != 200:
            raise SlackRejected(f"status_{status}")
        try:
            payload = json_object(bytes(body), limit)
        except INVALID_JSON:
            raise SlackRejected("invalid_response") from None
        if payload.get("ok") is True:
            return payload
        error = payload.get("error")
        if isinstance(error, str) and error in _DEAD:
            raise SlackTokenDead("token")
        if error == "ratelimited":
            raise SlackRateLimited("ratelimited")
        if error in ("internal_error", "fatal_error", "service_unavailable", "request_timeout"):
            raise SlackUnavailable("slack_error")
        raise SlackRejected("refused")

    @staticmethod
    def _bearer(token: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + token, "Accept": "application/json"}

    def exchange_code(self, code: str, redirect_uri: str) -> SlackGrant:
        payload = self._call(
            "POST",
            "oauth.v2.access",
            MAX_SMALL_RESPONSE,
            data={"code": code, "redirect_uri": redirect_uri},
            auth=self._client,
            headers={"Accept": "application/json"},
        )
        try:
            return parse_grant(payload)
        except ValueError:
            raise SlackRejected("invalid_response") from None

    def identity(self, token: str) -> SlackIdentity:
        payload = self._call("POST", "auth.test", MAX_SMALL_RESPONSE, headers=self._bearer(token))
        try:
            return SlackIdentity(
                _match(payload.get("user_id"), USER_ID), _match(payload.get("team_id"), TEAM_ID)
            )
        except ValueError:
            raise SlackRejected("invalid_response") from None

    def reactions(self, token: str, cursor: str | None, limit: int) -> ReactionPage:
        """What this person reacted to, newest reaction first, with any emoji."""
        params = {"limit": str(limit)}
        if cursor is not None:
            params["cursor"] = cursor
        payload = self._call(
            "GET", "reactions.list", MAX_LIST_RESPONSE, params=params, headers=self._bearer(token)
        )
        try:
            following = _object(payload.get("response_metadata") or {}).get("next_cursor") or None
            return ReactionPage(
                tuple(items(payload, "items", limit)),
                None if following is None else bounded_text(following, 2048),
            )
        except ValueError:
            raise SlackRejected("invalid_response") from None

    def revoke(self, token: str) -> bool:
        """Best effort: True only when Slack confirms the token is gone."""
        try:
            payload = self._call(
                "POST", "auth.revoke", MAX_SMALL_RESPONSE, headers=self._bearer(token)
            )
        except SlackTokenDead:
            return True
        except (SlackUnavailable, SlackRejected):
            return False
        return payload.get("revoked") is True


class FakeSlackClient:
    """Synthetic Slack for tests: scripted reactions, errors and call logs."""

    def __init__(self, *, user_id: str = "U0TEST", team_id: str = "T0TEST", team_name="Test Team"):
        self.user_id, self.team_id, self.team_name = user_id, team_id, team_name
        self.scopes = frozenset({SLACK_SCOPE, "identify"})
        self.reacted: list[dict[str, Any]] = []  # Newest reaction first.
        self.exchange_error: Exception | None = None
        self.identity_error: Exception | None = None
        self.page_errors: dict[int, Exception] = {}  # By call number, from 0.
        self.on_page: Callable[[], None] | None = None
        self.revoke_result = True
        self.revoked: list[str] = []
        self.pages: list[tuple[str | None, int]] = []
        self.issued = 0

    def exchange_code(self, code: str, redirect_uri: str) -> SlackGrant:
        if self.exchange_error is not None:
            raise self.exchange_error
        self.issued += 1
        token = f"synthetic-slack-token-{self.issued}"
        return SlackGrant(token, self.scopes, self.user_id, self.team_id, self.team_name)

    def identity(self, token: str) -> SlackIdentity:
        if self.identity_error is not None:
            raise self.identity_error
        return SlackIdentity(self.user_id, self.team_id)

    def reactions(self, token: str, cursor: str | None, limit: int) -> ReactionPage:
        call = len(self.pages)
        self.pages.append((cursor, limit))
        if self.on_page is not None:
            self.on_page()
        if call in self.page_errors:
            raise self.page_errors[call]
        first = int(cursor or 0)
        last = first + limit
        return ReactionPage(
            tuple(self.reacted[first:last]), str(last) if last < len(self.reacted) else None
        )

    def revoke(self, token: str) -> bool:
        self.revoked.append(token)
        return self.revoke_result

"""Google OAuth and Gmail calls for the read-only Gmail pilot (0111).

``HttpGoogleClient`` talks to fixed Google endpoints only, never follows a redirect,
ignores proxy environment variables, caps every response, and never copies Google's
error text into an exception. ``FakeGoogleClient`` stands in for it in tests; it can
only be passed in from code, never chosen by configuration.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_ISSUER = "https://accounts.google.com"
TIMEOUT_SECONDS = 10.0
MAX_TOKEN_RESPONSE = 32 * 1024
MAX_PROFILE_RESPONSE = 16 * 1024


class GoogleUnavailable(Exception):
    """Google could not be reached, timed out, or answered with a server error."""


class GoogleRejected(Exception):
    """Google refused the request (for example an expired or reused code)."""


@dataclass(frozen=True)
class TokenGrant:
    refresh_token: str | None = field(repr=False)
    access_token: str = field(repr=False)
    token_type: str
    scopes: frozenset[str]


class GoogleClient(Protocol):
    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant: ...

    def profile(self, access_token: str) -> str: ...

    def revoke(self, token: str) -> bool: ...


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _json(raw: bytes, limit: int) -> dict[str, Any]:
    if len(raw) > limit:
        raise ValueError("Response too large")
    value = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _bounded_text(value: Any, limit: int) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= limit
        or any(ord(c) < 33 or ord(c) == 127 for c in value)
    ):
        raise ValueError("Invalid field")
    return value


def parse_grant(raw: bytes) -> TokenGrant:
    payload = _json(raw, MAX_TOKEN_RESPONSE)
    scope = payload.get("scope", "")
    if not isinstance(scope, str) or len(scope) > 4096:
        raise ValueError("Invalid scope")
    refresh = payload.get("refresh_token")
    return TokenGrant(
        refresh_token=None if refresh is None else _bounded_text(refresh, 2048),
        access_token=_bounded_text(payload.get("access_token"), 4096),
        token_type=_bounded_text(payload.get("token_type"), 32),
        scopes=frozenset(scope.split()),
    )


class HttpGoogleClient:
    def __init__(self, client_id: str, client_secret: str, *, transport: Any = None):
        import httpx2

        self._httpx = httpx2
        self._client_id = client_id
        self._client_secret = client_secret
        options: dict[str, Any] = {
            "trust_env": False,  # No proxy, netrc or certificate overrides from the environment.
            "follow_redirects": False,
            "timeout": TIMEOUT_SECONDS,
        }
        if transport is not None:  # Tests pass httpx2.MockTransport; nothing else does.
            options["transport"] = transport
        self._http = httpx2.Client(**options)

    def __repr__(self) -> str:
        return "HttpGoogleClient()"

    def _send(self, method: str, url: str, limit: int, **kwargs) -> tuple[int, bytes]:
        httpx = self._httpx
        try:
            with self._http.stream(method, url, **kwargs) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise GoogleUnavailable("response_too_large")
                return response.status_code, bytes(body)
        except httpx.TimeoutException:
            raise GoogleUnavailable("timeout") from None
        except httpx.HTTPError:
            raise GoogleUnavailable("connection") from None

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant:
        status, body = self._send(
            "POST",
            TOKEN_URL,
            MAX_TOKEN_RESPONSE,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
            headers={"Accept": "application/json"},
        )
        if status >= 500 or status == 429:
            raise GoogleUnavailable(f"status_{status}")
        if status != 200:
            raise GoogleRejected(f"status_{status}")
        try:
            return parse_grant(body)
        except (ValueError, RecursionError, UnicodeDecodeError):
            raise GoogleRejected("invalid_response") from None

    def profile(self, access_token: str) -> str:
        status, body = self._send(
            "GET",
            GMAIL_API + "/profile",
            MAX_PROFILE_RESPONSE,
            headers={"Authorization": "Bearer " + access_token, "Accept": "application/json"},
        )
        if status >= 500 or status == 429:
            raise GoogleUnavailable(f"status_{status}")
        if status != 200:
            raise GoogleRejected(f"status_{status}")
        try:
            address = _json(body, MAX_PROFILE_RESPONSE).get("emailAddress")
            return _bounded_text(address, 320)
        except (ValueError, RecursionError, UnicodeDecodeError):
            raise GoogleRejected("invalid_response") from None

    def revoke(self, token: str) -> bool:
        """Best effort: True only when Google confirms the grant is gone."""
        try:
            status, _ = self._send(
                "POST",
                REVOKE_URL,
                MAX_PROFILE_RESPONSE,
                data={"token": token},
                headers={"Accept": "application/json"},
            )
        except GoogleUnavailable:
            return False
        # 400 invalid_token means the grant was already revoked or expired.
        return status in (200, 400)


class FakeGoogleClient:
    """Synthetic Google for tests: records calls and returns scripted results."""

    def __init__(
        self,
        *,
        email: str = "gmail-test@example.com",
        scopes: frozenset[str] = frozenset({GMAIL_READONLY}),
        refresh_token: str | None = "1//synthetic-refresh-token",
        token_type: str = "Bearer",
        exchange_error: Exception | None = None,
        revoke_result: bool = True,
    ):
        self.email = email
        self.scopes = scopes
        self.refresh_token = refresh_token
        self.token_type = token_type
        self.exchange_error = exchange_error
        self.revoke_result = revoke_result
        self.exchanges: list[tuple[str, str, str]] = []
        self.revoked: list[str] = []
        self.issued = 0

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant:
        self.exchanges.append((code, verifier, redirect_uri))
        if self.exchange_error is not None:
            raise self.exchange_error
        self.issued += 1
        refresh = None if self.refresh_token is None else f"{self.refresh_token}-{self.issued}"
        return TokenGrant(refresh, f"ya29.synthetic-{self.issued}", self.token_type, self.scopes)

    def profile(self, access_token: str) -> str:
        return self.email

    def revoke(self, token: str) -> bool:
        self.revoked.append(token)
        return self.revoke_result

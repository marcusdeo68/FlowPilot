"""Google OAuth, and the Gmail calls of the read-only Gmail pilot (0111, 0113).

``HttpGoogleOAuth`` has what every Google service needs; ``HttpGoogleClient`` adds
Gmail, and ``calendar_client.py`` adds Calendar. They talk to fixed Google endpoints only, never follow a redirect,
ignore proxy environment variables, cap every response, and never copy Google's
error text into an exception. ``FakeGoogleClient`` stands in for it in tests; it can
only be passed in from code, never chosen by configuration.
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote

TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_ISSUER = "https://accounts.google.com"
# What parsing an untrusted answer can raise.
INVALID_JSON = (ValueError, RecursionError, UnicodeDecodeError)
TIMEOUT_SECONDS = 10.0  # For each connect, read and write.
TOTAL_SECONDS = 15.0  # For a whole response, however slowly it arrives.
MAX_TOKEN_RESPONSE = 32 * 1024
MAX_PROFILE_RESPONSE = 16 * 1024
MAX_LABELS_RESPONSE = 256 * 1024
MAX_LIST_RESPONSE = 64 * 1024
MAX_MESSAGE_RESPONSE = 2 * 1024 * 1024
MAX_HEADERS_RESPONSE = 64 * 1024
_LABEL_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_MESSAGE_ID = re.compile(r"[A-Za-z0-9]{1,64}")
REPLY_HEADERS = ("From", "Reply-To", "Subject", "Message-ID", "References")


class GoogleUnavailable(Exception):
    """Google could not be reached, timed out, or answered with a server error."""


class GoogleRejected(Exception):
    """Google refused the request (for example an expired or reused code)."""


class GoogleGrantExpired(GoogleRejected):
    """The refresh token no longer works: expired, revoked or replaced."""


class GoogleNotFound(GoogleRejected):
    """The message or event no longer exists."""


class GoogleTooLarge(GoogleUnavailable):
    """The response is over its size cap."""


class GoogleRateLimited(GoogleUnavailable):
    """Google asked for a pause, or refused this call for now (403 or 429)."""


@dataclass(frozen=True)
class GmailLabel:
    id: str
    name: str
    type: str


@dataclass(frozen=True)
class MessagePage:
    ids: tuple[str, ...]
    next_page_token: str | None


@dataclass(frozen=True)
class ReplyHeaders:
    """What a reply needs from the original email (0121a)."""

    thread_id: str
    headers: list[dict[str, Any]]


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

    def refresh(self, refresh_token: str) -> TokenGrant: ...

    def labels(self, access_token: str) -> list[GmailLabel]: ...

    def list_messages(
        self, access_token: str, label_id: str, page_token: str | None, max_results: int
    ) -> MessagePage: ...

    def get_message(
        self, access_token: str, message_id: str, *, headers_only: bool = False
    ) -> dict[str, Any]: ...

    def reply_headers(self, access_token: str, message_id: str) -> ReplyHeaders: ...


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def json_object(raw: bytes, limit: int) -> dict[str, Any]:
    if len(raw) > limit:
        raise ValueError("Response too large")
    value = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def bounded_text(value: Any, limit: int) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= limit
        or any(ord(c) < 33 or ord(c) == 127 for c in value)
    ):
        raise ValueError("Invalid field")
    return value


def parse_grant(raw: bytes) -> TokenGrant:
    payload = json_object(raw, MAX_TOKEN_RESPONSE)
    scope = payload.get("scope", "")
    if not isinstance(scope, str) or len(scope) > 4096:
        raise ValueError("Invalid scope")
    refresh = payload.get("refresh_token")
    return TokenGrant(
        refresh_token=None if refresh is None else bounded_text(refresh, 2048),
        access_token=bounded_text(payload.get("access_token"), 4096),
        token_type=bounded_text(payload.get("token_type"), 32),
        scopes=frozenset(scope.split()),
    )


def items(payload: dict[str, Any], name: str, limit: int) -> list[dict[str, Any]]:
    """A bounded list of objects; Google leaves an empty list out."""
    value = payload.get(name, [])
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid list")
    if not all(isinstance(item, dict) for item in value):
        raise ValueError("Invalid list item")
    return value


def _identifier(value: Any, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("Invalid identifier")
    return value


class HttpGoogleOAuth:
    """The token endpoint, revocation, and bounded read-only GET requests."""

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
        return f"{type(self).__name__}()"

    def _send(self, method: str, url: str, limit: int, **kwargs) -> tuple[int, bytes]:
        httpx = self._httpx
        deadline = time.monotonic() + TOTAL_SECONDS
        try:
            with self._http.stream(method, url, **kwargs) as response:
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise GoogleTooLarge("response_too_large")
                    if time.monotonic() > deadline:
                        raise GoogleUnavailable("timeout")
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
        except INVALID_JSON:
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

    def refresh(self, refresh_token: str) -> TokenGrant:
        status, body = self._send(
            "POST",
            TOKEN_URL,
            MAX_TOKEN_RESPONSE,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
            headers={"Accept": "application/json"},
        )
        if status >= 500 or status == 429:
            raise GoogleUnavailable(f"status_{status}")
        try:
            if (
                status == 400
                and json_object(body, MAX_TOKEN_RESPONSE).get("error") == "invalid_grant"
            ):
                raise GoogleGrantExpired("invalid_grant")
            if status == 200:
                return parse_grant(body)
        except INVALID_JSON:
            raise GoogleRejected("invalid_response") from None
        raise GoogleRejected(f"status_{status}")

    def _get(
        self, access_token: str, url: str, limit: int, params: list[tuple[str, str]]
    ) -> dict[str, Any]:
        """One read-only GET. Only the status decides the outcome of a refusal."""
        status, body = self._send(
            "GET",
            url,
            limit,
            params=params,
            headers={"Authorization": "Bearer " + access_token, "Accept": "application/json"},
        )
        if status in (403, 429):
            raise GoogleRateLimited(f"status_{status}")
        if status >= 500 or status == 401:
            raise GoogleUnavailable(f"status_{status}")
        if status in (404, 410):
            raise GoogleNotFound(f"status_{status}")
        if status != 200:
            raise GoogleRejected(f"status_{status}")
        try:
            return json_object(body, limit)
        except INVALID_JSON:
            raise GoogleRejected("invalid_response") from None


class HttpGoogleClient(HttpGoogleOAuth):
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
            address = json_object(body, MAX_PROFILE_RESPONSE).get("emailAddress")
            return bounded_text(address, 320)
        except INVALID_JSON:
            raise GoogleRejected("invalid_response") from None

    def labels(self, access_token: str) -> list[GmailLabel]:
        payload = self._get(
            access_token,
            GMAIL_API + "/labels",
            MAX_LABELS_RESPONSE,
            [("fields", "labels(id,name,type)")],
        )
        try:
            found = []
            for item in items(payload, "labels", 10_000):
                name, kind = item.get("name"), item.get("type")
                if not isinstance(name, str) or not isinstance(kind, str):
                    raise ValueError("Invalid label")
                # Only user labels can match; a system label's ID is not checked.
                if kind == "user":
                    found.append(GmailLabel(_identifier(item.get("id"), _LABEL_ID), name, kind))
            return found
        except ValueError:
            raise GoogleRejected("invalid_response") from None

    def list_messages(
        self, access_token: str, label_id: str, page_token: str | None, max_results: int
    ) -> MessagePage:
        params = [
            ("labelIds", label_id),
            ("maxResults", str(max_results)),
            ("includeSpamTrash", "false"),
            ("fields", "messages/id,nextPageToken"),
        ]
        if page_token is not None:
            params.append(("pageToken", page_token))
        payload = self._get(access_token, GMAIL_API + "/messages", MAX_LIST_RESPONSE, params)
        try:
            token = payload.get("nextPageToken")
            return MessagePage(
                tuple(
                    _identifier(item.get("id"), _MESSAGE_ID)
                    for item in items(payload, "messages", max_results)
                ),
                None if token is None else bounded_text(token, 512),
            )
        except ValueError:
            raise GoogleRejected("invalid_response") from None

    def get_message(
        self, access_token: str, message_id: str, *, headers_only: bool = False
    ) -> dict[str, Any]:
        params = [("format", "full"), ("fields", "id,internalDate,payload")]
        if headers_only:
            params = [
                ("format", "metadata"),
                ("metadataHeaders", "Subject"),
                ("metadataHeaders", "From"),
                ("metadataHeaders", "Date"),
                ("fields", "id,internalDate,payload/headers"),
            ]
        message = self._get(
            access_token,
            GMAIL_API + "/messages/" + quote(message_id, safe=""),
            MAX_HEADERS_RESPONSE if headers_only else MAX_MESSAGE_RESPONSE,
            params,
        )
        if message.get("id") != message_id or not isinstance(message.get("payload"), dict):
            raise GoogleRejected("invalid_response")
        return message

    def reply_headers(self, access_token: str, message_id: str) -> ReplyHeaders:
        """Read again at the moment of replying, which also proves the email is still there."""
        params = [("format", "metadata")]
        params += [("metadataHeaders", name) for name in REPLY_HEADERS]
        params.append(("fields", "id,threadId,payload/headers"))
        message = self._get(
            access_token,
            GMAIL_API + "/messages/" + quote(message_id, safe=""),
            MAX_HEADERS_RESPONSE,
            params,
        )
        try:
            payload = message.get("payload")
            if message.get("id") != message_id or not isinstance(payload, dict):
                raise ValueError("Invalid message")
            return ReplyHeaders(
                _identifier(message.get("threadId"), _MESSAGE_ID), items(payload, "headers", 200)
            )
        except ValueError:
            raise GoogleRejected("invalid_response") from None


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
        # Gmail itself: the mailbox's labels, and labelled messages, newest first.
        self.label_list = [GmailLabel("Label_7", "FlowPilot", "user")]
        self.messages: dict[str, dict[str, Any]] = {}
        self.refresh_error: Exception | None = None
        self.label_error: Exception | None = None
        self.list_error: Exception | None = None
        self.get_errors: dict[str, Exception] = {}
        self.large_headers: set[str] = set()  # Too large even without their text.
        self.page_size: int | None = None
        self.on_get: Callable[[str], None] | None = None
        self.refreshed: list[str] = []
        self.listed: list[tuple[str, str | None]] = []
        self.fetched: list[tuple[str, bool]] = []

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

    def refresh(self, refresh_token: str) -> TokenGrant:
        self.refreshed.append(refresh_token)
        if self.refresh_error is not None:
            raise self.refresh_error
        return TokenGrant(None, "ya29.synthetic-refreshed", self.token_type, self.scopes)

    def labels(self, access_token: str) -> list[GmailLabel]:
        if self.label_error is not None:
            raise self.label_error
        return list(self.label_list)

    def list_messages(
        self, access_token: str, label_id: str, page_token: str | None, max_results: int
    ) -> MessagePage:
        self.listed.append((label_id, page_token))
        if self.list_error is not None:
            raise self.list_error
        size = min(max_results, self.page_size or max_results)
        first = int(page_token or 0)
        ids = list(self.messages)
        more = first + size < len(ids)
        return MessagePage(tuple(ids[first : first + size]), str(first + size) if more else None)

    def get_message(
        self, access_token: str, message_id: str, *, headers_only: bool = False
    ) -> dict[str, Any]:
        self.fetched.append((message_id, headers_only))
        if self.on_get is not None:
            self.on_get(message_id)
        if message_id in self.large_headers:
            raise GoogleTooLarge("response_too_large")
        error = self.get_errors.get(message_id)
        if error is not None and not (headers_only and isinstance(error, GoogleTooLarge)):
            raise error
        return self.messages[message_id]

    def reply_headers(self, access_token: str, message_id: str) -> ReplyHeaders:
        self.fetched.append((message_id, True))
        error = self.get_errors.get(message_id)
        if error is not None:
            raise error
        message = self.messages[message_id]
        return ReplyHeaders(
            message.get("threadId", "t" + message_id), message["payload"].get("headers", [])
        )

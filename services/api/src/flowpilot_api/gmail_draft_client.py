"""Gmail drafts: create one, and find it again (0121a). Nothing here can send.

Built on ``HttpGoogleOAuth``: fixed Google endpoints, no redirects, no proxy settings,
capped responses, and Google's error text never copied. Creating a draft is not
idempotent at Google, so its outcome is classified: ``DraftRefused`` means Google
answered that nothing was created; ``DraftUncertain`` means it may have been.
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from flowpilot_api.google_client import (
    GMAIL_API,
    INVALID_JSON,
    MAX_HEADERS_RESPONSE,
    MAX_LIST_RESPONSE,
    MAX_PROFILE_RESPONSE,
    TOTAL_SECONDS,
    GoogleNotFound,
    GoogleRejected,
    GoogleUnavailable,
    HttpGoogleOAuth,
    TokenGrant,
    bounded_text,
    items,
    json_object,
)

GMAIL_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
MAX_RAW = 64 * 1024  # A 10,000-character body with headers, base64-encoded, fits.
MAX_CREATE_RESPONSE = 16 * 1024
_DRAFT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_THREAD_ID = re.compile(r"[A-Za-z0-9]{1,64}")


class DraftRefused(Exception):
    """Google answered, and no draft was created."""


class DraftUncertain(Exception):
    """No usable answer: the draft may or may not exist."""


@dataclass(frozen=True)
class CreatedDraft:
    draft_id: str
    message_id: str
    thread_id: str


@dataclass(frozen=True)
class DraftPage:
    drafts: tuple[CreatedDraft, ...]
    next_page_token: str | None


class GmailDraftClient(Protocol):
    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant: ...

    def refresh(self, refresh_token: str) -> TokenGrant: ...

    def revoke(self, token: str) -> bool: ...

    def profile(self, access_token: str) -> str: ...

    def create_draft(self, access_token: str, raw: str, thread_id: str) -> CreatedDraft: ...

    def list_drafts(self, access_token: str, page_token: str | None) -> DraftPage: ...

    def draft_message_id(self, access_token: str, draft_id: str) -> str | None: ...


def _draft(item: Any) -> CreatedDraft:
    message = item.get("message") if isinstance(item, dict) else None
    if not isinstance(message, dict):
        raise ValueError("Invalid draft")
    draft_id, message_id, thread_id = item.get("id"), message.get("id"), message.get("threadId")
    if not (
        isinstance(draft_id, str)
        and isinstance(message_id, str)
        and isinstance(thread_id, str)
        and _DRAFT_ID.fullmatch(draft_id)
        and _DRAFT_ID.fullmatch(message_id)
        and _THREAD_ID.fullmatch(thread_id)
    ):
        raise ValueError("Invalid draft")
    return CreatedDraft(draft_id, message_id, thread_id)


class HttpGmailDraftClient(HttpGoogleOAuth):
    def _bearer(self, access_token: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + access_token, "Accept": "application/json"}

    def profile(self, access_token: str) -> str:
        status, body = self._send(
            "GET", GMAIL_API + "/profile", MAX_PROFILE_RESPONSE, headers=self._bearer(access_token)
        )
        if status >= 500 or status == 429:
            raise GoogleUnavailable(f"status_{status}")
        if status != 200:
            raise GoogleRejected(f"status_{status}")
        try:
            return bounded_text(json_object(body, MAX_PROFILE_RESPONSE).get("emailAddress"), 320)
        except INVALID_JSON:
            raise GoogleRejected("invalid_response") from None

    def create_draft(self, access_token: str, raw: str, thread_id: str) -> CreatedDraft:
        if len(raw) > MAX_RAW or not _THREAD_ID.fullmatch(thread_id):
            raise DraftRefused("invalid_request")
        status, body = self._create(
            params=[("fields", "id,message(id,threadId)")],
            content=json.dumps({"message": {"raw": raw, "threadId": thread_id}}),
            headers={**self._bearer(access_token), "Content-Type": "application/json"},
        )
        if body is None:  # The answer was too large or too slow to read.
            if 400 <= status < 500:
                raise DraftRefused(f"status_{status}")
            raise DraftUncertain("unreadable")
        # A 2xx we cannot read still means Google may have created it.
        if 200 <= status < 300:
            try:
                return _draft(json_object(body, MAX_CREATE_RESPONSE))
            except INVALID_JSON:
                raise DraftUncertain("invalid_response") from None
        if status >= 500:
            raise DraftUncertain(f"status_{status}")
        raise DraftRefused(f"status_{status}")  # Every 4xx, including 403 and 429.

    def _create(self, **kwargs) -> tuple[int, bytes | None]:
        """POST a draft. The status is kept even when the body cannot be read.

        Raises ``DraftUncertain`` when no status arrived at all.
        """
        httpx = self._httpx
        deadline = time.monotonic() + TOTAL_SECONDS
        try:
            with self._http.stream("POST", GMAIL_API + "/drafts", **kwargs) as response:
                status, body = response.status_code, bytearray()
                try:
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_CREATE_RESPONSE or time.monotonic() > deadline:
                            return status, None
                except httpx.HTTPError:
                    return status, None
                return status, bytes(body)
        except httpx.HTTPError:
            raise DraftUncertain("no_answer") from None

    def list_drafts(self, access_token: str, page_token: str | None) -> DraftPage:
        params = [
            ("maxResults", "100"),
            ("includeSpamTrash", "true"),  # A draft moved to Trash still exists.
            ("fields", "drafts(id,message(id,threadId)),nextPageToken"),
        ]
        if page_token is not None:
            params.append(("pageToken", page_token))
        payload = self._get(access_token, GMAIL_API + "/drafts", MAX_LIST_RESPONSE, params)
        try:
            token = payload.get("nextPageToken")
            return DraftPage(
                tuple(_draft(item) for item in items(payload, "drafts", 100)),
                None if token is None else bounded_text(token, 512),
            )
        except ValueError:
            raise GoogleRejected("invalid_response") from None

    def draft_message_id(self, access_token: str, draft_id: str) -> str | None:
        """The draft's Message-ID header, or None when it has none."""
        payload = self._get(
            access_token,
            GMAIL_API + "/drafts/" + quote(draft_id, safe=""),
            MAX_HEADERS_RESPONSE,
            [
                ("format", "metadata"),
                ("metadataHeaders", "Message-ID"),
                ("fields", "id,message(payload/headers)"),
            ],
        )
        try:
            message = payload.get("message")
            if payload.get("id") != draft_id or not isinstance(message, dict):
                raise ValueError("Invalid draft")
            headers = message.get("payload", {}).get("headers", [])
            if not isinstance(headers, list):
                raise ValueError("Invalid headers")
            found = [
                h.get("value")
                for h in headers[:50]
                if isinstance(h, dict) and str(h.get("name", "")).lower() == "message-id"
            ]
            return found[0] if len(found) == 1 and isinstance(found[0], str) else None
        except (ValueError, AttributeError):
            raise GoogleRejected("invalid_response") from None


class FakeGmailDraftClient:
    """Synthetic Gmail drafts for tests: keeps drafts, and can lose or delay answers."""

    def __init__(self, *, email: str = "gmail-test@example.com"):
        self.email = email
        self.scopes = frozenset({GMAIL_COMPOSE})
        self.drafts: list[tuple[CreatedDraft, str]] = []  # With the Message-ID header.
        self.raws: list[str] = []
        self.revoked: list[str] = []
        self.refresh_error: Exception | None = None
        self.create_error: Exception | None = None  # Raised before creating.
        self.lose_answer = False  # Create, then raise DraftUncertain.
        self.list_error: Exception | None = None
        self.on_create: Callable[[], None] | None = None
        self.creates = 0
        self.threads: dict[str, str] = {}  # Thread to answer with, when it differs.
        self.page_size = 100
        self.hidden = False  # List only the extra drafts, as if Gmail lagged.
        self.unreadable: set[str] = set()  # Listed, but reading answers 404.
        self.extra: list[tuple[CreatedDraft, str]] = []  # Other drafts, listed first.

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant:
        return TokenGrant(
            "1//synthetic-draft-refresh", "ya29.synthetic-draft", "Bearer", self.scopes
        )

    def refresh(self, refresh_token: str) -> TokenGrant:
        if self.refresh_error is not None:
            raise self.refresh_error
        return TokenGrant(None, "ya29.synthetic-draft-refreshed", "Bearer", self.scopes)

    def revoke(self, token: str) -> bool:
        self.revoked.append(token)
        return True

    def profile(self, access_token: str) -> str:
        return self.email

    def create_draft(self, access_token: str, raw: str, thread_id: str) -> CreatedDraft:
        self.creates += 1
        if self.on_create is not None:
            self.on_create()
        if self.create_error is not None:
            raise self.create_error
        import base64
        import email

        parsed = email.message_from_bytes(base64.urlsafe_b64decode(raw))
        number = len(self.drafts) + 1
        created = CreatedDraft(f"r-{number}", f"m{number}", self.threads.get(thread_id, thread_id))
        self.drafts.append((created, str(parsed["Message-ID"])))
        self.raws.append(raw)
        if self.lose_answer:
            raise DraftUncertain("no_answer")
        return created

    def list_drafts(self, access_token: str, page_token: str | None) -> DraftPage:
        if self.list_error is not None:
            raise self.list_error
        listed = [d for d, _ in self.extra + ([] if self.hidden else self.drafts)]
        first = int(page_token or 0)
        end = first + self.page_size
        return DraftPage(tuple(listed[first:end]), str(end) if end < len(listed) else None)

    def draft_message_id(self, access_token: str, draft_id: str) -> str | None:
        if draft_id in self.unreadable:
            raise GoogleNotFound("gone")
        return next(m for d, m in self.extra + self.drafts if d.draft_id == draft_id)

"""Browser routes that connect, import from and disconnect Gmail. Cookie sessions only.

Google returns the person to ``/callback`` with a cross-site top-level GET, which
carries the Lax pending cookie but not the Strict session cookie. That page changes
nothing: it shows a button whose same-origin form POST to ``/complete`` does carry
the session cookie. Completion then requires the exact Origin, a signed-in session
with write access, and the single-use pending record bound to that same session
(the CSRF model of sign-in completion, decision 0019).
"""

import re
from collections.abc import Callable
from html import escape
from typing import Annotated
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from flowpilot_api.browser_sessions import InvalidSession, SessionUnavailable
from flowpilot_api.gmail_connections import (
    GMAIL_PATH,
    PENDING_COOKIE,
    PENDING_SECONDS,
    GmailConnectionService,
    GmailDisabled,
    GmailGrantRefused,
    GmailNotRegistered,
    GmailStorageUnavailable,
    GmailUnavailable,
    InvalidConnectTransaction,
    StaleGmailDisclosure,
)
from flowpilot_api.gmail_import import (
    GmailChangedDuringImport,
    GmailExpired,
    GmailImportService,
    GmailImportTooSoon,
    GmailNotConnected,
)
from flowpilot_api.google_client import GOOGLE_ISSUER
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.login import SIGN_IN_STYLE, SIGN_IN_STYLE_HASH
from flowpilot_api.session_routes import BrowserAuth, session_cookie
from flowpilot_api.workspace_ui import WORKSPACE_URL
from flowpilot_api.write_limits import WriteLimitUnavailable, WriteRateLimited

_STATE = re.compile(r"[A-Za-z0-9_-]{43}")
OPEN_FLOWPILOT = '<p><a href="/api/v2/workspace">Open FlowPilot</a></p>'
NOT_CONNECTED = "<h1>Gmail was not connected</h1>"


class StartConnection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    disclosure_version: int = Field(ge=1, le=32767)


class ImportLabelled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: UUID


def _pending(request: Request) -> str:
    count = sum(
        "=" in part and part.split("=", 1)[0].strip() == PENDING_COOKIE
        for header in request.headers.getlist("cookie")
        for part in header.split(";")
    )
    value = request.cookies.get(PENDING_COOKIE)
    if count != 1 or not value or not _STATE.fullmatch(value):
        raise InvalidConnectTransaction
    return value


def callback_fields(raw: str) -> dict[str, str]:
    """Keep only ``state`` and either ``code`` or a fixed error marker."""
    try:
        pairs = parse_qsl(
            raw,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=16,
            encoding="utf-8",
            errors="strict",
        )
    except ValueError as exc:
        raise InvalidConnectTransaction from exc
    fields = dict(pairs)
    if (
        len(fields) != len(pairs)
        or ("code" in fields) == ("error" in fields)
        or not _STATE.fullmatch(fields.get("state", ""))
        or ("iss" in fields and fields["iss"] != GOOGLE_ISSUER)
        or any(
            not v or len(v) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in v)
            for v in fields.values()
        )
    ):
        raise InvalidConnectTransaction
    # Scope, account hints and diagnostic fields never enter the form.
    if "error" in fields:
        return {"state": fields["state"], "error": "provider_error"}
    return {"state": fields["state"], "code": fields["code"]}


def gmail_routes(
    service: GmailConnectionService,
    importer: GmailImportService,
    browser: BrowserAuth,
    read_identity,
    write_identity,
    count_write: Callable[[AccessIdentity], None],
) -> APIRouter:
    router = APIRouter()
    origin = browser.sessions.browser.origin

    def available():
        if not service.enabled:
            raise HTTPException(404, "Not found")

    def page(content: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(
            "<!doctype html><html lang=en><meta charset=utf-8>"
            '<meta name=viewport content="width=device-width, initial-scale=1">'
            f"<title>FlowPilot: Gmail</title><style>{SIGN_IN_STYLE}</style><main>"
            + content
            + "</main></html>",
            status_code=status,
            headers={
                "Content-Security-Policy": "default-src 'none'; form-action 'self';"
                " base-uri 'none'; frame-ancestors 'none';"
                f" style-src 'sha256-{SIGN_IN_STYLE_HASH}'",
                "Cache-Control": "no-store",
                # The callback URL holds the one-time code; never send it onwards.
                "Referrer-Policy": "strict-origin",
            },
        )

    def clear(response: Response) -> Response:
        response.delete_cookie(
            PENDING_COOKIE,
            path=GMAIL_PATH,
            httponly=True,
            secure=browser.sessions.browser.secure,
            samesite="lax",
        )
        return response

    def cookie_session(request: Request) -> str:
        credential = session_cookie(request)
        if credential is None:
            raise HTTPException(401, "Connect Gmail from a signed-in FlowPilot tab")
        return credential

    @router.get(GMAIL_PATH)
    def status(request: Request, user: Annotated[AccessIdentity, Depends(read_identity)]):
        available()
        # A cookie read must come from the signed-in tab, which sends its CSRF token.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        try:
            return service.status(user.principal)
        except GmailStorageUnavailable as exc:
            raise HTTPException(503, "Gmail status is temporarily unavailable") from exc

    @router.post(GMAIL_PATH + "/start")
    def start(
        request: Request,
        response: Response,
        payload: StartConnection,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        available()
        credential = cookie_session(request)
        try:
            pending = service.start(user.principal, credential, payload.disclosure_version)
        except StaleGmailDisclosure as exc:
            raise HTTPException(409, "The Gmail notice changed; reload and read it again") from exc
        except GmailNotRegistered as exc:
            raise HTTPException(409, "Finish setting up your FlowPilot account first") from exc
        except GmailStorageUnavailable as exc:
            raise HTTPException(503, "Gmail connections are temporarily unavailable") from exc
        response.set_cookie(
            PENDING_COOKIE,
            pending.verifier,
            path=GMAIL_PATH,
            max_age=PENDING_SECONDS,
            httponly=True,
            secure=browser.sessions.browser.secure,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        return {"authorization_url": pending.authorization_url}

    @router.get(GMAIL_PATH + "/callback", response_class=HTMLResponse)
    def callback(request: Request):
        available()
        try:
            # Google returns here cross-site, so only the host is checked; nothing changes.
            if f"{request.url.scheme}://{request.url.netloc}" != origin:
                raise InvalidConnectTransaction
            _pending(request)
            raw = request.scope["query_string"]
            if len(raw) > 8192:
                raise InvalidConnectTransaction
            fields = callback_fields(raw.decode("ascii"))
        except (InvalidConnectTransaction, UnicodeError):
            return page(
                NOT_CONNECTED + "<p>This link expired or was already used. Start again from"
                " FlowPilot.</p>" + OPEN_FLOWPILOT,
                400,
            )
        hidden = "".join(
            f'<input type=hidden name="{escape(k, quote=True)}" value="{escape(v, quote=True)}">'
            for k, v in fields.items()
        )
        return page(
            f'<h1>Connect Gmail</h1><form method=post action="{GMAIL_PATH}/complete">'
            + hidden
            + "<button type=submit autofocus>Finish connecting Gmail</button></form>"
        )

    def finish(request: Request, raw: str) -> Response:
        try:
            verifier = _pending(request)
            fields = callback_fields(raw)
            credential = session_cookie(request)
            if credential is None:
                return clear(
                    page(
                        NOT_CONNECTED + "<p>Sign in to FlowPilot in this browser, then connect"
                        " again.</p>" + OPEN_FLOWPILOT,
                        401,
                    )
                )
            user = browser.sessions.resolve(credential)
            if "flowpilot:write" not in user.scopes:
                return clear(page(NOT_CONNECTED + "<p>This session cannot make changes.</p>", 403))
            count_write(user)
            service.consume(user.principal, credential, fields["state"], verifier)
            if "error" in fields:
                return clear(
                    page(NOT_CONNECTED + "<p>Google did not grant access.</p>" + OPEN_FLOWPILOT)
                )
            service.finish(user.principal, fields["code"], verifier)
        except WriteRateLimited as exc:
            response = page(NOT_CONNECTED + "<p>Too many changes. Try again later.</p>", 429)
            response.headers["Retry-After"] = str(exc.retry_after)
            return clear(response)
        except HTTPException as exc:
            # Other refusals, as a page.
            return clear(page(NOT_CONNECTED + "<p>Try again later.</p>", exc.status_code))
        except (InvalidConnectTransaction, InvalidSession, GmailNotRegistered):
            return clear(
                page(
                    NOT_CONNECTED + "<p>This link expired or was already used. Start again"
                    " from FlowPilot.</p>" + OPEN_FLOWPILOT,
                    400,
                )
            )
        except GmailGrantRefused as exc:
            reason = (
                "FlowPilot needs permission to read your email to import the emails you"
                " label FlowPilot. Nothing was connected."
                if exc.reason == "scope"
                else "Google's answer could not be used. Nothing was connected."
            )
            return clear(page(NOT_CONNECTED + f"<p>{reason}</p>" + OPEN_FLOWPILOT, 400))
        except (
            GmailUnavailable,
            GmailStorageUnavailable,
            SessionUnavailable,
            WriteLimitUnavailable,
        ):
            return clear(
                page(
                    NOT_CONNECTED + "<p>Gmail or FlowPilot is temporarily unavailable. Try"
                    " again later.</p>" + OPEN_FLOWPILOT,
                    503,
                )
            )
        except GmailDisabled:
            return clear(page(NOT_CONNECTED, 404))
        return clear(
            RedirectResponse(
                WORKSPACE_URL,
                status_code=303,
                headers={"Cache-Control": "no-store", "Referrer-Policy": "strict-origin"},
            )
        )

    @router.post(GMAIL_PATH + "/complete")
    async def complete(request: Request):
        available()
        browser.check_origin(request, required=True)
        if request.headers.get("content-type") != "application/x-www-form-urlencoded":
            return clear(page(NOT_CONNECTED, 400))
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 8192:
                return clear(page(NOT_CONNECTED, 400))
            raw.extend(chunk)
        try:
            decoded = raw.decode("ascii")
        except UnicodeError:
            return clear(page(NOT_CONNECTED, 400))
        return await run_in_threadpool(finish, request, decoded)

    @router.post(GMAIL_PATH + "/import")
    def import_labelled(
        request: Request,
        payload: ImportLabelled,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        available()
        cookie_session(request)
        try:
            return importer.import_labelled(user.principal, payload.workspace_id)
        except GmailNotConnected as exc:
            raise HTTPException(409, "Connect Gmail first.") from exc
        except GmailExpired as exc:
            raise HTTPException(409, "Gmail access expired. Connect again to continue.") from exc
        except GmailImportTooSoon as exc:
            raise HTTPException(
                409, "You started an import a moment ago. Wait a minute, then try again."
            ) from exc
        except GmailChangedDuringImport as exc:
            raise HTTPException(
                409, "The Gmail connection changed, so nothing was imported."
            ) from exc
        except (GmailUnavailable, GmailStorageUnavailable) as exc:
            raise HTTPException(503, "Gmail import is temporarily unavailable") from exc

    @router.post(GMAIL_PATH + "/disconnect")
    def disconnect(request: Request, user: Annotated[AccessIdentity, Depends(write_identity)]):
        available()
        cookie_session(request)
        try:
            return service.disconnect(user.principal)
        except GmailNotRegistered as exc:
            raise HTTPException(409, "Finish setting up your FlowPilot account first") from exc
        except GmailStorageUnavailable as exc:
            raise HTTPException(503, "Gmail connections are temporarily unavailable") from exc

    return router

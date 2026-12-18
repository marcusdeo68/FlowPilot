"""Browser routes that connect, import from and disconnect one provider (0111, 0116).

Cookie sessions only. The provider returns the person to ``/callback`` with a
cross-site top-level GET, which carries the Lax pending cookie but not the Strict
session cookie. That page changes nothing: it shows a button whose same-origin form
POST to ``/complete`` does carry the session cookie. Completion then requires the
exact Origin, a signed-in session with write access, and the single-use pending
record bound to that same session (the CSRF model of sign-in completion, decision
0019).
"""

import re
from collections.abc import Callable
from html import escape
from typing import Annotated, Any
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from flowpilot_api.browser_sessions import InvalidSession, SessionUnavailable
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.login import SIGN_IN_STYLE, SIGN_IN_STYLE_HASH
from flowpilot_api.provider_connections import (
    PENDING_SECONDS,
    AccountNotRegistered,
    AlreadyConnected,
    ConnectionChanged,
    ConnectionExpired,
    ConnectionService,
    ConnectionStorageUnavailable,
    GrantRefused,
    ImportTooSoon,
    InvalidConnectTransaction,
    NotConnected,
    ProviderDisabled,
    ProviderUnavailable,
    StaleDisclosure,
)
from flowpilot_api.session_routes import BrowserAuth, session_cookie
from flowpilot_api.work_service import Principal
from flowpilot_api.workspace_ui import WORKSPACE_URL
from flowpilot_api.write_limits import WriteLimitUnavailable, WriteRateLimited

_STATE = re.compile(r"[A-Za-z0-9_-]{43}")
OPEN_FLOWPILOT = '<p><a href="/api/v2/workspace">Open FlowPilot</a></p>'


class StartConnection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    disclosure_version: int = Field(ge=1, le=32767)


class ImportInto(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: UUID


def _pending(request: Request, cookie: str) -> str:
    count = sum(
        "=" in part and part.split("=", 1)[0].strip() == cookie
        for header in request.headers.getlist("cookie")
        for part in header.split(";")
    )
    value = request.cookies.get(cookie)
    if count != 1 or not value or not _STATE.fullmatch(value):
        raise InvalidConnectTransaction
    return value


def callback_fields(raw: str, issuer: str | None) -> dict[str, str]:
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
        or ("iss" in fields and fields["iss"] != issuer)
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


def provider_routes(
    service: ConnectionService[Any],
    import_into: Callable[[Principal, UUID], Any] | None,
    browser: BrowserAuth,
    read_identity,
    write_identity,
    count_write: Callable[[AccessIdentity], None],
) -> APIRouter:
    router = APIRouter()
    origin = browser.sessions.browser.origin
    spec = service.spec
    label, path = spec.label, spec.path
    not_connected = f"<h1>{label} was not connected</h1>"

    def available():
        if not service.enabled:
            raise HTTPException(404, "Not found")

    def page(content: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(
            "<!doctype html><html lang=en><meta charset=utf-8>"
            '<meta name=viewport content="width=device-width, initial-scale=1">'
            f"<title>FlowPilot: {label}</title><style>{SIGN_IN_STYLE}</style><main>"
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
            spec.cookie,
            path=path,
            httponly=True,
            secure=browser.sessions.browser.secure,
            samesite="lax",
        )
        return response

    def cookie_session(request: Request) -> str:
        credential = session_cookie(request)
        if credential is None:
            raise HTTPException(401, f"Connect {label} from a signed-in FlowPilot tab")
        return credential

    @router.get(path)
    def status(request: Request, user: Annotated[AccessIdentity, Depends(read_identity)]):
        available()
        # A cookie read must come from the signed-in tab, which sends its CSRF token.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        try:
            return service.status(user.principal)
        except ConnectionStorageUnavailable as exc:
            raise HTTPException(503, f"{label} status is temporarily unavailable") from exc

    @router.post(path + "/start")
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
        except AlreadyConnected as exc:
            raise HTTPException(
                409, f"{label} is already connected. Disconnect it first, then connect again."
            ) from exc
        except StaleDisclosure as exc:
            raise HTTPException(
                409, f"The {label} notice changed; reload and read it again"
            ) from exc
        except AccountNotRegistered as exc:
            raise HTTPException(409, "Finish setting up your FlowPilot account first") from exc
        except ConnectionStorageUnavailable as exc:
            raise HTTPException(503, f"{label} connections are temporarily unavailable") from exc
        response.set_cookie(
            spec.cookie,
            pending.verifier,
            path=path,
            max_age=PENDING_SECONDS,
            httponly=True,
            secure=browser.sessions.browser.secure,
            samesite="lax",
        )
        response.headers["Cache-Control"] = "no-store"
        return {"authorization_url": pending.authorization_url}

    @router.get(path + "/callback", response_class=HTMLResponse)
    def callback(request: Request):
        available()
        try:
            # The provider returns here cross-site, so only the host is checked; nothing changes.
            if f"{request.url.scheme}://{request.url.netloc}" != origin:
                raise InvalidConnectTransaction
            _pending(request, spec.cookie)
            raw = request.scope["query_string"]
            if len(raw) > 8192:
                raise InvalidConnectTransaction
            fields = callback_fields(raw.decode("ascii"), spec.issuer)
        except (InvalidConnectTransaction, UnicodeError):
            return page(
                not_connected + "<p>This link expired or was already used. Start again from"
                " FlowPilot.</p>" + OPEN_FLOWPILOT,
                400,
            )
        hidden = "".join(
            f'<input type=hidden name="{escape(k, quote=True)}" value="{escape(v, quote=True)}">'
            for k, v in fields.items()
        )
        return page(
            f'<h1>Connect {label}</h1><form method=post action="{path}/complete">'
            + hidden
            + f"<button type=submit autofocus>Finish connecting {label}</button></form>"
        )

    def finish(request: Request, raw: str) -> Response:
        try:
            verifier = _pending(request, spec.cookie)
            fields = callback_fields(raw, spec.issuer)
            credential = session_cookie(request)
            if credential is None:
                return clear(
                    page(
                        not_connected + "<p>Sign in to FlowPilot in this browser, then connect"
                        " again.</p>" + OPEN_FLOWPILOT,
                        401,
                    )
                )
            user = browser.sessions.resolve(credential)
            if "flowpilot:write" not in user.scopes:
                return clear(page(not_connected + "<p>This session cannot make changes.</p>", 403))
            count_write(user)
            service.consume(user.principal, credential, fields["state"], verifier)
            if "error" in fields:
                return clear(
                    page(
                        not_connected
                        + f"<p>{spec.company} did not grant access.</p>"
                        + OPEN_FLOWPILOT
                    )
                )
            service.finish(user.principal, fields["code"], verifier)
        except WriteRateLimited as exc:
            response = page(not_connected + "<p>Too many changes. Try again later.</p>", 429)
            response.headers["Retry-After"] = str(exc.retry_after)
            return clear(response)
        except HTTPException as exc:
            # Other refusals, as a page.
            return clear(page(not_connected + "<p>Try again later.</p>", exc.status_code))
        except (InvalidConnectTransaction, InvalidSession, AccountNotRegistered):
            return clear(
                page(
                    not_connected + "<p>This link expired or was already used. Start again"
                    " from FlowPilot.</p>" + OPEN_FLOWPILOT,
                    400,
                )
            )
        except GrantRefused as exc:
            reason = (
                spec.scope_needed
                if exc.reason == "scope"
                else f"{label} is already connected. Disconnect it in FlowPilot first."
                if exc.reason == "connected"
                else f"{spec.company}'s answer could not be used. Nothing was connected."
            )
            return clear(page(not_connected + f"<p>{reason}</p>" + OPEN_FLOWPILOT, 400))
        except (
            ProviderUnavailable,
            ConnectionStorageUnavailable,
            SessionUnavailable,
            WriteLimitUnavailable,
        ):
            return clear(
                page(
                    not_connected + f"<p>{label} or FlowPilot is temporarily unavailable. Try"
                    " again later.</p>" + OPEN_FLOWPILOT,
                    503,
                )
            )
        except ProviderDisabled:
            return clear(page(not_connected, 404))
        return clear(
            RedirectResponse(
                WORKSPACE_URL,
                status_code=303,
                headers={"Cache-Control": "no-store", "Referrer-Policy": "strict-origin"},
            )
        )

    @router.post(path + "/complete")
    async def complete(request: Request):
        available()
        browser.check_origin(request, required=True)
        if request.headers.get("content-type") != "application/x-www-form-urlencoded":
            return clear(page(not_connected, 400))
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 8192:
                return clear(page(not_connected, 400))
            raw.extend(chunk)
        try:
            decoded = raw.decode("ascii")
        except UnicodeError:
            return clear(page(not_connected, 400))
        return await run_in_threadpool(finish, request, decoded)

    # A connection that imports nothing has no import route (0121a).
    if import_into is not None:
        importer = import_into

        @router.post(path + "/import")
        def import_now(
            request: Request,
            payload: ImportInto,
            user: Annotated[AccessIdentity, Depends(write_identity)],
        ):
            available()
            cookie_session(request)
            try:
                return importer(user.principal, payload.workspace_id)
            except NotConnected as exc:
                raise HTTPException(409, f"Connect {label} first.") from exc
            except ConnectionExpired as exc:
                raise HTTPException(
                    409, f"{label} access expired. Connect again to continue."
                ) from exc
            except ImportTooSoon as exc:
                raise HTTPException(
                    409, "You started an import a moment ago. Wait a minute, then try again."
                ) from exc
            except ConnectionChanged as exc:
                raise HTTPException(
                    409, f"The {label} connection changed, so nothing was imported."
                ) from exc
            except (ProviderUnavailable, ConnectionStorageUnavailable) as exc:
                raise HTTPException(503, f"{label} import is temporarily unavailable") from exc

    @router.post(path + "/disconnect")
    def disconnect(request: Request, user: Annotated[AccessIdentity, Depends(write_identity)]):
        available()
        cookie_session(request)
        try:
            return service.disconnect(user.principal)
        except AccountNotRegistered as exc:
            raise HTTPException(409, "Finish setting up your FlowPilot account first") from exc
        except ConnectionStorageUnavailable as exc:
            raise HTTPException(503, f"{label} connections are temporarily unavailable") from exc

    return router

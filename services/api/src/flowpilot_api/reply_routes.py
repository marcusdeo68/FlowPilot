"""Signed-in routes for reply drafts (0121a). Off unless Gmail and Gmail drafts are on."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from flowpilot_api.access import AccessDenied
from flowpilot_api.browser_sessions import InvalidSession
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.provider_connections import (
    ConnectionChanged,
    ConnectionExpired,
    ConnectionStorageUnavailable,
    NotConnected,
    ProviderDisabled,
    ProviderUnavailable,
)
from flowpilot_api.reply_drafts import (
    EmailGone,
    ReplyConflict,
    ReplyDraftService,
    ReplyExists,
    ReplyNotFound,
)
from flowpilot_api.reply_mime import MAX_BODY, NoReplyAddress
from flowpilot_api.session_routes import session_cookie

PATH = "/api/v2/workspaces/{workspace_id}/sources/{source_id}/reply"
DIGEST = r"^[0-9a-f]{64}$"

REPLY_CONFLICTS = {
    "different_accounts": "Gmail and Gmail drafts are connected to different accounts.",
    "locked": "This reply is being saved. Check Gmail first.",
    "stale": "This reply changed. Reload it and review it again.",
    "empty": "Write the reply before approving it.",
    "running": "Still saving this draft. Check again in a moment.",
    "not_approved": "Approve the reply before saving it.",
    "approval_expired": "The approval expired. Review the reply and approve it again.",
    "not_uncertain": "There is nothing to check for this reply.",
    "too_early": "Gmail may still be saving it. Check again in a moment.",
    "unresolved": "Gmail may still be saving this reply. Try again in a moment.",
    "not_empty": "Clear the reply text first, or edit it yourself.",
    "changed": "The reply changed while the AI was writing; nothing was changed.",
    "search_incomplete": (
        "There are too many drafts to check. Look for this reply in Gmail. If it is"
        " not there, delete it here and write it again."
    ),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReplyEdit(_Strict):
    version: int = Field(ge=1, le=2**31 - 1, strict=True)
    body: str = Field(max_length=MAX_BODY)


class ReplyApproval(_Strict):
    version: int = Field(ge=1, le=2**31 - 1, strict=True)
    payload_sha256: str = Field(pattern=DIGEST)


class ReplySave(ReplyApproval):
    request_id: UUID


def reply_routes(
    service: ReplyDraftService,
    read_identity,
    write_identity,
) -> APIRouter:
    """Writes are counted by ``write_identity`` (0077)."""
    router = APIRouter(tags=["Reply drafts"])

    def run(call):
        if not service.enabled:
            raise HTTPException(404, "Not found")
        try:
            return call()
        except (ReplyNotFound, AccessDenied, ProviderDisabled) as exc:
            raise HTTPException(404, "Not found") from exc
        except ReplyExists as exc:
            raise HTTPException(409, "This email already has a reply.") from exc
        except ReplyConflict as exc:
            headers = None if exc.retry_after is None else {"Retry-After": str(exc.retry_after)}
            raise HTTPException(409, REPLY_CONFLICTS[exc.reason], headers=headers) from exc
        except NotConnected as exc:
            raise HTTPException(409, "Connect Gmail and Gmail drafts first.") from exc
        except ConnectionExpired as exc:
            raise HTTPException(409, "Gmail access expired. Connect again to continue.") from exc
        except ConnectionChanged as exc:
            raise HTTPException(409, "The Gmail connection changed. Try again.") from exc
        except EmailGone as exc:
            raise HTTPException(409, "This email is no longer in the connected Gmail.") from exc
        except NoReplyAddress as exc:
            raise HTTPException(422, "This email has no single address to reply to.") from exc
        except ValueError as exc:
            raise HTTPException(422, "Invalid reply text.") from exc
        except (ProviderUnavailable, ConnectionStorageUnavailable) as exc:
            raise HTTPException(503, "Gmail drafts are temporarily unavailable.") from exc

    @router.get(PATH)
    def read(
        request: Request,
        workspace_id: UUID,
        source_id: UUID,
        user: Annotated[AccessIdentity, Depends(read_identity)],
    ):
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        # Write access is checked too: only someone who could save a draft sees one.
        return run(lambda: service.get(user.principal, workspace_id, source_id))

    @router.post(PATH, status_code=201)
    def prepare(
        workspace_id: UUID,
        source_id: UUID,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return run(lambda: service.prepare(user.principal, workspace_id, source_id))

    @router.put(PATH)
    def edit(
        workspace_id: UUID,
        source_id: UUID,
        payload: ReplyEdit,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return run(
            lambda: service.edit(
                user.principal, workspace_id, source_id, payload.version, payload.body
            )
        )

    @router.post(PATH + "/approve")
    def approve(
        workspace_id: UUID,
        source_id: UUID,
        payload: ReplyApproval,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return run(
            lambda: service.approve(
                user.principal, workspace_id, source_id, payload.version, payload.payload_sha256
            )
        )

    @router.post(PATH + "/save")
    def save(
        workspace_id: UUID,
        source_id: UUID,
        payload: ReplySave,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return run(
            lambda: service.save(
                user.principal,
                workspace_id,
                source_id,
                payload.version,
                payload.payload_sha256,
                payload.request_id,
            )
        )

    @router.post(PATH + "/verify")
    def verify(
        workspace_id: UUID,
        source_id: UUID,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return run(lambda: service.verify(user.principal, workspace_id, source_id))

    @router.delete(PATH, status_code=204)
    def delete(
        workspace_id: UUID,
        source_id: UUID,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> Response:
        run(lambda: service.delete(user.principal, workspace_id, source_id))
        return Response(status_code=204)

    return router

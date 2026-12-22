"""Signed-in entry points for AI task suggestions (0068) and AI reply text (0121b)."""

from collections.abc import Callable
from typing import Annotated, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from flowpilot_api.access import AccessDenied
from flowpilot_api.ai_quality import MAX_DAYS, quality_report
from flowpilot_api.ai_reply_draft import ReplyAbstained, ReplyAiRequest, ReplyAiService
from flowpilot_api.ai_suggestions import (
    AiBudgetExhausted,
    AiDisabled,
    AiRateLimited,
    AiSuggestionService,
    AiUnavailable,
    AlreadySuggested,
    ConsentChange,
    ConsentRequired,
    DuplicateRequest,
    EmailSuggestionRequest,
    InvalidLocalDate,
    InvalidModelOutput,
    ModelError,
    RequestRunning,
    StaleDisclosure,
    SuggestionRequest,
    SuggestionResult,
)
from flowpilot_api.browser_sessions import InvalidSession
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.provider_connections import ConnectionStorageUnavailable, ProviderDisabled
from flowpilot_api.reply_drafts import ReplyConflict, ReplyNotFound
from flowpilot_api.reply_routes import REPLY_CONFLICTS
from flowpilot_api.session_routes import session_cookie

INVALID = "Invalid AI suggestion request"
T = TypeVar("T")


class AiValidationProblem(BaseModel):
    detail: str


class AiRoute(APIRoute):
    """Answer every validation failure generically so a 422 never echoes the text."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"detail": INVALID})

        return handle


def answer(suggest: Callable[[], T]) -> T:
    """Map the AI service's failures to fixed answers that never include its text."""
    try:
        return suggest()
    except AiDisabled as exc:
        raise HTTPException(404, "Not found") from exc
    except InvalidLocalDate as exc:
        raise HTTPException(422, INVALID) from exc
    except ConsentRequired as exc:
        raise HTTPException(409, "Turn on AI suggestions first") from exc
    except RequestRunning as exc:
        # The header tells the page to keep the request ID and ask again.
        raise HTTPException(
            409, "This request is still running", headers={"Retry-After": "5"}
        ) from exc
    except DuplicateRequest as exc:
        raise HTTPException(409, "This request was already sent") from exc
    except AlreadySuggested as exc:
        raise HTTPException(409, "This email already has AI suggestions") from exc
    except AiRateLimited as exc:
        raise HTTPException(
            429,
            "Daily AI suggestion limit reached; try again later",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except AiBudgetExhausted as exc:
        raise HTTPException(
            503,
            "AI suggestions are paused for this month",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except AiUnavailable as exc:
        raise HTTPException(503, "AI suggestions are temporarily unavailable") from exc
    except InvalidModelOutput as exc:
        raise HTTPException(502, "The AI reply could not be used; nothing was saved") from exc
    except ModelError as exc:
        if exc.status == 503:
            raise HTTPException(503, "AI suggestions are temporarily unavailable") from exc
        raise HTTPException(502, "The AI provider refused the request") from exc


def ai_routes(service: AiSuggestionService, read_identity, write_identity) -> APIRouter:
    router = APIRouter(
        prefix="/api/v2",
        tags=["AI task suggestions"],
        route_class=AiRoute,
        responses={422: {"model": AiValidationProblem}},
    )

    def not_found() -> HTTPException:
        return HTTPException(404, "Not found")

    @router.get("/ai/settings")
    def settings(request: Request, user: Annotated[AccessIdentity, Depends(read_identity)]):
        # A cookie read must come from the signed-in tab, which sends its CSRF token.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        return service.settings(user.principal)

    @router.get("/ai/quality-report")
    def quality(
        request: Request,
        user: Annotated[AccessIdentity, Depends(read_identity)],
        days: Annotated[int, Query(ge=1, le=MAX_DAYS)] = 30,
    ) -> dict:
        # Counts and money for the signed-in person only (0123). Same cookie rule as settings.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        return quality_report(service.engine, user.principal, days, service.config.budget_microusd)

    @router.put("/ai/consent", status_code=204)
    def consent(
        payload: ConsentChange, user: Annotated[AccessIdentity, Depends(write_identity)]
    ) -> Response:
        try:
            service.grant_consent(user.principal, payload.disclosure_version)
        except AiDisabled as exc:
            raise not_found() from exc
        except StaleDisclosure as exc:
            raise HTTPException(409, "The disclosure changed; reload and read it again") from exc
        return Response(status_code=204)

    @router.post("/ai/consent/withdraw", status_code=204)
    def withdraw(user: Annotated[AccessIdentity, Depends(write_identity)]) -> Response:
        try:
            service.withdraw_consent(user.principal)
        except AiDisabled as exc:
            raise not_found() from exc
        return Response(status_code=204)

    @router.post("/workspaces/{workspace_id}/ai/task-suggestions")
    def suggest(
        workspace_id: UUID,
        payload: SuggestionRequest,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> SuggestionResult:
        return answer(lambda: service.suggest(user.principal, workspace_id, payload))

    @router.post("/workspaces/{workspace_id}/sources/{source_id}/ai/task-suggestions")
    def suggest_from_email(
        workspace_id: UUID,
        source_id: UUID,
        payload: EmailSuggestionRequest,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> SuggestionResult:
        return answer(
            lambda: service.suggest_from_email(user.principal, workspace_id, source_id, payload)
        )

    return router


def ai_reply_routes(service: ReplyAiService, read_identity, write_identity) -> APIRouter:
    """AI-proposed reply text (0121b). Off unless FLOWPILOT_AI_REPLIES=1."""
    router = APIRouter(
        prefix="/api/v2",
        tags=["AI reply drafts"],
        route_class=AiRoute,
        responses={422: {"model": AiValidationProblem}},
    )

    @router.get("/ai/reply-settings")
    def settings(request: Request, user: Annotated[AccessIdentity, Depends(read_identity)]):
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        return service.settings(user.principal)

    @router.put("/ai/reply-consent", status_code=204)
    def consent(
        payload: ConsentChange, user: Annotated[AccessIdentity, Depends(write_identity)]
    ) -> Response:
        try:
            service.grant_consent(user.principal, payload.disclosure_version)
        except AiDisabled as exc:
            raise HTTPException(404, "Not found") from exc
        except StaleDisclosure as exc:
            raise HTTPException(409, "The disclosure changed; reload and read it again") from exc
        return Response(status_code=204)

    @router.post("/ai/reply-consent/withdraw", status_code=204)
    def withdraw(user: Annotated[AccessIdentity, Depends(write_identity)]) -> Response:
        try:
            service.withdraw_consent(user.principal)
        except AiDisabled as exc:
            raise HTTPException(404, "Not found") from exc
        return Response(status_code=204)

    @router.post("/workspaces/{workspace_id}/sources/{source_id}/reply/ai-draft")
    def propose(
        workspace_id: UUID,
        source_id: UUID,
        payload: ReplyAiRequest,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        def call():
            try:
                return service.propose(user.principal, workspace_id, source_id, payload)
            except ConsentRequired as exc:
                raise HTTPException(409, "Turn on AI reply drafts first") from exc
            except ReplyAbstained as exc:
                raise HTTPException(
                    409, "The AI found nothing to reply to; nothing was changed"
                ) from exc
            except (ReplyNotFound, AccessDenied, ProviderDisabled) as exc:
                raise HTTPException(404, "Not found") from exc
            except ReplyConflict as exc:
                raise HTTPException(409, REPLY_CONFLICTS[exc.reason]) from exc
            except ConnectionStorageUnavailable as exc:
                raise HTTPException(503, "AI reply drafts are temporarily unavailable") from exc

        return answer(call)

    return router

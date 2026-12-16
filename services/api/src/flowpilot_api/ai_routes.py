"""Signed-in entry points for AI task suggestions. Off unless FLOWPILOT_AI_SUGGESTIONS=1."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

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
from flowpilot_api.session_routes import session_cookie

INVALID = "Invalid AI suggestion request"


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

    def answer(suggest: Callable[[], SuggestionResult]) -> SuggestionResult:
        try:
            return suggest()
        except AiDisabled as exc:
            raise not_found() from exc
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

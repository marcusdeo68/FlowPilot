"""Signed-in entry points for pilot feedback. The operator reads it from the command line."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from flowpilot_api.browser_sessions import InvalidSession
from flowpilot_api.feedback import (
    SENDS_PER_DAY,
    STORED_PER_USER,
    Feedback,
    FeedbackCreate,
    FeedbackList,
    FeedbackNotFound,
    FeedbackRateLimited,
    FeedbackService,
    FeedbackStoreFull,
    FeedbackUnavailable,
)
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.session_routes import session_cookie


class FeedbackValidationProblem(BaseModel):
    detail: str


class FeedbackRoute(APIRoute):
    """Answer every validation failure generically so a 422 never echoes the message."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"detail": "Invalid feedback request"})

        return handle


def feedback_routes(service: FeedbackService, read_identity, write_identity) -> APIRouter:
    router = APIRouter(
        prefix="/api/v2/feedback",
        tags=["Pilot feedback"],
        route_class=FeedbackRoute,
        responses={422: {"model": FeedbackValidationProblem}},
    )

    @router.get("")
    def own_feedback(
        request: Request, user: Annotated[AccessIdentity, Depends(read_identity)]
    ) -> FeedbackList:
        # A cookie read must come from the signed-in tab, which sends its CSRF
        # token; a bearer client authenticates with its token alone.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        return service.list(user.principal)

    @router.post("", status_code=201)
    def send(
        payload: FeedbackCreate, user: Annotated[AccessIdentity, Depends(write_identity)]
    ) -> Feedback:
        try:
            return service.create(user.principal, payload)
        except FeedbackRateLimited as exc:
            raise HTTPException(
                429,
                f"You can send {SENDS_PER_DAY} messages a day; try again later.",
                headers={"Retry-After": str(exc.retry_after)},
            ) from exc
        except FeedbackStoreFull as exc:
            raise HTTPException(
                409, f"You have {STORED_PER_USER} saved messages; delete some first."
            ) from exc
        except FeedbackUnavailable as exc:
            raise HTTPException(503, "Feedback is temporarily unavailable") from exc

    @router.post("/{feedback_id}/delete", status_code=204)
    def delete(
        feedback_id: UUID, user: Annotated[AccessIdentity, Depends(write_identity)]
    ) -> Response:
        try:
            service.delete(user.principal, feedback_id)
        except FeedbackNotFound as exc:
            raise HTTPException(404, "Feedback not found") from exc
        return Response(status_code=204)

    return router

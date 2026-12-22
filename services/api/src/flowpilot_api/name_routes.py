"""Choose your own name, and read the names of people in a workspace you share (0140)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from flowpilot_api.display_names import INVALID_NAME, NameChange
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.membership_service import MembershipService, OwnProfile, Person


class NameValidationProblem(BaseModel):
    detail: str


class NameRoute(APIRoute):
    """Answer every validation failure with fixed text, so a 422 never echoes a name."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"detail": INVALID_NAME})

        return handle


def name_routes(memberships: MembershipService, read_identity, write_identity) -> APIRouter:
    router = APIRouter(tags=["Names"])

    def set_own_name(
        payload: NameChange, user: Annotated[AccessIdentity, Depends(write_identity)]
    ) -> OwnProfile:
        return memberships.set_name(user.principal, payload)

    router.add_api_route(
        "/api/v2/me/name",
        set_own_name,
        methods=["PUT"],
        route_class_override=NameRoute,
        responses={422: {"model": NameValidationProblem}},
    )

    @router.get("/api/v2/workspaces/{workspace_id}/people")
    def people(
        workspace_id: UUID,
        user: Annotated[AccessIdentity, Depends(read_identity)],
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> list[Person]:
        return memberships.list_people(user.principal, workspace_id, limit=limit)

    return router

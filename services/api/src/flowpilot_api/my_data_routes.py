"""Your data: summary, export download, and leaving a workspace."""

import json
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from flowpilot_api.browser_sessions import InvalidSession
from flowpilot_api.identity import AccessIdentity
from flowpilot_api.membership_service import MembershipService
from flowpilot_api.my_data import MyDataService, export_filename
from flowpilot_api.session_routes import session_cookie


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


class LeaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_version: StrictInt = Field(ge=1)


class DeleteRequest(LeaveRequest):
    confirm_name: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]*$")


def my_data_routes(
    service: MyDataService, memberships: MembershipService, read_identity, write_identity
) -> APIRouter:
    router = APIRouter(prefix="/api/v2/workspaces/{workspace_id}", tags=["Your data"])

    @router.get("/my-data")
    def summary(workspace_id: UUID, user: Annotated[AccessIdentity, Depends(read_identity)]):
        return service.summary(user.principal, workspace_id)

    @router.get("/export")
    def export(
        workspace_id: UUID,
        request: Request,
        user: Annotated[AccessIdentity, Depends(read_identity)],
    ) -> Response:
        # A cookie export must come from the signed-in tab, which sends its CSRF
        # token; a bearer client authenticates with its token alone.
        if session_cookie(request) is not None and "x-csrf-token" not in request.headers:
            raise InvalidSession
        document = service.export(user.principal, workspace_id)
        return Response(
            json.dumps(document, default=_json_default, ensure_ascii=False, indent=2).encode(
                "utf-8"
            ),
            media_type="application/json",
            headers={
                "Content-Disposition": (f'attachment; filename="{export_filename(workspace_id)}"')
            },
        )

    @router.post("/leave")
    def leave(
        workspace_id: UUID,
        payload: LeaveRequest,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ):
        return memberships.leave_workspace(
            user.principal, workspace_id, expected_version=payload.expected_version
        )

    @router.post("/delete", status_code=204)
    def delete(
        workspace_id: UUID,
        payload: DeleteRequest,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> Response:
        memberships.delete_workspace(
            user.principal,
            workspace_id,
            expected_version=payload.expected_version,
            confirm_name=payload.confirm_name,
        )
        return Response(status_code=204)

    return router

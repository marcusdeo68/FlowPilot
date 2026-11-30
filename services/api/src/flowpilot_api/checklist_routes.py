"""Verified browser and bearer entry points for task checklists."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from flowpilot_api.checklists import (
    AddStep,
    ChecklistService,
    CheckStep,
    DeleteStep,
    RenameStep,
    TaskChecklist,
)
from flowpilot_api.identity import AccessIdentity


def checklist_routes(service: ChecklistService, read_identity, write_identity) -> APIRouter:
    router = APIRouter(
        prefix="/api/v2/workspaces/{workspace_id}/work/{work_id}/checklist",
        tags=["Task checklists"],
    )

    @router.get("")
    def get(
        workspace_id: UUID,
        work_id: UUID,
        user: Annotated[AccessIdentity, Depends(read_identity)],
    ) -> TaskChecklist:
        return service.get(user.principal, workspace_id, work_id)

    @router.post("", status_code=201)
    def add(
        workspace_id: UUID,
        work_id: UUID,
        payload: AddStep,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> TaskChecklist:
        return service.add(user.principal, workspace_id, work_id, payload)

    @router.patch("/{step_id}")
    def rename(
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: RenameStep,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> TaskChecklist:
        return service.rename(user.principal, workspace_id, work_id, step_id, payload)

    @router.post("/{step_id}/check")
    def check(
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: CheckStep,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> TaskChecklist:
        return service.check(user.principal, workspace_id, work_id, step_id, payload)

    @router.post("/{step_id}/delete")
    def delete(
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: DeleteStep,
        user: Annotated[AccessIdentity, Depends(write_identity)],
    ) -> TaskChecklist:
        return service.delete(user.principal, workspace_id, work_id, step_id, payload)

    return router

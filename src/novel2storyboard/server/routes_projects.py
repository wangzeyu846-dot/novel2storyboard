"""固定的作品 HTTP 操作；文件读取留 Electron，后端仅接受正文和不透明 ID。"""

from fastapi import APIRouter

from novel2storyboard.server.dto import DTO
from novel2storyboard.server.models import (
    AdaptationParameters,
    CreateProjectInput,
    ImportPreview,
    ProjectSummary,
    RemovalResult,
)
from novel2storyboard.server.projects import ProjectService


class PreviewInput(DTO):
    text: str
    display_name: str | None = None


def project_routes(service: ProjectService) -> APIRouter:
    router = APIRouter()

    @router.get("/projects/defaults")
    def defaults() -> AdaptationParameters:
        return service.defaults()

    @router.get("/projects")
    def projects() -> list[ProjectSummary]:
        return service.list()

    @router.post("/imports/preview")
    def preview(payload: PreviewInput) -> ImportPreview:
        return service.preview(payload.text, payload.display_name)

    @router.post("/projects", status_code=201)
    def create(payload: CreateProjectInput) -> ProjectSummary:
        return service.create(payload.name, payload.preview_id, payload.parameters)

    @router.get("/projects/{project_id}/parameters")
    def parameters(project_id: str) -> AdaptationParameters:
        return service.parameters(project_id)

    @router.put("/projects/{project_id}/parameters")
    def update(project_id: str, payload: AdaptationParameters) -> AdaptationParameters:
        return service.update_parameters(project_id, payload)

    @router.delete("/projects/{project_id}")
    def remove(project_id: str) -> RemovalResult:
        return service.remove(project_id)

    return router

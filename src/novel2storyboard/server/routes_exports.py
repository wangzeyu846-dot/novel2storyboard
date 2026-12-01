"""导出只接受固定选择及版本，不接受页面或 HTTP 指定保存位置。"""

from fastapi import APIRouter, Request

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_models import (
    ExportPreview,
    ExportRequest,
    ExportSelection,
    PreparedExport,
)
from novel2storyboard.server.export_service import ExportService


def export_routes(service: ExportService) -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}/exports")

    def reject_query(request: Request) -> None:
        if request.query_params:
            raise ServiceError(422, "invalid_parameter", "request", "导出接口不接受查询参数。")

    @router.post("/preview")
    def preview(project_id: str, payload: ExportSelection, request: Request) -> ExportPreview:
        reject_query(request)
        return service.preview(project_id, payload)

    @router.post("/prepare")
    def prepare(project_id: str, payload: ExportRequest, request: Request) -> PreparedExport:
        reject_query(request)
        return service.prepare(project_id, payload)

    return router

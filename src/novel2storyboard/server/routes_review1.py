"""审核点 1 的两个固定写入口；不创建任务、不接收文件路径或模型密钥。"""

from typing import Annotated

from fastapi import APIRouter, Body

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import ProjectOverview
from novel2storyboard.server.read_models import Review1Snapshot
from novel2storyboard.server.review1_models import Review1Change
from novel2storyboard.server.review1_service import Review1Service


def review1_routes(service: Review1Service) -> APIRouter:
    router = APIRouter()

    @router.post("/projects/{project_id}/review1/edit")
    def edit_review1(project_id: str, change: Review1Change) -> Review1Snapshot:
        return service.edit(project_id, change)

    @router.post("/projects/{project_id}/review1/approve")
    def approve_review1(
        project_id: str, payload: Annotated[object, Body()] = None
    ) -> ProjectOverview:
        if payload is not None:
            raise ServiceError(422, "invalid_parameter", "request", "确认审核不接受额外业务参数。")
        return service.approve(project_id)

    return router

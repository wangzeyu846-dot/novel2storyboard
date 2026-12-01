"""分镜审核四个固定入口，只接受合同参数，不创建生成任务。"""

from typing import Annotated

from fastapi import APIRouter, Body

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.read_models import EpisodeSnapshot
from novel2storyboard.server.review2_models import ShotEditValues
from novel2storyboard.server.review2_service import Review2Service


def review2_routes(service: Review2Service) -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}/episodes/{episode_id}")

    @router.post("/shots/{shot_id}/edit")
    def edit_review2(
        project_id: str, episode_id: str, shot_id: str, values: ShotEditValues
    ) -> EpisodeSnapshot:
        return service.edit(project_id, episode_id, shot_id, values)

    def no_payload(payload: object) -> None:
        if payload is not None:
            raise ServiceError(422, "invalid_parameter", "request", "此操作不接受额外业务参数。")

    @router.post("/shots/{shot_id}/handled")
    def handle_review2(
        project_id: str, episode_id: str, shot_id: str, payload: Annotated[object, Body()] = None
    ) -> EpisodeSnapshot:
        no_payload(payload)
        return service.handle(project_id, episode_id, shot_id)

    @router.post("/shots/{shot_id}/delete")
    def delete_review2(
        project_id: str, episode_id: str, shot_id: str, payload: Annotated[object, Body()] = None
    ) -> EpisodeSnapshot:
        no_payload(payload)
        return service.delete(project_id, episode_id, shot_id)

    @router.post("/approve")
    def approve_review2(
        project_id: str, episode_id: str, payload: Annotated[object, Body()] = None
    ) -> EpisodeSnapshot:
        no_payload(payload)
        return service.approve(project_id, episode_id)

    return router

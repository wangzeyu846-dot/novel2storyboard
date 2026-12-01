"""只注册六项读取，不提前开放审核修改或确认。"""

from fastapi import APIRouter

from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.snapshots import SnapshotService


def snapshot_routes(service: SnapshotService) -> APIRouter:
    router = APIRouter()

    @router.get("/projects/{project_id}/overview")
    def overview(project_id: str):
        return service.overview(project_id)

    @router.get("/projects/{project_id}/source")
    def source(project_id: str):
        return service.source(project_id)

    @router.get("/projects/{project_id}/review1")
    def review1(project_id: str):
        return service.review1(project_id)

    @router.get("/projects/{project_id}/episodes/{episode_id}")
    def episode(project_id: str, episode_id: str):
        return service.episode(project_id, episode_id)

    @router.get("/projects/{project_id}/episodes/{episode_id}/script")
    def script(project_id: str, episode_id: str):
        return service.script(project_id, episode_id)

    @router.get("/examples/webnovel")
    def example():
        return service.overview(EXAMPLE_ID)

    return router

"""任务只接受已登记报价；SSE 不接收令牌或任意文件路径。"""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import Field

from novel2storyboard.server.artifacts import keep
from novel2storyboard.server.dto import DTO
from novel2storyboard.server.events import stream_events
from novel2storyboard.server.jobs import JobManager
from novel2storyboard.server.models import JobSnapshot, KeepResult


class StartInput(DTO):
    quote_id: str = Field(min_length=1, max_length=200)
    request_id: str = Field(min_length=1, max_length=200)
    force: bool = Field(strict=True)


class KeepInput(DTO):
    key: str


def job_routes(manager: JobManager) -> APIRouter:
    router = APIRouter()

    @router.post("/projects/{project_id}/artifacts/keep")
    def keep_artifact(project_id: str, payload: KeepInput) -> KeepResult:
        return keep(manager.quotes.projects, project_id, payload.key)

    @router.post("/projects/{project_id}/jobs")
    def start(project_id: str, payload: StartInput) -> JobSnapshot:
        return manager.start(project_id, payload.quote_id, payload.request_id, payload.force)

    @router.post("/projects/{project_id}/jobs/resolve")
    def resolve(project_id: str, payload: StartInput) -> JobSnapshot:
        return manager.resolve(project_id, payload.quote_id, payload.request_id, payload.force)

    @router.get("/jobs/{job_id}")
    def snapshot(job_id: str) -> JobSnapshot:
        return manager.snapshot(job_id)

    @router.post("/jobs/{job_id}/cancel")
    def cancel(job_id: str) -> JobSnapshot:
        return manager.cancel(job_id)

    @router.get("/jobs/{job_id}/events")
    def events(job_id: str, after_seq: Annotated[int, Query(alias="afterSeq", ge=0)] = 0):
        manager.snapshot(job_id)  # 在响应开始之前返回未知任务的 404。
        return StreamingResponse(
            stream_events(manager.store, job_id, after_seq),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router

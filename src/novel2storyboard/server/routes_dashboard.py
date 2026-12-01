"""两个固定的只读统计入口，输入只接受明确的查看范围。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast, get_args

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from novel2storyboard.server.dashboard_contracts import (
    DashboardRange,
    DashboardResponse,
    DashboardScope,
    EvaluationDashboard,
)
from novel2storyboard.server.dashboard_dto import evaluation_dashboard, project_dashboard
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.project_index import validate_id

if TYPE_CHECKING:
    from novel2storyboard.server.dashboard_evaluation import DashboardEvaluationService
    from novel2storyboard.server.dashboard_service import DashboardService


def _invalid(where: str, message: str) -> ServiceError:
    return ServiceError(422, "invalid_parameter", where, message)


def _project_query(request: Request) -> tuple[DashboardScope, str | None, DashboardRange]:
    # 三个短字段即使逐字节转义也不会超过固定上限。
    raw_query = request.scope["query_string"]
    if len(raw_query) > 256:
        raise _invalid("request", "看板查询参数无效。")
    values: dict[str, str] = {}
    items = request.query_params.multi_items()
    if len(items) != raw_query.count(b"&") + bool(raw_query):
        raise _invalid("request", "看板查询参数无效。")
    for key, value in items:
        if key not in ("scope", "projectId", "range") or key in values:
            raise _invalid("request", "看板包含不支持或重复的查询参数。")
        values[key] = value

    scope = values.get("scope")
    if scope not in get_args(DashboardScope):
        raise _invalid("scope", "请选择单部作品或全部作品。")
    period = values.get("range", "all")
    if period not in get_args(DashboardRange):
        raise _invalid("range", "请选择全部时间或最近 7 天。")
    project_id = values.get("projectId")
    if scope == "all" and project_id is not None:
        raise _invalid("projectId", "查看全部作品时不能指定单部作品。")
    if scope == "project":
        if project_id is None:
            raise _invalid("projectId", "请选择要查看的作品。")
        if project_id != EXAMPLE_ID:
            try:
                validate_id(project_id)
            except ServiceError:
                raise _invalid("projectId", "作品编号格式不正确。") from None
    return cast(DashboardScope, scope), project_id, cast(DashboardRange, period)


async def _reject_body(request: Request) -> None:
    # 按块拒绝非空请求正文，避免无用的正文被整个读入内存。
    async for chunk in request.stream():
        if chunk:
            raise _invalid("request", "看板接口不接受请求正文。")


def dashboard_routes(
    projects: DashboardService | None, evaluation: DashboardEvaluationService
) -> APIRouter:
    router = APIRouter()

    @router.get("/dashboard", response_model=DashboardResponse)
    async def dashboard(request: Request) -> DashboardResponse:
        scope, project_id, period = _project_query(request)
        await _reject_body(request)
        if projects is None:
            raise ServiceError(503, "dashboard_unavailable", "request", "作品看板暂不可用。")

        def read() -> DashboardResponse:
            report = (
                projects.project(cast(str, project_id), period=period)
                if scope == "project"
                else projects.all(period=period)
            )
            return project_dashboard(report, period)

        return await run_in_threadpool(read)

    @router.get("/dashboard/evaluation", response_model=EvaluationDashboard)
    async def dashboard_evaluation(request: Request) -> EvaluationDashboard:
        if request.scope["query_string"]:
            raise _invalid("request", "评测数据接口不接受查询参数。")
        await _reject_body(request)

        def read() -> EvaluationDashboard:
            return evaluation_dashboard(evaluation.read())

        return await run_in_threadpool(read)

    return router

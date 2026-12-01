"""唯一报告入口无路径参数，不提供引用文件预览或下载能力。"""

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.report_models import EvaluationReport
from novel2storyboard.server.report_service import ReportService


def report_routes(service: ReportService) -> APIRouter:
    router = APIRouter()

    @router.get("/eval/report")
    async def report(request: Request) -> EvaluationReport:
        if request.query_params:
            raise ServiceError(422, "invalid_parameter", "request", "报告接口不接受查询参数。")
        # GET 无业务正文；逐块拒绝，不能为检查额外路径先累积任意大小的请求。
        async for chunk in request.stream():
            if chunk:
                raise ServiceError(422, "invalid_parameter", "request", "报告接口不接受请求正文。")
        return await run_in_threadpool(service.read)

    return router

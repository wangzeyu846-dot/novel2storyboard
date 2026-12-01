"""固定报价入口；运行请求由后续任务接口接入，不在此调用模型。"""

from typing import Annotated

from fastapi import APIRouter, Body

from novel2storyboard.server.models import CostQuote, QuoteRequest
from novel2storyboard.server.quotes import QuoteService


def quote_routes(service: QuoteService) -> APIRouter:
    router = APIRouter()

    @router.post("/projects/{project_id}/estimate")
    def estimate(project_id: str, request: Annotated[QuoteRequest, Body()]) -> CostQuote:
        return service.estimate(project_id, request)

    return router

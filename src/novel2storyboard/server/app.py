"""本地服务固定入口，业务逻辑继续留在 Python 核心。"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from novel2storyboard.pipeline.config import PipelineConfig
    from novel2storyboard.pipeline.llm import LLMClient

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from novel2storyboard.server.auth import install_auth


def create_app(
    token: str,
    *,
    app_data_dir: Path | None = None,
    default_config_path: Path | None = None,
    available_keys: frozenset[str] = frozenset(),
    client_factory: Callable[[PipelineConfig], LLMClient] | None = None,
    example_dir: Path | None = None,
    eval_report_path: Path | None = None,
    evaluation_resource_root: Path | None = None,
) -> FastAPI:
    # FastAPI 0.165 内置 OpenTelemetry，默认不导出；显式关闭自动配置，避免
    # FASTAPI_OTEL_AUTO_CONFIGURE / OTEL_* 环境变量让本地服务尝试向外发送数据，
    # 或因缺少导出组件产生启动错误。
    app = FastAPI(
        title="镜书本地服务",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        telemetry={"auto_configure": False},
    )
    install_auth(app, token)
    from novel2storyboard.server.dashboard_evaluation import DashboardEvaluationService
    from novel2storyboard.server.project_http import install_project_errors
    from novel2storyboard.server.report_service import ReportService
    from novel2storyboard.server.routes_dashboard import dashboard_routes
    from novel2storyboard.server.routes_report import report_routes

    # 报告只在请求时读取；没有作品目录或报告资源时，健康服务仍然可用。
    install_project_errors(app)
    app.state.report = ReportService(eval_report_path)
    app.include_router(report_routes(app.state.report))
    dashboard = None
    # 未注入应用目录时保留 M0 健康服务，避免写入隐式用户目录或开发仓库。
    if app_data_dir is not None:
        if default_config_path is None:
            raise RuntimeError("缺少公开默认配置路径。")
        from novel2storyboard.server.client import make_server_client
        from novel2storyboard.server.dashboard_service import DashboardService
        from novel2storyboard.server.export_service import ExportService
        from novel2storyboard.server.jobs import JobManager
        from novel2storyboard.server.projects import ProjectService
        from novel2storyboard.server.quote_context import ALLOWED_KEY_NAMES
        from novel2storyboard.server.quotes import QuoteService
        from novel2storyboard.server.review1_service import Review1Service
        from novel2storyboard.server.routes_exports import export_routes
        from novel2storyboard.server.routes_jobs import job_routes
        from novel2storyboard.server.routes_projects import project_routes
        from novel2storyboard.server.routes_quotes import quote_routes
        from novel2storyboard.server.routes_review1 import review1_routes
        from novel2storyboard.server.routes_snapshots import snapshot_routes
        from novel2storyboard.server.snapshots import SnapshotService

        example = None
        if example_dir is not None:
            from novel2storyboard.server.examples import ExampleProject

            example = ExampleProject(example_dir)
        service = ProjectService(app_data_dir, default_config_path, example=example)
        dashboard = DashboardService(service)
        app.state.projects = service
        app.include_router(project_routes(service))
        app.state.exports = ExportService(service)
        app.include_router(export_routes(app.state.exports))
        quotes = QuoteService(service, available_keys=available_keys)
        app.state.quotes = quotes
        app.include_router(quote_routes(quotes))
        key_snapshot = {name: os.environ[name] for name in ALLOWED_KEY_NAMES if name in os.environ}
        factory = client_factory or (lambda config: make_server_client(config, key_snapshot))
        app.state.jobs = JobManager(quotes, client_factory=factory)
        app.include_router(job_routes(app.state.jobs))
        app.state.snapshots = SnapshotService(service, app.state.jobs)
        app.include_router(snapshot_routes(app.state.snapshots))
        app.state.review1 = Review1Service(service, app.state.snapshots)
        app.include_router(review1_routes(app.state.review1))
        from novel2storyboard.server.review2_service import Review2Service
        from novel2storyboard.server.routes_review2 import review2_routes

        app.state.review2 = Review2Service(service, app.state.snapshots)
        app.include_router(review2_routes(app.state.review2))

    app.include_router(
        dashboard_routes(dashboard, DashboardEvaluationService(evaluation_resource_root))
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        message = (
            "未找到请求的本地服务接口。" if error.status_code == 404 else "本地服务不支持此请求。"
        )
        return JSONResponse(
            status_code=error.status_code,
            headers=error.headers,
            content={"issues": [{"code": "http_error", "where": "request", "message": message}]},
        )

    return app

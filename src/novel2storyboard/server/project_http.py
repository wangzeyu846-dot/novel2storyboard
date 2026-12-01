"""作品接口的错误边界；与 M0 健康检查隔离，延后加载流水线依赖。"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from novel2storyboard.pipeline.config import ConfigError
from novel2storyboard.pipeline.store import ArtifactError
from novel2storyboard.server.errors import ServiceError, issues_from_details


def install_project_errors(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(request: Request, error: ServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={
                "issues": [issue.model_dump(mode="json") for issue in error.issues],
            },
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        details = error.errors()
        issues = issues_from_details(details)
        if getattr(request.scope.get("route"), "name", None) == "edit_review2":
            try:
                issues = await run_in_threadpool(
                    app.state.review2.invalid_request,
                    request.path_params["project_id"],
                    request.path_params["episode_id"],
                    request.path_params["shot_id"],
                    details,
                )
            except ServiceError as refused:
                return await service_error(request, refused)
        if getattr(request.scope.get("route"), "name", None) == "edit_review1":
            from novel2storyboard.server.review1_errors import request_target

            for issue, detail in zip(issues, details):
                parts = detail["loc"]
                field = None
                if detail["type"] != "extra_forbidden":
                    if "values" in parts and len(parts) > parts.index("values") + 1:
                        field = parts[parts.index("values") + 1]
                    elif parts[-1:] in (("decision",), ("mergedInto",), ("reason",)):
                        field = parts[-1]
                issue.target = request_target(error.body, field=field)
        return JSONResponse(
            status_code=422,
            content={
                "issues": [issue.model_dump(mode="json") for issue in issues],
            },
        )

    async def storage_error(request: Request, error: Exception) -> JSONResponse:
        # 请求已通过 FastAPI 校验；此处的路径、原始输入及底层异常均不能返回页面。
        return JSONResponse(
            status_code=500,
            content={
                "issues": [
                    {
                        "code": "storage_error",
                        "where": "projectId",
                        "message": "无法读写作品数据，请检查数据、可用空间及文件权限后重试。",
                    }
                ]
            },
        )

    for error_type in (OSError, ArtifactError, ConfigError, ValueError, ValidationError):
        app.add_exception_handler(error_type, storage_error)

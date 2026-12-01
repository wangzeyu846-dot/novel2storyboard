"""所有本地 HTTP 请求共用本次启动的认证令牌。"""

import secrets
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse


def install_auth(app: FastAPI, token: str) -> None:
    if not token.strip():
        raise ValueError("缺少本地服务启动令牌")
    expected = token.encode("utf-8")

    @app.middleware("http")
    async def authenticate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        scheme, _, supplied = request.headers.get("Authorization", "").partition(" ")
        # 使用恒定时间比较；认证只读取请求头，避免令牌随 URL 进入日志或历史。
        valid = secrets.compare_digest(supplied.encode("utf-8"), expected)
        if scheme.lower() != "bearer" or not valid:
            return JSONResponse(
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
                content={
                    "issues": [
                        {
                            "code": "unauthorized",
                            "where": "Authorization",
                            "message": "本地服务认证失败，请重新打开应用。",
                        }
                    ]
                },
            )
        return await call_next(request)

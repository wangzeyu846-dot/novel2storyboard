"""持有回环套接字，并在实际监听完成后通知桌面主进程。"""

import json
import os
import socket
import sys
from contextlib import nullcontext
from pathlib import Path

import uvicorn

from novel2storyboard.server.app import create_app
from novel2storyboard.server.parent import parent_pipe_guard


class ReadyServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        # 应用 lifespan 早于端口监听完成，不能在 lifespan 中提前报告就绪。
        if self.started and not self.should_exit and sockets:
            port = sockets[0].getsockname()[1]
            print(json.dumps({"event": "ready", "port": port}), flush=True)


def run_server(
    token: str, *, watch_stdin: bool = False, evaluation_resource_root: Path | None = None
) -> None:
    # 只有启动方显式注入两条受信路径才启用作品服务；不读取 .env。
    data_dir = os.environ.get("JINGSHU_APP_DATA_DIR")
    public_config = os.environ.get("JINGSHU_DEFAULT_CONFIG")
    example_dir = os.environ.get("JINGSHU_EXAMPLE_DIR")
    report_path = os.environ.get("JINGSHU_EVAL_REPORT_PATH")
    if bool(data_dir) != bool(public_config):
        raise RuntimeError("作品服务缺少应用目录或公开配置路径。")
    try:
        app = create_app(
            token,
            app_data_dir=Path(data_dir) if data_dir else None,
            default_config_path=Path(public_config) if public_config else None,
            example_dir=Path(example_dir) if example_dir else None,
            eval_report_path=Path(report_path) if report_path else None,
            evaluation_resource_root=evaluation_resource_root,
            available_keys=frozenset(
                name
                for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY")
                if os.environ.get(name, "").strip()
            ),
        )
    except Exception as exc:
        # 启动时尚未进入 HTTP 错误边界，损坏配置中的路径也不能流入 stderr。
        raise RuntimeError("无法初始化本地作品服务。") from exc
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=0,
        loop="asyncio",
        http="h11",
        ws="none",
        log_config=None,
        log_level="warning",
        access_log=False,
        server_header=False,
        proxy_headers=False,
        timeout_graceful_shutdown=2,
    )
    server = ReadyServer(config)

    def request_exit() -> None:
        server.should_exit = True

    guard = parent_pipe_guard(request_exit, sys.stdin.fileno()) if watch_stdin else nullcontext()
    with guard, socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        # 同一个套接字从端口分配持有到服务退出，避免先探测再重绑定的竞态。
        listener.bind(("127.0.0.1", 0))
        server.run(sockets=[listener])

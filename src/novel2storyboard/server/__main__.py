"""桌面子进程入口，仅从注入环境读取启动令牌。"""

import argparse
import os
import sys
from pathlib import Path

from novel2storyboard.server.diagnostics import configure_logging
from novel2storyboard.server.runtime import run_server


def main() -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description="启动镜书本地服务。")
    parser.add_argument("--watch-stdin", action="store_true", help="控制管道关闭后自动退出。")
    parser.add_argument("--evaluation-resource-root", type=Path, help="评测摘要的固定资源目录。")
    args = parser.parse_args()
    token = os.environ.get("JINGSHU_SERVER_TOKEN", "")
    if not token.strip():
        print("缺少本地服务启动令牌，无法启动。", file=sys.stderr)
        return 2
    try:
        if args.evaluation_resource_root is None:
            run_server(token, watch_stdin=args.watch_stdin)
        else:
            run_server(
                token,
                watch_stdin=args.watch_stdin,
                evaluation_resource_root=args.evaluation_resource_root,
            )
    except Exception:  # noqa: BLE001 — 入口统一转换启动异常，避免输出配置。
        # 入口只给安全的中文提示，异常对象可能携带配置或请求信息。
        print("无法启动本地服务，请重新打开应用。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

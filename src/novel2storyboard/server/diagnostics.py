"""桌面诊断协议仅输出已知错误类别，不格式化第三方消息、参数或异常。"""

import logging
import sys
from typing import Literal

Code = Literal["runtime_failed", "model_failed", "job_failed"]


def report(code: Code) -> None:
    if code not in {"model_failed", "runtime_failed", "job_failed"}:
        return
    try:
        print(f"JINGSHU_DIAG {code}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        # 主进程关闭管道或日志不可写时，不改变任务已经取得的结果。
        pass


class DiagnosticHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        # Uvicorn 可能附带完整 traceback，模型库也可能附带请求正文。
        report("runtime_failed")


def configure_logging() -> None:
    """只在独立桌面服务入口调用，命令行和评测继续使用自己的日志配置。"""
    logging.basicConfig(handlers=[DiagnosticHandler()], level=logging.WARNING, force=True)
    logging.captureWarnings(True)

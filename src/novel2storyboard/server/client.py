"""桌面模型入口只接收允许的启动环境快照，不读取 .env。"""

import os
from collections.abc import Mapping

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMError, LLMResponse, Messages, OpenAICompatClient
from novel2storyboard.server.diagnostics import report
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.quote_context import ALLOWED_KEY_NAMES


class ServerClient:
    def __init__(self, config: PipelineConfig, env: Mapping[str, str]):
        self.config = config
        self.env = {name: env[name] for name in ALLOWED_KEY_NAMES if env.get(name, "").strip()}
        self.inner = OpenAICompatClient(config, self.env)

    def complete(self, node: str, messages: Messages) -> LLMResponse:
        if self.config.model_for(node).api_key_env not in self.env:
            raise ServiceError(
                409, "missing_key", "settings", "请先在设置中填写所需模型服务的密钥，再确认运行。"
            )
        try:
            return self.inner.complete(node, messages)
        except Exception:  # noqa: BLE001 — 所有供应商异常统一转换后再交给核心。
            # 核心会把 LLMError 的文字写进运行状态，所以须在进入核心之前转换。
            report("model_failed")
            raise LLMError("模型服务调用失败，请检查服务与密钥后重试。") from None


def make_server_client(
    config: PipelineConfig, env: Mapping[str, str] | None = None
) -> ServerClient:
    return ServerClient(config, os.environ if env is None else env)

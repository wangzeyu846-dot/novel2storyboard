"""模型调用的统一入口。

所有节点都通过 LLMClient 接口调用模型，节点代码不直接接触具体的调用库，所以：
换模型只改配置；测试可以用不联网的 FakeLLM；用量和费用在一个地方统计。
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from novel2storyboard.observations.network import observe_call, request_sent
from novel2storyboard.pipeline.config import ConfigError, ModelSpec, PipelineConfig

Messages = list[dict[str, str]]


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    seconds: float
    truncated: bool = False  # 输出达到了最大长度，被截断了
    usage_available: bool = True
    execution_mode: Literal["real", "simulated", "unknown"] = "unknown"


class LLMError(Exception):
    """模型调用失败（网络问题重试用尽，或接口拒绝了请求）。信息为中文。"""


class LLMClient(Protocol):
    def complete(self, node: str, messages: Messages) -> LLMResponse: ...


def cost_of(response: LLMResponse, spec: ModelSpec) -> float:
    """这次调用的费用（元）。"""
    return (
        response.input_tokens * spec.input_price + response.output_tokens * spec.output_price
    ) / 1_000_000


class FakeLLM:
    """不联网的假模型：按节点名依次返回预先写好的内容。所有自动化测试都用它。"""

    execution_mode = "simulated"

    def __init__(self, replies: dict[str, list[str | Exception]]):
        self._replies = {node: list(items) for node, items in replies.items()}
        self.calls: list[tuple[str, Messages]] = []

    @observe_call
    def complete(self, node: str, messages: Messages) -> LLMResponse:
        request_sent()
        self.calls.append((node, [dict(m) for m in messages]))
        queue = self._replies.get(node, [])
        assert queue, f"FakeLLM：节点 {node} 没有更多预设回复了（第 {len(self.calls)} 次调用）"
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        input_tokens = sum(len(m["content"]) for m in messages)
        return LLMResponse(reply, input_tokens, len(reply), "fake", 0.0, execution_mode="simulated")


def _default_client(base_url: str, api_key: str) -> Any:
    import openai

    # 重试由我们自己控制（要和“内容不合格的重试”分开计数），所以关掉库自带的重试
    return openai.OpenAI(base_url=base_url, api_key=api_key, max_retries=0)


def _default_retryable() -> tuple[type[Exception], ...]:
    import openai

    # 超时属于连接错误的子类；限流和服务端 5xx 过一会儿可能恢复
    return (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)


class OpenAICompatClient:
    """调用 OpenAI 兼容接口的模型（DeepSeek、通义千问等国内主流模型都提供这种接口）。"""

    execution_mode = "real"

    def __init__(
        self,
        config: PipelineConfig,
        env: Mapping[str, str],
        *,
        make_client: Callable[[str, str], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        retryable: tuple[type[Exception], ...] | None = None,
    ):
        self._config = config
        self._env = env
        self._make_client = make_client or _default_client
        self._sleep = sleep
        self._retryable = retryable if retryable is not None else _default_retryable()

    @observe_call
    def complete(self, node: str, messages: Messages) -> LLMResponse:
        settings = self._config.nodes[node]
        spec = self._config.model_for(node)
        api_key = self._env.get(spec.api_key_env)
        if not api_key:
            raise ConfigError(
                f"没有找到模型密钥：请在项目根目录的 .env 文件里设置 {spec.api_key_env}"
            )
        client = self._make_client(spec.base_url, api_key)
        request: dict[str, Any] = {
            "model": spec.name,
            "messages": messages,
            "temperature": settings.temperature,
            "max_tokens": settings.max_output_tokens,
        }
        if spec.json_mode:
            request["response_format"] = {"type": "json_object"}
        if spec.thinking != "omit":
            # 两家都是扩展参数，openai 库要通过 extra_body 才能发出去
            on = spec.thinking == "on"
            if spec.thinking_param == "enable_thinking":
                request["extra_body"] = {"enable_thinking": on}
            else:
                request["extra_body"] = {"thinking": {"type": "enabled" if on else "disabled"}}

        max_retries = self._config.max_network_retries
        for attempt in range(max_retries + 1):
            started = time.monotonic()
            try:
                create = client.chat.completions.create
                request_sent()
                raw = create(**request)
            except self._retryable as exc:
                if attempt == max_retries:
                    raise LLMError(
                        f"调用模型 {spec.name} 失败，已重试 {max_retries} 次仍不成功：{exc}"
                    ) from exc
                self._sleep(2**attempt)
            except Exception as exc:  # 认证失败、参数错误等，重试没有意义
                raise LLMError(f"调用模型 {spec.name} 被拒绝：{exc}") from exc
            else:
                choice = raw.choices[0]
                usage = getattr(raw, "usage", None)  # 个别服务商不返回用量
                raw_input = getattr(usage, "prompt_tokens", None)
                raw_output = getattr(usage, "completion_tokens", None)
                return LLMResponse(
                    text=choice.message.content or "",
                    input_tokens=raw_input or 0,
                    output_tokens=raw_output or 0,
                    model=spec.name,
                    seconds=time.monotonic() - started,
                    truncated=getattr(choice, "finish_reason", None) == "length",
                    usage_available=all(
                        type(value) is int and value >= 0 for value in (raw_input, raw_output)
                    ),
                    execution_mode="real",
                )
        raise AssertionError("不会执行到这里")

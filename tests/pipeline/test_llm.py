from pathlib import Path
from types import SimpleNamespace

import pytest

from novel2storyboard.pipeline.config import ConfigError, load_config
from novel2storyboard.pipeline.llm import (
    FakeLLM,
    LLMError,
    LLMResponse,
    OpenAICompatClient,
    cost_of,
)

CONFIG = load_config(Path(__file__).parents[2] / "n2s.example.toml")
MESSAGES = [{"role": "user", "content": "你好"}]


class Flaky(Exception):
    pass


class StubClient:
    """假的 openai 客户端：按预设依次抛异常或返回结果。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        usage = SimpleNamespace(prompt_tokens=11, completion_tokens=7)
        message = SimpleNamespace(content=outcome)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def make(outcomes, env=None):
    stub = StubClient(outcomes)
    sleeps = []
    client = OpenAICompatClient(
        CONFIG,
        {"DEEPSEEK_API_KEY": "sk-test-secret"} if env is None else env,
        make_client=lambda base_url, api_key: stub,
        sleep=sleeps.append,
        retryable=(Flaky,),
    )
    return client, stub, sleeps


def test_fake_llm_replays_in_order_and_records_calls():
    llm = FakeLLM({"n1": ["第一次", "第二次"]})
    assert llm.complete("n1", MESSAGES).text == "第一次"
    assert llm.complete("n1", MESSAGES).text == "第二次"
    assert [node for node, _ in llm.calls] == ["n1", "n1"]
    with pytest.raises(AssertionError):
        llm.complete("n1", MESSAGES)


def test_fake_llm_raises_scripted_exception():
    llm = FakeLLM({"n3": [LLMError("网络不通")]})
    with pytest.raises(LLMError):
        llm.complete("n3", MESSAGES)
    assert len(llm.calls) == 1


def test_cost_of():
    response = LLMResponse("x", 1_000_000, 1_000_000, "deepseek-flash", 0.0)
    assert cost_of(response, CONFIG.models["flash"]) == 10.0


def test_client_sends_node_settings_and_reads_usage():
    client, stub, _ = make(['{"ok": true}'])
    response = client.complete("n1", MESSAGES)
    assert response.text == '{"ok": true}'
    assert (response.input_tokens, response.output_tokens) == (11, 7)
    assert response.model == "deepseek-v4-pro"
    request = stub.requests[0]
    assert request["model"] == "deepseek-v4-pro"
    assert request["messages"] == MESSAGES
    assert request["temperature"] == CONFIG.nodes["n1"].temperature


def test_client_retries_then_succeeds():
    client, stub, sleeps = make([Flaky(), Flaky(), "好了"])
    assert client.complete("n5", MESSAGES).text == "好了"
    assert sleeps == [1, 2]
    assert len(stub.requests) == 3


def test_client_gives_up_with_chinese_error():
    client, stub, sleeps = make([Flaky()] * 4)
    with pytest.raises(LLMError, match="重试"):
        client.complete("n5", MESSAGES)
    assert len(stub.requests) == 4  # 1 次 + 重试 3 次
    assert sleeps == [1, 2, 4]


def test_non_retryable_error_is_not_retried():
    client, stub, _ = make([ValueError("参数不对")])
    with pytest.raises(LLMError):
        client.complete("n5", MESSAGES)
    assert len(stub.requests) == 1


def test_missing_api_key_names_the_env_var_without_leaking():
    client, _, _ = make(["x"], env={"OTHER": "sk-test-secret"})
    with pytest.raises(ConfigError) as exc_info:
        client.complete("n1", MESSAGES)
    assert "DEEPSEEK_API_KEY" in str(exc_info.value)
    assert "sk-test-secret" not in str(exc_info.value)


def test_truncated_output_and_missing_usage_are_handled():
    class Stub(StubClient):
        def _create(self, **kwargs):
            message = SimpleNamespace(content='{"a": ')
            return SimpleNamespace(
                choices=[SimpleNamespace(message=message, finish_reason="length")], usage=None
            )

    stub = Stub([])
    client = OpenAICompatClient(
        CONFIG, {"DEEPSEEK_API_KEY": "sk-x"}, make_client=lambda *_: stub, sleep=lambda _: None
    )
    response = client.complete("n1", MESSAGES)
    assert response.truncated is True
    assert (response.input_tokens, response.output_tokens) == (0, 0)


def _client_with_thinking(value: str | None):
    """按给定的思考模式设置构造客户端；value 为 None 表示配置里不写这一项。"""
    models = {
        key: spec.model_copy(update={} if value is None else {"thinking": value})
        for key, spec in CONFIG.models.items()
    }
    config = CONFIG.model_copy(update={"models": models})
    stub = StubClient(["{}"])
    client = OpenAICompatClient(
        config, {"DEEPSEEK_API_KEY": "sk-x"}, make_client=lambda *_: stub, sleep=lambda _: None
    )
    return client, stub


def test_example_config_disables_thinking_explicitly():
    # DeepSeek 新模型默认开启深度思考；不明确关掉，输出量和费用会远超估算（ADR-012）
    client, stub, _ = make(["{}"])
    client.complete("n5", MESSAGES)
    assert stub.requests[0]["extra_body"] == {"thinking": {"type": "disabled"}}


def test_thinking_can_be_enabled_in_config():
    client, stub = _client_with_thinking("on")
    client.complete("n1", MESSAGES)
    assert stub.requests[0]["extra_body"] == {"thinking": {"type": "enabled"}}


def test_thinking_param_can_be_omitted_for_other_providers():
    client, stub = _client_with_thinking("omit")
    client.complete("n1", MESSAGES)
    assert "extra_body" not in stub.requests[0]


def test_qwen_thinking_uses_enable_thinking():
    client, stub, _ = make(
        ["{}", "{}"], env={"DASHSCOPE_API_KEY": "sk-x", "DEEPSEEK_API_KEY": "sk-y"}
    )
    client.complete("judge_cross", MESSAGES)
    client.complete("judge", MESSAGES)
    assert stub.requests[0]["extra_body"] == {"enable_thinking": False}
    assert stub.requests[1]["extra_body"] == {"thinking": {"type": "disabled"}}

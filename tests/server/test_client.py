"""桌面客户端只使用启动快照，不寻找私有配置或 .env。"""

import pytest

from novel2storyboard.server.client import make_server_client
from novel2storyboard.server.errors import ServiceError


def test_client_filters_env_and_freezes_snapshot(config, monkeypatch):
    captured = {}
    values = {"DEEPSEEK_API_KEY": "虚构值", "UNRELATED_SECRET": "不允许"}
    monkeypatch.setattr(
        "novel2storyboard.server.client.OpenAICompatClient",
        lambda cfg, env: captured.update(env=env) or object(),
    )
    make_server_client(config, values)
    values["DEEPSEEK_API_KEY"] = "改后的值"
    assert captured["env"] == {"DEEPSEEK_API_KEY": "虚构值"}


def test_missing_key_uses_settings_message_and_checks_on_call(config):
    client = make_server_client(config, {})
    with pytest.raises(ServiceError, match="设置") as caught:
        client.complete("n1", [])
    assert ".env" not in str(caught.value)

"""桌面错误输出仅含约定的诊断，不能把调用异常或请求内容写进产物。"""

import logging
import traceback
from unittest.mock import Mock

import pytest

from novel2storyboard.pipeline.llm import LLMError
from novel2storyboard.server.client import make_server_client


def test_model_failure_hides_original_exception_and_emits_fixed_code(config, capsys):
    client = make_server_client(config, {"DEEPSEEK_API_KEY": "虚构测试密钥"})
    inner = Mock()
    inner.complete.side_effect = RuntimeError("供应商原始回复：虚构测试密钥；小说原始片段")
    client.inner = inner
    with pytest.raises(LLMError) as caught:
        client.complete("n1", [{"role": "user", "content": "小说原始片段"}])
    assert str(caught.value) == "模型服务调用失败，请检查服务与密钥后重试。"
    rendered = traceback.format_exception_only(caught.type, caught.value)
    assert "供应商原始回复" not in "".join(rendered)
    assert caught.value.__suppress_context__
    assert capsys.readouterr().err == "JINGSHU_DIAG model_failed\n"


def test_library_log_record_is_never_formatted(capsys):
    from novel2storyboard.server.diagnostics import DiagnosticHandler

    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, "/私有路径", 10, "%s", ("Authorization: 虚构值",), None
    )
    record.getMessage = Mock(side_effect=AssertionError("不能读取第三方请求参数"))
    DiagnosticHandler().handle(record)
    assert capsys.readouterr().err == "JINGSHU_DIAG runtime_failed\n"


def test_diagnostic_write_failure_does_not_replace_model_failure(config, monkeypatch):
    client = make_server_client(config, {"DEEPSEEK_API_KEY": "虚构测试密钥"})
    inner = Mock()
    inner.complete.side_effect = ValueError("供应商返回的文本")
    client.inner = inner
    from novel2storyboard.server import diagnostics

    monkeypatch.setattr(diagnostics.sys, "stderr", Mock(write=Mock(side_effect=OSError())))
    with pytest.raises(LLMError, match="模型服务调用失败"):
        client.complete("n1", [])


def test_desktop_entry_filters_server_and_provider_logs_and_start_failure(tmp_path):
    import subprocess
    import sys

    # 在隔离进程里走真实入口，避免改变 pytest 或命令行的全局日志设置。
    program = """
import logging
from novel2storyboard.server import __main__ as entry

def fail(token, *, watch_stdin):
    try:
        raise ValueError("虚构小说原文与模型回复")
    except ValueError:
        logging.getLogger("uvicorn.error").exception("请求头 Authorization: %s", token)
        logging.getLogger("openai._base_client").warning("密钥与请求：%s", token)
        raise KeyError("虚构供应商异常")

entry.run_server = fail
raise SystemExit(entry.main())
"""
    result = subprocess.run(
        [sys.executable, "-c", program],
        cwd=tmp_path,
        env={"JINGSHU_SERVER_TOKEN": "虚构令牌", "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.splitlines() == [
        "JINGSHU_DIAG runtime_failed",
        "JINGSHU_DIAG runtime_failed",
        "无法启动本地服务，请重新打开应用。",
    ]

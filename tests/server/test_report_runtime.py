"""真实启动配置只接收显式报告环境路径，不从工作目录猜路径。"""

from starlette.testclient import TestClient


def test_runtime_passes_only_explicit_report_path(tmp_path, monkeypatch):
    from novel2storyboard.server import runtime

    explicit = tmp_path / "明确报告.md"
    explicit.write_text("# 明确指定的报告\n\n固定路径正文。", encoding="utf-8")
    (tmp_path / "docs/eval").mkdir(parents=True)
    (tmp_path / "docs/eval/report.md").write_text("# 不得自动发现", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    apps = []

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def bind(self, address):
            assert address == ("127.0.0.1", 0)

    # 只替换最终的套接字/阻塞运行，环境解析和应用接线均使用生产入口。
    with monkeypatch.context() as patch:
        for name in (
            "JINGSHU_APP_DATA_DIR",
            "JINGSHU_DEFAULT_CONFIG",
            "JINGSHU_EXAMPLE_DIR",
            "JINGSHU_EVAL_REPORT_PATH",
            "DEEPSEEK_API_KEY",
            "DASHSCOPE_API_KEY",
        ):
            patch.delenv(name, raising=False)
        patch.setattr(runtime.socket, "socket", lambda *args: Listener())
        patch.setattr(
            runtime.ReadyServer, "run", lambda self, **kwargs: apps.append(self.config.app)
        )
        runtime.run_server("runtime-report-token")
        patch.setenv("JINGSHU_EVAL_REPORT_PATH", str(explicit))
        runtime.run_server("runtime-report-token")

    headers = {"Authorization": "Bearer runtime-report-token"}
    with TestClient(apps[0], headers=headers) as client:
        assert client.get("/eval/report").status_code >= 400
        assert client.get("/health").status_code == 200
    with TestClient(apps[1], headers=headers) as client:
        response = client.get("/eval/report")
        assert response.status_code == 200
        assert response.json()["title"] == "明确指定的报告"

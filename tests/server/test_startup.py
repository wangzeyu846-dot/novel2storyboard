"""用隔离环境和标准库验证真实入口，macOS 与 Linux 共用。"""

import json
import queue
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

TOKEN = "test-only-startup-token"
SECRET = "test-only-provider-secret"


def test_missing_token_refuses_startup_without_loading_dotenv(tmp_path):
    # 仅在临时目录放虚构值，防止桌面入口意外沿用命令行的 dotenv 加载路径。
    (tmp_path / ".env").write_text(f"JINGSHU_SERVER_TOKEN={TOKEN}\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "novel2storyboard.server"],
        cwd=tmp_path,
        env={"PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=False,
    )

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.strip() == "缺少本地服务启动令牌，无法启动。"
    assert TOKEN not in result.stderr


@pytest.mark.parametrize("projects_enabled", [False, True])
def test_real_startup_announces_ready_port_and_keeps_secrets_private(tmp_path, projects_enabled):
    project_environment = (
        {
            "JINGSHU_APP_DATA_DIR": str(tmp_path / "应用数据"),
            "JINGSHU_DEFAULT_CONFIG": str(Path(__file__).parents[2] / "n2s.example.toml"),
        }
        if projects_enabled
        else {}
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "novel2storyboard.server"],
        cwd=tmp_path,
        env={
            "PYTHONIOENCODING": "utf-8",
            "JINGSHU_SERVER_TOKEN": TOKEN,
            "JINGSHU_TEST_SECRET": SECRET,
            **project_environment,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    ready_lines = queue.Queue()
    reader = threading.Thread(
        target=lambda: ready_lines.put(process.stdout.readline()), daemon=True
    )
    reader.start()
    ready_line = ""
    try:
        ready_line = ready_lines.get(timeout=10)
        ready = json.loads(ready_line)
        assert set(ready) == {"event", "port"}
        assert ready["event"] == "ready"
        assert isinstance(ready["port"], int) and 0 < ready["port"] < 65536
        address = f"http://127.0.0.1:{ready['port']}/health"
        # 忽略测试主机的代理设置，只访问本次启动的回环服务。
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(address, headers={"Authorization": f"Bearer {TOKEN}"})
        with opener.open(request, timeout=3) as response:
            assert response.status == 200
            assert json.load(response) == {"status": "ok"}
        if projects_enabled:
            projects = urllib.request.Request(
                f"http://127.0.0.1:{ready['port']}/projects",
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            with opener.open(projects, timeout=3) as response:
                assert json.load(response) == []
        try:
            opener.open(address, timeout=3)
        except urllib.error.HTTPError as error:
            assert error.code == 401
            assert json.load(error)["issues"][0]["code"] == "unauthorized"
            error.close()
        else:
            raise AssertionError("未带令牌的请求不应成功")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=2)
        stdout, stderr = process.communicate(timeout=2)

    assert stdout == ""
    assert stderr == ""
    for private in (TOKEN, SECRET, "JINGSHU_TEST_SECRET", "JINGSHU_SERVER_TOKEN"):
        assert private not in ready_line + stdout + stderr

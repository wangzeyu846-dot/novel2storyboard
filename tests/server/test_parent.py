"""控制管道失去父进程后，真实后端必须退出并释放监听端口。"""

import json
import select
import socket
import subprocess
import sys

import pytest

TOKEN = "test-only-parent-pipe-token"


@pytest.mark.parametrize("close_before_ready", [False, True])
def test_control_pipe_eof_stops_backend(tmp_path, close_before_ready):
    process = subprocess.Popen(
        [sys.executable, "-m", "novel2storyboard.server", "--watch-stdin"],
        cwd=tmp_path,
        env={"PYTHONIOENCODING": "utf-8", "JINGSHU_SERVER_TOKEN": TOKEN},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    ready_line = ""
    try:
        if not close_before_ready:
            readable, _, _ = select.select([process.stdout], [], [], 10)
            assert readable, "后端未在期限内报告就绪"
            ready_line = process.stdout.readline()
            assert json.loads(ready_line)["event"] == "ready"
            assert process.poll() is None
        process.stdin.close()
        process.stdin = None
        stdout, stderr = process.communicate(timeout=8)
        assert process.returncode == 0
        assert stderr == ""
        assert TOKEN not in ready_line + stdout
        # 启动前关管道也可能恰好收到就绪事件，但退出后不应再占用端口。
        for line in (ready_line + stdout).splitlines():
            ready = json.loads(line)
            assert ready["event"] == "ready"
            with socket.socket() as probe:
                probe.settimeout(1)
                assert probe.connect_ex(("127.0.0.1", ready["port"])) != 0
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=3)

"""用真正中断的子进程验证多文件配置恢复，避免只验证正常异常回滚。"""

import os
import subprocess
import sys
from pathlib import Path

from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "n2s.example.toml"


def test_restart_restores_all_files_after_mid_publish_process_exit(tmp_path):
    root = tmp_path / "应用数据"
    service = ProjectService(root, CONFIG)
    preview = service.preview("第一章 雨夜\n有人敲响房门。")
    project = service.create("测试作品", preview.preview_id, AdaptationParameters())
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    script = """
import os
import sys
from pathlib import Path
from novel2storyboard.server import storage
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService
service = ProjectService(Path(sys.argv[1]), Path(sys.argv[2]))
original = storage.atomic_write
def interrupted(path, data):
    if path.name == "project.json":
        os._exit(23)
    original(path, data)
storage.atomic_write = interrupted
service.update_parameters(sys.argv[3], AdaptationParameters(max_cost_per_run=3, style_note="新风格"))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(root), str(CONFIG), project.project_id],
        cwd=tmp_path,
        env={"PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 23 and not result.stderr
    assert list(root.glob(".change-*"))
    recovered = ProjectService(root, CONFIG)
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    assert recovered.parameters(project.project_id) == AdaptationParameters()


def test_concurrent_creation_does_not_lose_index_entries(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    service = ProjectService(tmp_path / "应用数据", CONFIG)
    preview = service.preview("这是一段无章节标题的正文。")
    with ThreadPoolExecutor(max_workers=4) as pool:
        projects = list(
            pool.map(
                lambda i: service.create(
                    f"作品{i}",
                    preview.preview_id,
                    AdaptationParameters(),
                ),
                range(8),
            )
        )
    assert {p.project_id for p in service.list()} == {p.project_id for p in projects}


def test_no_implicit_private_configuration_is_read(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "n2s.toml").write_text("不应被读取的私有配置")
    (tmp_path / ".env").write_text("JINGSHU_TEST_SECRET=not-a-real-secret")
    monkeypatch.setenv("JINGSHU_TEST_SECRET", "not-a-real-secret")
    service = ProjectService(tmp_path / "应用数据", CONFIG)
    assert service.defaults() == AdaptationParameters()
    assert "not-a-real-secret" not in (service.root / "n2s.toml").read_text()
    assert os.environ["JINGSHU_TEST_SECRET"] == "not-a-real-secret"


def test_shelf_poll_and_removal_do_not_produce_partial_list(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    service = ProjectService(tmp_path / "应用数据", CONFIG)
    preview = service.preview("一段测试正文。")
    project = service.create("作品", preview.preview_id, AdaptationParameters())
    started, proceed, removed = Event(), Event(), Event()
    snapshot = service._snapshot

    def delayed_snapshot(project_id):
        started.set()
        assert proceed.wait(2)
        return snapshot(project_id)

    def remove():
        result = service.remove(project.project_id)
        removed.set()
        return result

    monkeypatch.setattr(service, "_snapshot", delayed_snapshot)
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading = pool.submit(service.list)
        assert started.wait(2)
        removing = pool.submit(remove)
        try:
            assert not removed.wait(0.1), "完整列表读取尚未结束，索引不应被中途移除"
        finally:
            proceed.set()
        assert [p.project_id for p in reading.result(timeout=2)] == [project.project_id]
        assert removing.result(timeout=2).removed
    assert service.list() == []

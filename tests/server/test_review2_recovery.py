"""真实中断发布进程，重启按提交标记恢复旧组或保留新组。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from novel2storyboard.server.projects import ProjectService

PUBLIC = Path(__file__).parents[2] / "n2s.example.toml"


@pytest.mark.parametrize(
    "phase", ["second", "before_commit", "after_commit", "commit_cleanup", "rollback_cleanup"]
)
@pytest.mark.parametrize("operation", ["edit", "delete", "approve"])
def test_restart_recovers_review2_group_at_commit_boundary(
    review2_storage_case, review2_publication, storage_bytes, tmp_path, phase, operation
):
    service, _, _, _ = review2_storage_case
    before = storage_bytes(service.root)
    _, changes = review2_publication(review2_storage_case, operation)
    relative = {p.relative_to(service.root): data for p, data in changes.items()}
    payload = tmp_path / "分镜待发布内容.json"
    payload.write_text(json.dumps({str(p): b.decode() for p, b in relative.items()}))
    script = """
import json
import os
import sys
from pathlib import Path
from novel2storyboard.server import storage
root, payload, phase = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
changes = {root / p: data.encode() for p, data in json.loads(payload.read_text()).items()}
second = list(changes)[1]
original = storage.atomic_write
failed = False
def interrupted(path, data):
    global failed
    if (phase == "second" and path == second) or (phase == "before_commit" and path.name == "committed"):
        os._exit(23)
    if phase == "rollback_cleanup" and path == second and not failed:
        failed = True
        raise OSError("模拟发布失败，进入回滚清理")
    original(path, data)
    if phase == "after_commit" and path.name == "committed":
        os._exit(23)
def interrupted_cleanup(journal):
    journal = Path(journal)
    (journal / "committed").unlink(missing_ok=True)
    (journal / "0.old").unlink(missing_ok=True)
    os._exit(23)
if phase in ("commit_cleanup", "rollback_cleanup"):
    storage.shutil.rmtree = interrupted_cleanup
storage.atomic_write = interrupted
storage.write_bundle(root, changes)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(service.root), str(payload), phase],
        cwd=tmp_path,
        env={"PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 23 and not result.stderr
    assert list(service.root.glob(".change-*"))
    ProjectService(service.root, PUBLIC)
    expected = {**before, **relative} if phase in ("after_commit", "commit_cleanup") else before
    assert storage_bytes(service.root) == expected
    assert not list(service.root.glob(".change-*"))
    # 重启恢复可重复执行，不能在下一次启动又回滚已确定的结果。
    ProjectService(service.root, PUBLIC)
    assert storage_bytes(service.root) == expected

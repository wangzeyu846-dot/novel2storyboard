"""真实进程中断前后，重开服务恢复整组审核文件或保留已提交的新组。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.store import BIBLE_DRAFT
from novel2storyboard.server.draft_edits import edit_draft
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.review1_changes import apply_review1_change
from novel2storyboard.server.review1_models import Review1Change

PUBLIC = Path(__file__).parents[2] / "n2s.example.toml"


@pytest.mark.parametrize(
    "phase", ["second", "before_commit", "after_commit", "commit_cleanup", "rollback_cleanup"]
)
@pytest.mark.parametrize("operation", ["confirm", "delete"])
def test_restart_recovers_review1_group_at_commit_boundary(
    review1_storage_case, storage_bytes, source, config, tmp_path, phase, operation
):
    from novel2storyboard.server.review1_store import Review1WriteStore

    service, store = review1_storage_case
    before = storage_bytes(service.root)
    buffer = Review1WriteStore(store)
    if operation == "confirm":
        assert (
            edit_draft(
                buffer,
                BIBLE_DRAFT,
                BibleDraft,
                lambda d: setattr(d.characters[0], "appearance", "中断测试的新外貌"),
            )
            is None
        )
        assert confirm_review1(buffer, source, config).ok
    else:
        change = TypeAdapter(Review1Change).validate_python(
            {"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-03"}
        )
        apply_review1_change(buffer, source, change)
    changes = buffer.changes()
    index = json.loads(service.index.path.read_bytes())
    index["projects"][0]["updated_at"] = "2026-11-23T11:00:00+08:00"
    changes[service.index.path] = json.dumps(index, ensure_ascii=False).encode()
    relative = {p.relative_to(service.root): data for p, data in changes.items()}
    payload = tmp_path / "待发布内容.json"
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


def test_committed_cleanup_failure_keeps_success_and_is_retried_on_restart(
    review1_storage_case, storage_bytes, monkeypatch
):
    from novel2storyboard.server import storage
    from novel2storyboard.server.review1_store import Review1WriteStore

    service, store = review1_storage_case
    before = storage_bytes(service.root)
    buffer = Review1WriteStore(store)
    assert (
        edit_draft(
            buffer,
            BIBLE_DRAFT,
            BibleDraft,
            lambda d: setattr(d.characters[0], "appearance", "清理失败后仍保存的新外貌"),
        )
        is None
    )
    changes = buffer.changes()

    def fail_cleanup(_):
        raise OSError("模拟清理失败")

    with monkeypatch.context() as context:
        context.setattr(storage.shutil, "rmtree", fail_cleanup)
        storage.write_bundle(service.root, changes)
    assert list(service.root.glob(".change-*"))
    ProjectService(service.root, PUBLIC)
    assert storage_bytes(service.root) == {
        **before,
        **{p.relative_to(service.root): data for p, data in changes.items()},
    }
    assert not list(service.root.glob(".change-*"))

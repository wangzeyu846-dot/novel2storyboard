"""分镜核心只改暂存，成功才连同状态和书架索引整组发布。"""

import json
import os
from pathlib import Path

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.review import confirm_review2, deleted_shots
from novel2storyboard.pipeline.staleness import refresh_staleness
from novel2storyboard.pipeline.store import Status
from novel2storyboard.schema import ShotStatus
from novel2storyboard.server.storage import write_bundle


@pytest.mark.parametrize("operation", ["edit", "handle", "delete", "approve"])
def test_review2_buffer_never_writes_before_commit(
    review2_storage_case, review2_publication, storage_bytes, operation
):
    service, store, shot, _ = review2_storage_case
    if operation == "handle":
        doc = load_episode(store, "n5/E01")
        target = next(s for sc in doc.episode.scenes for s in sc.shots if s.shot_id == shot.shot_id)
        target.status = ShotStatus.NEEDS_HUMAN
        prior = store.state("n5/E01")
        store.write(
            "n5/E01",
            doc,
            input_fingerprint=prior.input_fingerprint,
            status=Status.AWAITING_REVIEW,
            degraded=True,
            warnings=prior.warnings,
        )
    before = storage_bytes(service.root)
    buffer, changes = review2_publication(review2_storage_case, operation)
    assert buffer.total_cost() == store.total_cost()
    assert storage_bytes(service.root) == before
    assert set(changes) == {store.path("n5/E01"), store.root / "state.json", service.index.path}
    write_bundle(service.root, changes)
    assert storage_bytes(service.root) == {
        **before,
        **{p.relative_to(service.root): data for p, data in changes.items()},
    }
    doc = load_episode(store, "n5/E01")
    shots = {s.shot_id: s for sc in doc.episode.scenes for s in sc.shots}
    if operation == "delete":
        assert shot.shot_id not in shots
        assert deleted_shots(doc, load_episode(store, "n5/E01.pristine")) == [shot.shot_id]
    elif operation == "approve":
        assert all(s.status == ShotStatus.APPROVED for s in shots.values())
    elif operation == "handle":
        assert shots[shot.shot_id].status == ShotStatus.DRAFT
    else:
        assert shots[shot.shot_id].summary == "作者修改后的镜头内容"
    expected = Status.APPROVED if operation == "approve" else Status.AWAITING_REVIEW
    assert store.state("n5/E01").status == expected
    assert store.state("n5/E02").status == Status.AWAITING_REVIEW
    assert service.list()[0].updated_at == "2026-11-24T16:00:00+08:00"


def test_rejected_approval_discards_staleness_changes(
    review2_storage_case, storage_bytes, source, config
):
    from novel2storyboard.server.review2_store import Review2WriteStore

    service, store, _, _ = review2_storage_case
    before = storage_bytes(service.root)
    buffer = Review2WriteStore(store, "E01")
    changed = config.model_copy(
        update={"targets": config.targets.model_copy(update={"shots": (4, 8)})}
    )
    result = confirm_review2(buffer, "E01", source, changed)
    assert not result.ok and "stale" in {i.code for i in result.issues}
    assert set(buffer.changes()) == {store.root / "state.json"}
    assert buffer.state("n5/E01").stale_reason
    assert buffer.state("n5/E02").stale_reason
    # 调用方拒绝时丢弃整个对象，不能把确认前的过期计算顺手写回去。
    del buffer
    assert storage_bytes(service.root) == before
    assert Review2WriteStore(store, "E01").changes() == {}


def test_state_only_refresh_can_publish_without_touching_other_episode_bodies(
    review2_storage_case, storage_bytes, source, config
):
    from novel2storyboard.server.review2_store import Review2WriteStore

    service, store, _, _ = review2_storage_case
    before = storage_bytes(service.root)
    buffer = Review2WriteStore(store, "E01")
    changed = config.model_copy(
        update={"targets": config.targets.model_copy(update={"shots": (4, 8)})}
    )
    assert refresh_staleness(buffer, source, changed)
    changes = buffer.changes()
    assert set(changes) == {store.root / "state.json"}
    payload = json.loads(changes[store.root / "state.json"])
    assert payload["n5/E01"]["stale_reason"] and payload["n5/E02"]["stale_reason"]
    assert storage_bytes(service.root) == before
    write_bundle(service.root, changes)
    assert storage_bytes(service.root) == {
        **before,
        (store.root / "state.json").relative_to(service.root): changes[store.root / "state.json"],
    }


@pytest.mark.parametrize("operation", ["edit", "delete", "approve"])
def test_second_file_failure_restores_entire_review2_group(
    review2_storage_case, review2_publication, storage_bytes, monkeypatch, operation
):
    service, _, _, _ = review2_storage_case
    before = storage_bytes(service.root)
    _, changes = review2_publication(review2_storage_case, operation)
    second = list(changes)[1]
    replace, failed = os.replace, False

    def fail_once(source_path, target):
        nonlocal failed
        if Path(target) == second and not failed:
            failed = True
            raise OSError("模拟第二个文件替换失败")
        replace(source_path, target)

    monkeypatch.setattr(os, "replace", fail_once)
    with pytest.raises(OSError, match="第二个文件"):
        write_bundle(service.root, changes)
    assert failed
    assert storage_bytes(service.root) == before


def test_each_buffer_captures_latest_disk_and_preserves_other_shots(
    review2_storage_case, storage_bytes, apply_review2
):
    from novel2storyboard.server.review2_store import Review2WriteStore

    service, store, shot, values = review2_storage_case
    old = Review2WriteStore(store, "E01")
    doc = load_episode(store, "n5/E01")
    other = next(s for sc in doc.episode.scenes for s in sc.shots if s.shot_id != shot.shot_id)
    other.summary = "稍后保存的另一镜头"
    store.write_as_author("n5/E01", doc)
    before = storage_bytes(service.root)
    buffer = Review2WriteStore(store, "E01")
    assert old.read_text("n5/E01") != buffer.read_text("n5/E01")
    values = values.model_copy(update={"summary": "只改目标镜头"})
    assert not apply_review2("edit", buffer, shot.shot_id, values)
    assert storage_bytes(service.root) == before
    write_bundle(service.root, buffer.changes())
    current = load_episode(store, "n5/E01")
    assert (
        next(s for sc in current.episode.scenes for s in sc.shots if s.shot_id == other.shot_id)
        == other
    )

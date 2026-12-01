"""暂存限目标正式分镜；发布与恢复拒绝越界、原始分镜和符号链接。"""

import json

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import RunStore, Status
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.storage import recover_changes, write_bundle


@pytest.mark.parametrize(
    "key",
    [
        "n5/E02",
        "n5/E01.pristine",
        "n4/E01",
        "source",
        "settings",
        "review1/bible",
        "calls/1",
        "../逃逸",
        "n5/../n5/E01",
    ],
)
def test_buffer_refuses_non_target_artifact_writes(finished, storage_bytes, key):
    from novel2storyboard.server.review2_store import Review2WriteStore

    store, _ = finished
    before = storage_bytes(store.root)
    buffer = Review2WriteStore(store, "E01")
    with pytest.raises(ValueError):
        buffer.write(key, load_episode(store, "n5/E01"), input_fingerprint="禁止写入")
    assert buffer.changes() == {}
    assert storage_bytes(store.root) == before


@pytest.mark.parametrize("episode_id", ["E1", "../E01", "E01.pristine", "E01/其他", "E01.json", ""])
def test_buffer_rejects_invalid_episode_before_capture(finished, monkeypatch, episode_id):
    from novel2storyboard.server.review2_store import Review2WriteStore

    store, _ = finished
    monkeypatch.setattr(RunStore, "_load_states", lambda _: pytest.fail("非法目标不能开始捕获"))
    with pytest.raises(ValueError):
        Review2WriteStore(store, episode_id)


@pytest.mark.parametrize("tamper", ["other", "pristine", "delete", "state", "call"])
def test_buffer_rechecks_export_allowlist(finished, storage_bytes, tamper):
    from novel2storyboard.server.review2_store import Review2WriteStore

    store, _ = finished
    before = storage_bytes(store.root)
    buffer = Review2WriteStore(store, "E01")
    with pytest.raises(ValueError):
        if tamper == "other":
            buffer.files["n5/E02"] = "不允许发布"
        elif tamper == "pristine":
            buffer.files["n5/E01.pristine"] = "不允许发布"
        elif tamper == "delete":
            del buffer.files["n5/E01"]
        elif tamper == "state":
            buffer.set_status("../逃逸", Status.DONE)
        else:
            buffer.record_call("n5/E01", {"cost": 9})
        buffer.changes()
    assert storage_bytes(store.root) == before


@pytest.mark.parametrize(
    "name",
    [
        ".",
        "n5",
        "n5/E01.json",
        "n5/E01.pristine.json",
        "n4/E01.json",
        "state.json",
        "calls",
        "calls/悬空.json",
    ],
)
def test_buffer_rejects_links_before_reading(finished, tmp_path, monkeypatch, name):
    from novel2storyboard.server.review2_store import Review2WriteStore

    store, _ = finished
    path = store.root / name
    target = tmp_path / "外部分镜内容"
    if path.exists():
        path.rename(target)
    path.symlink_to(target, target_is_directory=target.is_dir())
    monkeypatch.setattr(RunStore, "_load_states", lambda _: pytest.fail("发现链接后不能读取状态"))
    with pytest.raises((ValueError, ServiceError)):
        Review2WriteStore(store, "E01")


@pytest.mark.parametrize("operation", ["publish", "recover"])
@pytest.mark.parametrize(
    "relative",
    [
        "n5/E01.pristine.json",
        "n5/E01.json.tmp",
        "n5/E01/extra.json",
        "n5/evil.json",
        "n5/E1.json",
        "n4/E01.json",
        "source.json",
        "calls/n5.001.json",
        "../逃逸.json",
        "n5/../../逃逸.json",
    ],
)
def test_bundle_and_recovery_refuse_paths_outside_formal_boards(
    review2_storage_case, storage_bytes, relative, operation
):
    service, store, _, _ = review2_storage_case
    before = storage_bytes(service.root)
    target = store.root / relative
    if operation == "publish":
        with pytest.raises((ValueError, ServiceError)):
            write_bundle(service.root, {target: "不可发布".encode()})
        assert storage_bytes(service.root) == before
    else:
        journal = service.root / ".change-test"
        journal.mkdir()
        # 合法项放在前面，验证后面的恶意记录被发现时不会已恢复一半。
        entries = [
            {"path": service.index.path.relative_to(service.root).as_posix(), "existed": True},
            {"path": target.relative_to(service.root).as_posix(), "existed": True},
        ]
        (journal / "manifest.json").write_text(json.dumps(entries))
        (journal / "0.old").write_bytes("禁止覆盖的旧索引".encode())
        (journal / "1.old").write_bytes("禁止覆盖的旧内容".encode())
        before = storage_bytes(service.root)
        with pytest.raises((ValueError, ServiceError)):
            recover_changes(service.root)
        assert storage_bytes(service.root) == before


@pytest.mark.parametrize("operation", ["publish", "recover"])
@pytest.mark.parametrize("link", ["directory", "file"])
def test_formal_board_symlink_rejected_without_external_writes(tmp_path, operation, link):
    root = tmp_path / "应用"
    directory = root / "projects" / "作品" / "n5"
    directory.mkdir(parents=True)
    external = tmp_path / "外部"
    external.mkdir()
    target = external / "E01.json"
    target.write_bytes("外部分镜原文".encode())
    if link == "directory":
        directory.rmdir()
        directory.symlink_to(external, target_is_directory=True)
    else:
        (directory / "E01.json").symlink_to(target)
    if operation == "publish":
        with pytest.raises(ServiceError):
            write_bundle(root, {directory / "E01.json": "禁止修改".encode()})
        assert not list(root.glob(".change-*"))
    else:
        journal = root / ".change-test"
        journal.mkdir()
        (journal / "manifest.json").write_text(
            json.dumps([{"path": "projects/作品/n5/E01.json", "existed": True}])
        )
        (journal / "0.old").write_bytes("禁止修改".encode())
        with pytest.raises(ServiceError):
            recover_changes(root)
    assert target.read_bytes() == "外部分镜原文".encode()

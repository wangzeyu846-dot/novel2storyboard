"""审核暂存和恢复只接受固定产物，不读取链接，不覆盖原文、调用或下游正文。"""

import json

import pytest

from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.store import BIBLE_DRAFT
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.storage import recover_changes, write_bundle


@pytest.mark.parametrize("key", ["source", "settings", "n4/E01", "n5/E01", "n1/chevil", "../逃逸"])
def test_buffer_refuses_non_review_artifact_writes(staged_store, storage_bytes, key):
    from novel2storyboard.server.review1_store import Review1WriteStore

    before = storage_bytes(staged_store.root)
    buffer = Review1WriteStore(staged_store)
    with pytest.raises(ValueError):
        buffer.write_as_author(key, buffer.read(BIBLE_DRAFT, BibleDraft))
    assert buffer.changes() == {}
    assert storage_bytes(staged_store.root) == before


def test_buffer_refuses_call_records(staged_store, storage_bytes):
    from novel2storyboard.server.review1_store import Review1WriteStore

    before = storage_bytes(staged_store.root)
    buffer = Review1WriteStore(staged_store)
    with pytest.raises(ValueError):
        buffer.record_call("n1/ch01", {"cost": 9})
    assert buffer.changes() == {}
    assert storage_bytes(staged_store.root) == before


@pytest.mark.parametrize(
    "name", ["n1", "n2/bible_draft.json", "state.json", "calls", "n3/plan_draft.json"]
)
def test_buffer_rejects_links_before_reading(staged_store, tmp_path, monkeypatch, name):
    from novel2storyboard.pipeline.store import RunStore
    from novel2storyboard.server.review1_store import Review1WriteStore

    path = staged_store.root / name
    target = tmp_path / "外部内容"
    if path.exists():
        path.rename(target)
    # 也包括悬空的调用目录，不能只检查 is_file() 后的文件。
    path.symlink_to(target, target_is_directory=target.is_dir())

    def forbidden_read(_):
        pytest.fail("发现链接后不应继续读取流程状态")

    monkeypatch.setattr(RunStore, "_load_states", forbidden_read)
    with pytest.raises((ValueError, ServiceError)):
        Review1WriteStore(staged_store)


@pytest.mark.parametrize(
    "relative",
    [
        "source.json",
        "calls/n1.001.json",
        "n4/E01.json",
        "n5/E01.pristine.json",
        "n1/chevil.json",
        "review1/other.json",
        "n2/other.json",
        "../逃逸.json",
    ],
)
def test_bundle_refuses_paths_outside_review_allowlist(
    review1_storage_case, storage_bytes, relative
):
    service, store = review1_storage_case
    before = storage_bytes(service.root)
    with pytest.raises((ValueError, ServiceError)):
        write_bundle(service.root, {store.root / relative: "不可发布".encode()})
    assert storage_bytes(service.root) == before


@pytest.mark.parametrize("link", ["directory", "file"])
def test_bundle_rejects_linked_target_without_changing_external_content(tmp_path, link):
    root = tmp_path / "应用"
    directory = root / "projects" / "作品" / "review1"
    directory.mkdir(parents=True)
    external = tmp_path / "外部"
    external.mkdir()
    (external / "bible.json").write_bytes("外部原文".encode())
    if link == "directory":
        directory.rmdir()
        directory.symlink_to(external, target_is_directory=True)
    else:
        (directory / "bible.json").symlink_to(external / "bible.json")
    with pytest.raises(ServiceError):
        write_bundle(root, {directory / "bible.json": "禁止修改".encode()})
    assert (external / "bible.json").read_bytes() == "外部原文".encode()
    assert not list(root.glob(".change-*"))


@pytest.mark.parametrize("linked", ["manifest.json", "0.old", "committed"])
def test_recovery_rejects_linked_journal_files_before_restore(tmp_path, linked):
    root = tmp_path / "应用"
    root.mkdir()
    target = root / "projects.json"
    target.write_bytes("当前索引".encode())
    journal = root / ".change-test"
    journal.mkdir()
    manifest = json.dumps([{"path": "projects.json", "existed": True}]).encode()
    (journal / "manifest.json").write_bytes(manifest)
    (journal / "0.old").write_bytes("旧索引".encode())
    external = tmp_path / "外部记录"
    external.write_bytes(manifest if linked == "manifest.json" else b"1")
    (journal / linked).unlink(missing_ok=True)
    (journal / linked).symlink_to(external)
    with pytest.raises(ServiceError):
        recover_changes(root)
    assert target.read_bytes() == "当前索引".encode()
    assert external.read_bytes() == (manifest if linked == "manifest.json" else b"1")
    assert journal.exists()


def test_recovery_validates_all_backups_before_first_restore(tmp_path):
    root = tmp_path / "应用"
    directory = root / "projects" / "作品" / "review1"
    directory.mkdir(parents=True)
    first, second = directory / "bible.json", directory / "points.json"
    first.write_bytes("新设定库".encode())
    second.write_bytes("新情节点".encode())
    journal = root / ".change-test"
    journal.mkdir()
    entries = [{"path": p.relative_to(root).as_posix(), "existed": True} for p in (first, second)]
    (journal / "manifest.json").write_text(json.dumps(entries))
    (journal / "0.old").write_bytes("旧设定库".encode())
    with pytest.raises((OSError, ServiceError)):
        recover_changes(root)
    assert first.read_bytes() == "新设定库".encode() and second.read_bytes() == "新情节点".encode()
    assert journal.exists()

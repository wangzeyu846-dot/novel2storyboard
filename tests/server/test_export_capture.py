"""捕获只读、原字节和一致性边界。"""

from pathlib import Path

import pytest
from export_helpers import EXAMPLE, capture, document, preview, selection, tree

from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.snapshot_store import SnapshotStore


def test_capture_never_recovers_counts_calls_or_refreshes_projects(
    review2_storage_case, monkeypatch
):
    from novel2storyboard.server import export_files

    projects, *_ = review2_storage_case
    before = tree(projects.root)

    def forbidden(*args, **kwargs):
        pytest.fail("只读导出触发了恢复、费用读取、写盘或项目刷新")

    monkeypatch.setattr("novel2storyboard.server.project_index.recover_changes", forbidden)
    monkeypatch.setattr(projects, "_refresh", forbidden)
    monkeypatch.setattr(RunStore, "total_cost", forbidden)
    monkeypatch.setattr(RunStore, "_write_text", forbidden)
    original_input = export_files.read_file

    def read_input(root, name):
        assert "calls" not in Path(name).parts and name not in {".env", "secrets.json"}
        return original_input(root, name)

    monkeypatch.setattr(export_files, "read_file", read_input)
    original = Path.read_bytes

    def read(path):
        assert "calls" not in path.parts and path.name not in {".env", "secrets.json"}
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    result = capture(review2_storage_case)
    assert result.data.project.spent_yuan is None
    assert result.data.project.cost_source == "unavailable"
    assert set(result.original_files) == {"review1/bible.json", "n5/E01.json", "n5/E02.json"}
    assert preview(review2_storage_case).can_export
    monkeypatch.setattr(Path, "read_bytes", original)
    assert tree(projects.root) == before


@pytest.mark.parametrize("kind", ["pending", "committed", "empty", "file"])
def test_pending_recovery_is_refused_without_touching_any_file(review2_storage_case, kind):
    projects, *_ = review2_storage_case
    journal = projects.root / ".change-export-test"
    if kind == "file":
        journal.write_bytes("保留".encode())
    else:
        journal.mkdir()
        if kind != "empty":
            (journal / "manifest.json").write_text("[]")
            (journal / "0.old").write_bytes(b"original")
        if kind == "committed":
            (journal / "committed").write_text("1")
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert error.value.issues[0].code == "export_recovery_required"
    assert tree(projects.root) == before


def test_busy_capture_does_not_use_old_cache(review2_storage_case):
    projects, store, *_ = review2_storage_case
    assert preview(review2_storage_case).can_export
    before = tree(projects.root)
    with projects.access.write(store.root.name), pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert error.value.issues[0].code == "project_busy"
    assert tree(projects.root) == before


def test_capture_holds_read_lock_then_uses_only_memory(review2_storage_case, monkeypatch):
    from novel2storyboard.server import export_files
    from novel2storyboard.server.export_document import build_export_document

    projects, store, *_ = review2_storage_case
    original = export_files.read_file
    observed = []

    def read(root, name):
        if root / name == store.path("n5/E01"):
            with pytest.raises(ServiceError) as error, projects.access.write(store.root.name):
                pytest.fail("捕获期间写方进入")
            observed.append(error.value.issues[0].code)
        return original(root, name)

    monkeypatch.setattr(export_files, "read_file", read)
    result = capture(review2_storage_case)
    assert observed and set(observed) == {"project_busy"}
    with projects.access.write(store.root.name):
        pass
    monkeypatch.setattr(Path, "read_bytes", lambda _: pytest.fail("捕获后又读磁盘"))
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("捕获后又读磁盘"))
    monkeypatch.setattr(export_files, "read_file", lambda *a: pytest.fail("捕获后又读磁盘"))
    assert build_export_document(result, selection()).episodes


@pytest.mark.parametrize("change", ["bytes", "add", "remove", "index"])
def test_external_change_rejects_mixed_snapshot(review2_storage_case, monkeypatch, change):
    from novel2storyboard.server import export_files

    projects, store, *_ = review2_storage_case
    original = export_files.read_file
    changed = False

    def read(root, name):
        nonlocal changed
        path = root / name
        content = original(root, name)
        if path == store.path("n5/E02") and not changed:
            changed = True
            if change == "bytes":
                store.path("n5/E01").write_bytes(store.path("n5/E01").read_bytes() + b" ")
            elif change == "add":
                store.path("n4/E99").write_text("{}")
            elif change == "remove":
                store.path("n4/E01").unlink()
            else:
                projects.index.path.write_bytes(projects.index.path.read_bytes() + b" ")
        return content

    monkeypatch.setattr(export_files, "read_file", read)
    with pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert changed and error.value.issues[0].code == "export_changed"


def test_raw_crlf_bytes_and_read_only_mapping_survive_capture(review2_storage_case):
    _, store, *_ = review2_storage_case
    path = store.path("n5/E01")
    raw = path.read_bytes().replace(b"\n", b"\r\n")
    path.write_bytes(raw)
    result = capture(review2_storage_case)
    assert result.original_files["n5/E01.json"] == raw
    assert result.data.store.read_bytes("n5/E01") == raw
    assert result.data.store.read_text("n5/E01").encode() == raw
    with pytest.raises(TypeError):
        result.original_files["n5/E01.json"] = b"bad"


@pytest.mark.parametrize(
    "name",
    [
        "state.json",
        "settings.json",
        "project.json",
        "n2s.toml",
        "review1/bible.json",
        "n5/E01.json",
    ],
)
def test_corrupted_required_files_fail_without_writes(review2_storage_case, name):
    projects, store, *_ = review2_storage_case
    (store.root / name).write_text("坏文件 /private/不能暴露")
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        document(review2_storage_case)
    assert "/private" not in str(error.value.issues)
    assert tree(projects.root) == before


@pytest.mark.parametrize("name", ["state.json", "n5/E01.json", "n5"])
def test_links_refused_without_following_them(review2_storage_case, tmp_path, name):
    import shutil

    _, store, *_ = review2_storage_case
    path = store.root / name
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()
    target = tmp_path / "外部"
    target.write_text("不能读取")
    path.symlink_to(target)
    with pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert error.value.issues[0].code == "invalid_storage"
    assert target.read_text() == "不能读取"


def test_example_exports_verified_bytes_without_disk_or_index_reads(
    review2_storage_case, monkeypatch
):
    from novel2storyboard.server.examples import ExampleProject
    from novel2storyboard.server.export_capture import capture_export
    from novel2storyboard.server.export_service import ExportService

    projects, *_ = review2_storage_case
    before = tree(EXAMPLE)
    projects.example = ExampleProject(EXAMPLE)
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda _: pytest.fail("已校验示例不再读盘"))
    monkeypatch.setattr(projects.index, "read", lambda **kw: pytest.fail("示例不读索引"))
    result = capture_export(projects, "example-webnovel")
    output = ExportService(projects).preview("example-webnovel", selection())
    assert result.data.included == {"E01", "E02", "E03"}
    assert output.can_export and output.selected_episode_count == 3
    assert all(
        not e.selectable and "示例未收录" in e.unavailable_reason for e in output.episodes[3:]
    )
    for name, content in result.original_files.items():
        assert before[name] == content
    monkeypatch.setattr(Path, "read_bytes", original)
    assert tree(EXAMPLE) == before


def test_snapshot_store_retains_original_bytes(review2_storage_case):
    _, store, *_ = review2_storage_case
    snapshot = SnapshotStore(store, include_cost=False)
    assert snapshot.read_bytes("n5/E01") == store.path("n5/E01").read_bytes()


def test_link_swapped_after_scan_is_never_followed(review2_storage_case, monkeypatch, tmp_path):
    from novel2storyboard.server import export_files

    target = tmp_path / "外部文件"
    target.write_text("不能读取")
    original = export_files.read_file

    def swap(root, name):
        path = root / name
        if name == "n5/E01.json" and not path.is_symlink():
            path.unlink()
            path.symlink_to(target)
        return original(root, name)

    monkeypatch.setattr(export_files, "read_file", swap)
    with pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert error.value.issues[0].code in {"invalid_storage", "export_changed"}


def test_parent_link_is_refused_even_if_inserted_after_directory_scan(
    review2_storage_case, monkeypatch, tmp_path
):
    import os
    import shutil

    from novel2storyboard.server import export_files

    projects, store, *_ = review2_storage_case
    outside = tmp_path / "外部目录"
    shutil.copytree(store.root.parent, outside)
    outside_ids = {(p.stat().st_dev, p.stat().st_ino) for p in outside.rglob("*") if p.is_file()}
    original_read = os.read

    def read(fd, size):
        info = os.fstat(fd)
        assert (info.st_dev, info.st_ino) not in outside_ids, "不能先读取链接外部文件再拒绝"
        return original_read(fd, size)

    monkeypatch.setattr(os, "read", read)
    original = export_files.read_file
    changed = False

    def swap(root, name):
        nonlocal changed
        if root == store.root and not changed:
            changed = True
            store.root.parent.rename(projects.root / "原目录")
            store.root.parent.symlink_to(outside, target_is_directory=True)
        return original(root, name)

    monkeypatch.setattr(export_files, "read_file", swap)
    with pytest.raises(ServiceError) as error:
        capture(review2_storage_case)
    assert error.value.issues[0].code == "invalid_storage"

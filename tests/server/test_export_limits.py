"""预览输入、显示文档、最终字节与 HTTP 信封各自有界。"""

import pytest
from export_helpers import selection, tree

from novel2storyboard.server import export_limits
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_models import ExportRequest
from novel2storyboard.server.export_service import ExportService


def test_preview_rejects_input_limit_without_parsing_or_writing(review2_storage_case, monkeypatch):
    from novel2storyboard.server.snapshot_store import SnapshotStore

    projects, store, *_ = review2_storage_case
    monkeypatch.setattr(export_limits, "MAX_EXPORT_BYTES", 1024)
    monkeypatch.setattr(
        SnapshotStore, "from_bytes", lambda *a: pytest.fail("超限原始输入不能继续解析")
    )
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        ExportService(projects).preview(store.root.name, selection())
    assert error.value.issues[0].code == "export_too_large"
    assert tree(projects.root) == before


def test_reader_stops_growing_input_at_limit(tmp_path, monkeypatch):
    from novel2storyboard.server import export_files

    path = tmp_path / "逐步增长.json"
    path.write_bytes(b"x")
    monkeypatch.setattr(export_limits, "MAX_EXPORT_BYTES", 1024)
    reads = []

    def read(fd, size):
        reads.append(size)
        assert len(reads) <= 2, "读取必须有界，不能等到文件结束才拒绝"
        return b"x" * size

    monkeypatch.setattr(export_files.os, "read", read)
    with pytest.raises(ServiceError) as error:
        export_files.read_file(tmp_path, path.name)
    assert error.value.issues[0].code == "export_too_large"
    assert sum(reads) <= 1025


def test_preview_checks_total_input_not_only_individual_files(review2_storage_case, monkeypatch):
    from novel2storyboard.server import export_files

    projects, store, *_ = review2_storage_case
    files = export_files.read_inputs(store.root)
    total = sum(map(len, files.values()))
    assert max(map(len, files.values())) < total - 1
    monkeypatch.setattr(export_limits, "MAX_EXPORT_BYTES", total - 1)
    with pytest.raises(ServiceError) as error:
        ExportService(projects).preview(store.root.name, selection())
    assert error.value.status_code == 413


@pytest.mark.parametrize("operation", ["preview", "prepare"])
def test_display_expansion_limit_is_checked(review2_storage_case, monkeypatch, operation):
    from novel2storyboard.server import export_document

    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    preview = service.preview(store.root.name, selection(ids=["E01"], format="pdf"))
    request = ExportRequest(**preview.selection.model_dump(), revision=preview.revision)
    original = export_document.build_export_document

    def oversized(*args):
        document = original(*args)
        return document.model_copy(update={"project_name": "大" * export_limits.MAX_EXPORT_BYTES})

    monkeypatch.setattr(export_document, "build_export_document", oversized)
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        if operation == "preview":
            service.preview(store.root.name, preview.selection)
        else:
            service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_too_large"
    assert tree(projects.root) == before


@pytest.mark.parametrize("format", ["xlsx", "json"])
def test_prepare_checks_final_file_before_base64(review2_storage_case, monkeypatch, format):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    preview = service.preview(store.root.name, selection(ids=["E01"], format=format))
    request = ExportRequest(**preview.selection.model_dump(), revision=preview.revision)
    target = "export_xlsx.build_xlsx" if format == "xlsx" else "export_json.build_json_bundle"
    monkeypatch.setattr(
        f"novel2storyboard.server.{target}",
        lambda *args: b"x" * (export_limits.MAX_EXPORT_BYTES + 1),
    )
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_too_large"
    assert tree(projects.root) == before


def test_prepare_envelope_includes_warning_text(review2_storage_case, monkeypatch):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    preview = service.preview(store.root.name, selection(ids=["E01"]))
    request = ExportRequest(**preview.selection.model_dump(), revision=preview.revision)
    monkeypatch.setattr(export_limits, "MAX_ENVELOPE_BYTES", 100, raising=False)
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_too_large"

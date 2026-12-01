"""准备导出绑定预览版本，三种格式共用免费、只读的捕获。"""

import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from export_helpers import selection, tree

from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.pipeline.store import RunStore, Status
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_models import ExportRequest
from novel2storyboard.server.export_service import ExportService


def request_for(service, pid, **kwargs):
    preview = service.preview(pid, selection(**kwargs))
    return preview, ExportRequest(**preview.selection.model_dump(), revision=preview.revision)


@pytest.mark.parametrize("format", ["xlsx", "json", "pdf"])
def test_prepare_returns_selected_current_content_without_writes(review2_storage_case, format):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    before = tree(projects.root)
    preview, request = request_for(service, store.root.name, ids=["E01"], format=format)
    result = service.prepare(store.root.name, request)
    assert result.kind == format and result.episode_count == 1
    assert result.file_name == preview.suggested_file_name
    assert "含未确认" in result.file_name and result.warnings
    assert not {"path", "jobId", "exportId"} & result.model_dump(by_alias=True).keys()
    if format == "pdf":
        assert result.document.has_unconfirmed
        assert len(result.document.episodes) == 1
        assert result.document.episodes[0].status_label == "未确认"
    else:
        data = base64.b64decode(result.content_base64, validate=True)
        assert len(data) == result.byte_length
        assert hashlib.sha256(data).hexdigest() == result.sha256
        with ZipFile(BytesIO(data)) as archive:
            if format == "json":
                assert set(archive.namelist()) == {
                    "review1/bible.json",
                    "n5/E01.json",
                    "导出说明.json",
                    "请先阅读.txt",
                }
                assert archive.read("n5/E01.json") == store.path("n5/E01").read_bytes()
            else:
                assert "xl/workbook.xml" in archive.namelist()
    assert tree(projects.root) == before


@pytest.mark.parametrize("format", ["xlsx", "json", "pdf"])
@pytest.mark.parametrize("change", ["content", "unconfirm", "delete_shot", "remove"])
def test_prepare_rejects_old_revision_for_every_relevant_change(
    review2_storage_case, source, config, edit_json, format, change
):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    service = ExportService(projects)
    _, request = request_for(service, store.root.name, ids=["E01"], format=format)
    if change == "content":
        edit_json(store, "n5/E01", lambda d: d["episode"].update(title="新标题"))
    elif change == "unconfirm":
        store.set_status("review2/E01", Status.PENDING)
    elif change == "delete_shot":
        edit_json(store, "n5/E01", lambda d: d["episode"]["scenes"][0]["shots"].pop())
    else:
        projects.remove(store.root.name)
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.status_code == 409
    assert error.value.issues[0].code == "export_changed"
    assert tree(projects.root) == before


def test_prepare_changed_selection_requires_its_own_revision(review2_storage_case):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    _, request = request_for(service, store.root.name, ids=["E01"])
    request = request.model_copy(update={"episode_ids": ["E02"]})
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_changed"


@pytest.mark.parametrize("format", ["xlsx", "json", "pdf"])
def test_prepare_empty_selection_refuses_without_writes(review2_storage_case, format):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    preview, request = request_for(service, store.root.name, ids=[], format=format)
    assert not preview.can_export
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_empty"
    assert tree(projects.root) == before


@pytest.mark.parametrize("format", ["xlsx", "json", "pdf"])
def test_prepare_does_not_read_secrets_create_tasks_or_recover(
    review2_storage_case, monkeypatch, format
):
    from novel2storyboard.server import export_files
    from novel2storyboard.server.jobs import JobManager

    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    _, request = request_for(service, store.root.name, ids=["E01"], format=format)
    before = tree(projects.root)

    def forbidden(*args, **kwargs):
        pytest.fail("导出不应调用任务、模型、恢复或写盘")

    monkeypatch.setattr(JobManager, "__init__", forbidden)
    monkeypatch.setattr("novel2storyboard.server.project_index.recover_changes", forbidden)
    monkeypatch.setattr("novel2storyboard.server.client.make_server_client", forbidden)
    monkeypatch.setattr(RunStore, "_write_text", forbidden)
    monkeypatch.setattr(RunStore, "total_cost", forbidden)
    monkeypatch.setattr(projects, "_refresh", forbidden)
    original = export_files.read_file

    def read(root, name):
        assert "calls" not in Path(name).parts and name not in {".env", "secrets.json"}
        return original(root, name)

    monkeypatch.setattr(export_files, "read_file", read)
    monkeypatch.setattr("os.getenv", forbidden)
    assert service.prepare(store.root.name, request).kind == format
    assert tree(projects.root) == before


def test_prepare_does_not_recover_a_pending_save(review2_storage_case, monkeypatch):
    projects, store, *_ = review2_storage_case
    service = ExportService(projects)
    _, request = request_for(service, store.root.name, ids=["E01"])
    journal = projects.root / ".change-test"
    journal.mkdir()
    (journal / "manifest.json").write_text("[]")
    before = tree(projects.root)
    monkeypatch.setattr(
        "novel2storyboard.server.project_index.recover_changes",
        lambda *a: pytest.fail("导出不应恢复"),
    )
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_recovery_required"
    assert tree(projects.root) == before


def test_confirmed_default_filename_has_no_unconfirmed_mark(review2_storage_case, source, config):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    service = ExportService(projects)
    preview, request = request_for(service, store.root.name, unconfirmed=False, format="pdf")
    result = service.prepare(store.root.name, request)
    assert preview.selection.episode_ids == ["E01"]
    assert "含未确认" not in result.file_name
    assert not result.document.has_unconfirmed


def test_json_reference_images_still_refused_by_prepare(review2_storage_case, edit_json):
    projects, store, *_ = review2_storage_case
    edit_json(
        store,
        "review1/bible",
        lambda d: d["characters"][0].update(reference_images=["/private/不应打包.png"]),
    )
    service = ExportService(projects)
    _, request = request_for(service, store.root.name, ids=["E01"], format="json")
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        service.prepare(store.root.name, request)
    assert error.value.issues[0].code == "export_images_unsupported"
    assert "/private" not in json.dumps([i.model_dump() for i in error.value.issues])
    assert tree(projects.root) == before

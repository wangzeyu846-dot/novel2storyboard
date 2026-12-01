"""导出边界拒绝路径与含糊输入，真实 Python 输出必须符合 TypeScript。"""

import importlib

import pytest
from m4_contract_helpers import compile_wire, document, episode_option, prepared, preview, selection
from pydantic import TypeAdapter, ValidationError


def models():
    try:
        return importlib.import_module("novel2storyboard.server.export_models")
    except ModuleNotFoundError as error:
        if error.name == "novel2storyboard.server.export_models":
            pytest.fail("任务 1 尚未定义导出 DTO")
        raise


@pytest.mark.parametrize("ids", [None, [], ["E01", "E100"]])
def test_selection_preserves_all_empty_and_explicit_scopes(ids):
    wire = {**selection(), "episodeIds": ids}
    assert models().ExportSelection.model_validate(wire).model_dump(mode="json") == wire


@pytest.mark.parametrize(
    "change",
    [
        {"format": "csv"},
        {"episodeIds": ["E01", "E01"]},
        {"episodeIds": ["../E01"]},
        {"episodeIds": ["E1"]},
        {"episodeIds": [1]},
        {"episodeIds": "E01"},
        {"episodeIds": ["E" + "1" * 100]},
        {"includeUnconfirmed": "false"},
        {"includeUnconfirmed": 1},
        {"filePath": "/private/虚构"},
        {"jobId": "任务"},
        {"unknown": False},
    ],
)
def test_selection_rejects_ambiguous_or_protected_fields(change):
    with pytest.raises(ValidationError):
        models().ExportSelection.model_validate({**selection(), **change})


@pytest.mark.parametrize("field", ["format", "episodeIds", "includeUnconfirmed"])
def test_selection_requires_explicit_input_fields(field):
    wire = selection()
    del wire[field]
    with pytest.raises(ValidationError):
        models().ExportSelection.model_validate(wire)


def test_prepare_request_requires_opaque_revision_without_changing_selection():
    wire = {**selection(), "revision": "revision-1"}
    assert models().ExportRequest.model_validate(wire).model_dump(mode="json") == wire
    for revision in [None, "", "  ", 123]:
        with pytest.raises(ValidationError):
            models().ExportRequest.model_validate({**wire, "revision": revision})


def test_options_keep_real_statistics_and_unavailable_reasons():
    valid = episode_option()
    pending = {
        **valid,
        "selected": False,
        "selectable": False,
        "reviewState": "unconfirmed",
        "statusLabel": "未确认",
        "unavailableReason": "请先开启‘包含未确认’",
    }
    absent = {
        **pending,
        "reviewState": "unavailable",
        "shotCount": None,
        "totalDurationSeconds": None,
        "summaryLabel": None,
        "unavailableReason": "本集尚未生成",
    }
    for wire in [valid, pending, absent]:
        assert models().ExportEpisodeOption.model_validate(wire).model_dump(mode="json") == wire


@pytest.mark.parametrize(
    "change",
    [
        {"shotCount": True},
        {"shotCount": -1},
        {"shotCount": 1.5},
        {"totalDurationSeconds": "78"},
        {"totalDurationSeconds": float("nan")},
        {"totalDurationSeconds": float("inf")},
        {"totalDurationSeconds": -1},
        {"shotCount": None},
        {"selectable": False},
        {"selected": "false"},
        {"unavailableReason": "实际可选却带禁用原因"},
        {"reviewState": "approved"},
    ],
)
def test_option_rejects_invalid_statistics_and_inconsistent_availability(change):
    with pytest.raises(ValidationError):
        models().ExportEpisodeOption.model_validate({**episode_option(), **change})


def test_preview_has_resolved_selection_and_camel_case():
    wire = preview()
    value = models().ExportPreview.model_validate(wire)
    assert value.model_dump(mode="json") == wire
    assert value.model_dump(by_alias=False)["episodes"][0]["total_duration_seconds"] == 78
    wire["selection"]["episodeIds"] = None
    with pytest.raises(ValidationError):
        models().ExportPreview.model_validate(wire)


@pytest.mark.parametrize(
    "name", ["../雨夜.xlsx", "/tmp/雨夜.xlsx", "目录\\雨夜.xlsx", ".", "..", "雨\0夜"]
)
def test_preview_rejects_paths_before_sending_suggested_name_to_page(name):
    with pytest.raises(ValidationError):
        models().ExportPreview.model_validate({**preview(), "suggestedFileName": name})


@pytest.mark.parametrize("ratio", ["9:16", "16:9"])
def test_document_preserves_display_text_and_explicit_project_aspect_ratio(ratio):
    wire = {**document(), "aspectRatio": ratio}
    value = models().ExportDocument.model_validate(wire)
    assert value.model_dump(mode="json") == wire
    assert value.aspect_ratio.value == ratio
    for bad in ["4:3", None]:
        with pytest.raises(ValidationError):
            models().ExportDocument.model_validate({**wire, "aspectRatio": bad})
    del wire["aspectRatio"]
    with pytest.raises(ValidationError):
        models().ExportDocument.model_validate(wire)


@pytest.mark.parametrize("kind", ["xlsx", "json", "pdf"])
def test_prepared_union_round_trip_without_page_save_metadata(kind):
    adapter = TypeAdapter(models().PreparedExport)
    wire = prepared(kind)
    assert adapter.dump_python(adapter.validate_python(wire), mode="json") == wire
    for extra in [
        {"path": "/private/虚构"},
        {"exportId": "不可由后端签发"},
        {"saveLocationLabel": "桌面"},
        {"progress": 0.5},
    ]:
        with pytest.raises(ValidationError):
            adapter.validate_python({**wire, **extra})


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "html"},
        {"fileName": "../雨夜.xlsx"},
        {"fileName": "目录\\文件.xlsx"},
        {"fileName": ".."},
        {"byteLength": True},
        {"byteLength": -1},
        {"sha256": "不是摘要"},
    ],
)
def test_prepared_file_rejects_path_names_and_invalid_shape(change):
    with pytest.raises(ValidationError):
        TypeAdapter(models().PreparedExport).validate_python({**prepared("xlsx"), **change})


def test_python_export_payloads_compile_against_public_and_internal_contracts(tmp_path):
    m = models()
    examples = [
        (name, getattr(m, name).model_validate(wire).model_dump_json())
        for name, wire in [
            ("ExportSelection", selection()),
            ("ExportRequest", {**selection(), "revision": "r1"}),
            ("ExportPreview", preview()),
            ("ExportDocument", document()),
        ]
    ]
    adapter = TypeAdapter(m.PreparedExport)
    examples += [
        ("PreparedExport", adapter.dump_json(adapter.validate_python(prepared(k))).decode())
        for k in ["xlsx", "json", "pdf"]
    ]
    compile_wire(
        tmp_path,
        examples,
        "ExportSelection,ExportRequest,ExportPreview,ExportDocument,PreparedExport",
    )

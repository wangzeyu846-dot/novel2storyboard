"""原样包只能交付白名单原字节，有效状态另列说明。"""

import hashlib
import json
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from export_helpers import EXAMPLE, capture, selection, tree

from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.examples import ExampleProject
from novel2storyboard.server.export_capture import capture_export
from novel2storyboard.server.export_document import build_export_document
from novel2storyboard.server.export_service import preview_capture
from novel2storyboard.server.project_access import EXAMPLE_ID


def prepared(case, **kwargs):
    cap = capture(case)
    chosen = preview_capture(cap, selection(format="json", **kwargs))[0].selection
    return cap, build_export_document(cap, chosen), chosen


def build(cap, doc, chosen):
    from novel2storyboard.server.export_json import build_json_bundle

    with ZipFile(BytesIO(build_json_bundle(cap, doc, chosen))) as archive:
        assert len(archive.namelist()) == len(set(archive.namelist()))
        return {name: archive.read(name) for name in archive.namelist()}


def test_members_raw_bytes_hashes_and_crlf_are_unchanged(review2_storage_case):
    projects, store, *_ = review2_storage_case
    for key in ("review1/bible", "n5/E01"):
        path = store.path(key)
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n") + b" \r\n")
    cap, doc, chosen = prepared(review2_storage_case, ids=["E01"])
    before = tree(projects.root)
    result = build(cap, doc, chosen)
    assert set(result) == {"review1/bible.json", "n5/E01.json", "导出说明.json", "请先阅读.txt"}
    info = json.loads(result["导出说明.json"])
    for name in ("review1/bible.json", "n5/E01.json"):
        assert result[name] == cap.original_files[name] == (store.root / name).read_bytes()
        assert b"\r\n" in result[name]
        assert info["原文件"][name] == hashlib.sha256(result[name]).hexdigest()
    assert tree(projects.root) == before


def test_confirmed_default_and_unconfirmed_fallback_have_separate_truthful_notes(
    review2_storage_case, source, config, make_fallback, edit_json
):
    projects, store, *_ = review2_storage_case
    assert confirm_review2(store, "E01", source, config).ok
    cap, doc, chosen = prepared(review2_storage_case, unconfirmed=False)
    result = build(cap, doc, chosen)
    info = json.loads(result["导出说明.json"])
    assert info["剧集"][0]["审核状态"] == "已确认"
    assert info["包含未确认"] is False
    make_fallback(store, edit_json)
    cap, doc, chosen = prepared(review2_storage_case, ids=["E01"])
    before = tree(projects.root)
    result = build(cap, doc, chosen)
    for name in ("导出说明.json", "请先阅读.txt"):
        text = result[name].decode()
        assert "含未确认内容，不代表最终审核结果" in text[:100]
        assert all(
            s in text
            for s in ("未确认", "第 1 集", "第 1 场", "镜 01", "需人工处理（保底）", "待补全")
        )
    assert result["n5/E01.json"] == cap.original_files["n5/E01.json"]
    assert tree(projects.root) == before


@pytest.mark.parametrize("group", ["characters", "locations"])
@pytest.mark.parametrize(
    "reference", ["/Users/example/私密.png", "https://invalid.test/a.png", "images/a.png"]
)
def test_nonempty_image_references_refuse_without_modifying_any_source(
    review2_storage_case, edit_json, group, reference
):
    projects, store, *_ = review2_storage_case
    edit_json(store, "review1/bible", lambda d: d[group][0].update(reference_images=[reference]))
    cap, doc, chosen = prepared(review2_storage_case)
    before = tree(projects.root)
    with pytest.raises(ServiceError) as error:
        build(cap, doc, chosen)
    assert "设定库包含尚不支持导出的图片引用" in error.value.issues[0].message
    assert reference not in error.value.issues[0].message
    assert tree(projects.root) == before


def test_member_names_never_come_from_titles_or_unlisted_capture_files(review2_storage_case):
    cap, _, chosen = prepared(review2_storage_case, ids=["E01"])
    cap.data.project.name = "../../不安全\\作品"
    doc = build_export_document(cap, chosen)
    cap = replace(
        cap,
        original_files={
            **cap.original_files,
            "../escape.json": "秘密".encode(),
            "calls/a.json": "密钥".encode(),
            "n5/E99.json": "不应收录".encode(),
        },
    )
    result = build(cap, doc, chosen)
    assert set(result) == {"review1/bible.json", "n5/E01.json", "导出说明.json", "请先阅读.txt"}


def test_bundle_uses_memory_after_capture_and_does_not_touch_source(
    review2_storage_case, monkeypatch
):
    cap, doc, chosen = prepared(review2_storage_case)
    from pathlib import Path

    def refuse_read(*args, **kwargs):
        pytest.fail("捕获后不能再读磁盘")

    monkeypatch.setattr(Path, "read_bytes", refuse_read)
    monkeypatch.setattr(Path, "read_text", refuse_read)
    assert build(cap, doc, chosen)["review1/bible.json"] == cap.original_files["review1/bible.json"]


def test_stale_confirmation_is_explained_without_rewriting_raw_json(
    review2_storage_case, source, config
):
    store = review2_storage_case[1]
    assert confirm_review2(store, "E01", source, config).ok
    store.mark_stale("n5/E01", "作者尚未确认的过期原因")
    cap, doc, chosen = prepared(review2_storage_case, ids=["E01"])
    result = build(cap, doc, chosen)
    info = json.loads(result["导出说明.json"])
    assert info["剧集"][0]["审核状态"] == "未确认"
    assert info["剧集"][0]["过期原因"] == ["作者尚未确认的过期原因"]
    assert result["n5/E01.json"] == cap.original_files["n5/E01.json"]


@pytest.mark.parametrize(
    "problem", ["unresolved", "empty", "unsafe", "missing", "wrong_document", "wrong_state"]
)
def test_inconsistent_arguments_never_produce_misleading_bundle(review2_storage_case, problem):
    cap, doc, chosen = prepared(review2_storage_case, ids=["E01"])
    if problem == "unresolved":
        chosen.episode_ids = None
    elif problem == "empty":
        chosen.episode_ids = []
    elif problem == "unsafe":
        chosen.episode_ids = ["../../外部"]
    elif problem == "missing":
        cap = replace(cap, original_files={})
    elif problem == "wrong_document":
        doc.episodes = []
    else:
        doc.episodes[0].status_label = "已确认"
        doc.episodes[0].confirmed = True
    before = tree(review2_storage_case[0].root)
    with pytest.raises(ServiceError):
        build(cap, doc, chosen)
    assert tree(review2_storage_case[0].root) == before


def test_example_selection_order_maps_to_real_ids_and_resources_stay_unchanged(
    review2_storage_case,
):
    projects = review2_storage_case[0]
    projects.example = ExampleProject(EXAMPLE)
    cap = capture_export(projects, EXAMPLE_ID)
    chosen = selection(ids=["E03", "E01"], format="json")
    preview = preview_capture(cap, chosen)[0]
    assert preview.can_export
    doc = build_export_document(cap, preview.selection)
    before = tree(EXAMPLE)
    result = build(cap, doc, preview.selection)
    assert set(result) == {
        "review1/bible.json",
        "n5/E01.json",
        "n5/E03.json",
        "导出说明.json",
        "请先阅读.txt",
    }
    info = json.loads(result["导出说明.json"])
    assert [e["文件"] for e in info["剧集"]] == ["n5/E03.json", "n5/E01.json"]
    assert [e["集"] for e in info["剧集"]] == ["第 3 集", "第 1 集"]
    assert info["是否示例"] is True
    assert tree(EXAMPLE) == before


def test_size_boundary_and_oversized_bundle_refuse_without_truncation(
    review2_storage_case, monkeypatch
):
    from novel2storyboard.server import export_limits

    export_limits.check_export_size(16 * 1024 * 1024)
    with pytest.raises(ServiceError) as error:
        export_limits.check_export_size(16 * 1024 * 1024 + 1)
    assert error.value.issues[0].code == "export_too_large"
    cap, doc, chosen = prepared(review2_storage_case)
    monkeypatch.setattr(export_limits, "MAX_EXPORT_BYTES", 100)
    with pytest.raises(ServiceError):
        build(cap, doc, chosen)

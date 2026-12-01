"""报告内容树只传文字结构，不能携带 HTML 属性、导航或执行能力。"""

import importlib

import pytest
from m4_contract_helpers import compile_wire, report
from pydantic import ValidationError


def parse(wire):
    try:
        module = importlib.import_module("novel2storyboard.server.report_models")
    except ModuleNotFoundError as error:
        if error.name == "novel2storyboard.server.report_models":
            pytest.fail("任务 1 尚未定义报告 DTO")
        raise
    return module.EvaluationReport.model_validate(wire)


@pytest.mark.parametrize("metadata", [None, "第一版 · 2026-11-20 · 已审定"])
def test_all_report_variants_keep_text_and_explicit_metadata_availability(metadata):
    wire = {**report(), "metadataLabel": metadata}
    assert parse(wire).model_dump(mode="json") == wire


@pytest.mark.parametrize(
    "block",
    [
        {"kind": "html", "text": "<script>执行</script>"},
        {
            "kind": "paragraph",
            "content": [{"kind": "text", "text": "文字", "href": "file:///秘密"}],
        },
        {
            "kind": "paragraph",
            "content": [{"kind": "link", "href": "javascript:执行()", "text": "打开"}],
        },
        {"kind": "quote", "children": [{"kind": "rule", "onClick": "执行()"}]},
        {"kind": "code", "text": "正文", "component": "iframe"},
        {"kind": "heading", "level": True, "content": []},
        {"kind": "heading", "level": 7, "content": []},
        {"kind": "list", "ordered": "false", "start": 1, "items": []},
        {"kind": "list", "ordered": True, "start": 0, "items": []},
        {"kind": "table", "header": [[{"kind": "text", "text": 123}]], "rows": []},
    ],
)
def test_tree_rejects_executable_properties_and_wrong_types(block):
    with pytest.raises(ValidationError):
        parse({**report(), "blocks": [block]})


@pytest.mark.parametrize(
    "change",
    [
        {"sourceName": "../report.md"},
        {"sourceSha256": "bad"},
        {"metadataLabel": " "},
        {"metadataLabel": 1},
        {"html": "<p>正文</p>"},
        {"resourceId": "未开放资料"},
    ],
)
def test_report_envelope_cannot_hide_paths_or_invent_metadata(change):
    with pytest.raises(ValidationError):
        parse({**report(), **change})
    wire = report()
    del wire["metadataLabel"]
    with pytest.raises(ValidationError):
        parse(wire)


def test_content_tree_depth_limit_counts_nodes_not_container_arrays():
    node = {"kind": "paragraph", "content": []}
    for _ in range(31):
        node = {"kind": "quote", "children": [node]}
    assert len(parse({**report(), "blocks": [node]}).blocks) == 1
    with pytest.raises(ValidationError):
        parse({**report(), "blocks": [{"kind": "quote", "children": [node]}]})


def test_content_tree_node_limit_includes_inline_and_table_cells():
    # 标题本身占一个节点，不能只统计顶层 blocks。
    block = {"kind": "heading", "level": 1, "content": [{"kind": "text", "text": "字"}] * 49_999}
    assert len(parse({**report(), "blocks": [block]}).blocks[0].content) == 49_999
    block["content"].append({"kind": "break"})
    with pytest.raises(ValidationError):
        parse({**report(), "blocks": [block]})


def test_tuple_cannot_bypass_content_node_limit():
    with pytest.raises(ValidationError):
        parse({**report(), "blocks": ({"kind": "rule"},) * 50_001})


@pytest.mark.parametrize(
    "block",
    [
        {"kind": "paragraph", "content": ({"kind": "text", "text": "原文"},)},
        {"kind": "quote", "children": ({"kind": "rule"},)},
        {"kind": "table", "header": [({"kind": "text", "text": "指标"},)], "rows": []},
    ],
)
def test_nested_tree_arrays_require_json_lists(block):
    with pytest.raises(ValidationError):
        parse({**report(), "blocks": [block]})


def test_actual_report_dtos_compile_against_recursive_typescript_tree(tmp_path):
    examples = [
        ("EvaluationReport", parse({**report(), "metadataLabel": value}).model_dump_json())
        for value in [None, "第一版 · 2026-11-20 · 已审定"]
    ]
    compile_wire(tmp_path, examples, "EvaluationReport")

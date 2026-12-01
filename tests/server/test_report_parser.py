"""报告解析只读取隔离夹具与随仓库提供的历史报告。"""

import hashlib
import importlib
import json
from pathlib import Path

import pytest

from novel2storyboard.server.errors import ServiceError

REPORT = Path(__file__).parents[2] / "docs/eval/report.md"
HEADER = (
    "# 评测报告：novel2storyboard 第一版\n\n"
    "- **日期**：2026-11-20\n"
    "- **状态**：已审定（2026-11-20，作者审定通过）\n\n"
)


def implementation(name):
    module = f"novel2storyboard.server.{name}"
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as error:
        if error.name == module:
            pytest.fail("任务 4 尚未实现报告解析与读取")
        raise


def parse(text):
    return [b.model_dump(mode="json") for b in implementation("report_parser").parse_report(text)]


def read(path):
    return implementation("report_service").ReportService(path).read()


def nodes(value):
    if isinstance(value, list):
        for child in value:
            yield from nodes(child)
    elif isinstance(value, dict):
        if "kind" in value:
            yield value
        for child in value.values():
            yield from nodes(child)


def texts(value):
    return "".join(n.get("text", "") for n in nodes(value))


def test_repository_report_preserves_sections_statistics_and_historical_limits():
    result = read(REPORT)
    tree = result.model_dump(mode="json")
    headings = [n for n in nodes(tree) if n["kind"] == "heading"]
    assert len(headings) == 24
    assert result.title == "评测报告：novel2storyboard 第一版"
    assert all(texts(heading) != result.title for heading in headings)
    assert texts(headings[-1]) == "附：复现方式"
    assert len([n for n in nodes(tree) if n["kind"] == "table"]) == 14
    assert len([n for n in nodes(tree) if n["kind"] == "strike"]) == 4
    body = texts(tree)
    for required in (
        "AI 助手代为完成",
        "不是作者本人",
        "只跑了 1 次",
        "16.94",
        "67%",
        "97%",
        "Prompt 版本不一致",
        "report-data.md",
        "calibration-notes.md",
        "评测设计文档",
        "uv run n2s eval agree --sheet docs/eval/calibration.csv",
    ):
        assert required in body
    assert "../specs/2026-11-17-evaluation-design.md" not in body
    assert result.metadata_label == "第一版 · 2026-11-20 · 已审定"
    assert result.source_sha256 == hashlib.sha256(REPORT.read_bytes()).hexdigest()
    assert "这是随应用附带的历史评测报告" in result.notices
    assert "引用文件未随应用收录" in result.notices


def test_nested_lists_quotes_tables_and_inline_spans_keep_order_and_full_content():
    tree = parse(
        "3. 首段\n\n   第二段\n\n   > 引用\n   >\n   > - 子项 **粗体 *斜体***\n"
        "\n4. 尾项\n\n| 表头 |\n|---|\n| ~~**旧值**~~ `代码` |\n"
    )
    assert tree[0]["ordered"] and tree[0]["start"] == 3
    assert len(tree[0]["items"][0]) == 3
    body = texts(tree)
    assert body == "首段第二段引用子项 粗体 斜体尾项表头旧值 代码"
    assert {n["kind"] for n in nodes(tree)} >= {"list", "quote", "table", "emphasis", "strike"}


@pytest.mark.parametrize(
    "source",
    [
        "| A | B |\n|---|---|\n| 1 | 2 | 丢失 |",
        "A | B\n---|---\n1 | 2 | 丢失",
        "> | A | B |\n> |---|---|\n> | 1 | 2 | 丢失 |",
        "- 表格\n\n  | A | B |\n  |---|---|\n  | 1 | 2 | 丢失 |",
    ],
)
def test_extra_table_cells_fail_instead_of_losing_body(source):
    with pytest.raises(ServiceError) as error:
        parse(source)
    assert error.value.issues[0].code == "report_invalid"


def test_table_guard_preserves_escaped_pipes_inline_code_and_non_table_code():
    tree = parse(
        "| A | B |\n|---|---|\n| 左\\|右 | `代码\\|管道` |\n\n"
        "```\n| A | B |\n|---|---|\n| 1 | 2 | 代码内不是表格 |\n```\n"
    )
    assert texts(tree[0]) == "AB左|右代码|管道"
    assert tree[0]["rows"][0][1] == [{"kind": "code", "text": "代码|管道"}]
    assert tree[1]["kind"] == "code" and "代码内不是表格" in tree[1]["text"]


def test_table_without_blank_line_still_terminates_preceding_paragraph():
    tree = parse("前言\n| A | B |\n|---|---|\n| 1 | 2 |")
    assert [node["kind"] for node in tree] == ["paragraph", "table"]
    assert texts(tree[1]) == "AB12"


def test_code_escapes_breaks_and_html_remain_non_executable_text():
    tree = parse(
        "<script>恶意</script>\n\n<iframe src='远端'></iframe>\n\n"
        "<svg onload='执行'></svg>\n\n<img src='远端' onerror='执行'>\n\n"
        "```html\n<b>代码内</b>\n```\n\n    缩进代码\n\n"
        "转义 \\*星号\\*\n软换行  \n硬换行\n"
    )
    body = texts(tree)
    assert "<script>恶意</script>" in body and "onerror='执行'" in body
    assert "<b>代码内</b>\n" in body and "缩进代码\n" in body
    assert "转义 *星号*" in body
    assert len([n for n in nodes(tree) if n["kind"] == "break"]) == 2
    for node in nodes(tree):
        assert not set(node) & {"href", "src", "attrs", "html", "onload", "onerror"}


@pytest.mark.parametrize(
    "destination",
    [
        "../private/秘密.md",
        "https://example.invalid/秘密",
        "#秘密",
        "file:///秘密",
        "javascript:秘密()",
        "data:text/html,秘密",
        "vbscript:秘密",
    ],
)
def test_links_keep_only_visible_label_for_every_protocol(destination):
    tree = parse(f"[**可见**标签]({destination}) ![替代文字]({destination})")
    assert texts(tree) == "可见标签 替代文字"
    assert "秘密" not in json.dumps(tree, ensure_ascii=False)


def test_empty_reference_and_automatic_links_have_no_navigation_fields():
    tree = parse("[](file:///秘密) [标签][r] <https://example.invalid>\n\n[r]: file:///秘密\n")
    assert texts(tree) == "链接 标签 https://example.invalid"
    assert "秘密" not in json.dumps(tree, ensure_ascii=False)
    assert all("href" not in n and "src" not in n for n in nodes(tree))


@pytest.mark.parametrize(
    "text",
    [
        HEADER.replace("第一版", ""),
        HEADER.replace("- **日期**：2026-11-20\n", ""),
        HEADER.replace("- **状态**：已审定（2026-11-20，作者审定通过）\n", ""),
        HEADER.replace("2026-11-20", "2026-02-30"),
        HEADER.replace("已审定", "曾经已审定但已撤回"),
        HEADER + "- **日期**：2026-11-21\n",
        HEADER + "- **状态**：草稿\n",
        HEADER + "# 第二个主标题\n",
        "# 第一版\n\n> 日期：2026-11-20\n> 状态：已审定\n",
        "# 第一版\n\n```\n日期：2026-11-20\n状态：已审定\n```\n",
        HEADER.replace("已审定", "~~已审定~~"),
        HEADER.replace("第一版", "~~第一版~~"),
    ],
)
def test_unreliable_or_missing_metadata_is_null_without_losing_body(tmp_path, text):
    path = tmp_path.resolve() / "report.md"
    path.write_text(text, encoding="utf-8")
    result = read(path)
    assert result.metadata_label is None
    assert result.blocks


def test_crlf_hash_is_from_same_raw_read_and_service_is_read_only(tmp_path):
    path = tmp_path.resolve() / "report.md"
    raw = (HEADER + "## 正文\n\n原文\n").replace("\n", "\r\n").encode()
    path.write_bytes(raw)
    before = path.stat()
    result = read(path)
    assert result.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert result.metadata_label == "第一版 · 2026-11-20 · 已审定"
    assert path.read_bytes() == raw and path.stat().st_mtime_ns == before.st_mtime_ns


def test_explicit_draft_metadata_never_becomes_approved(tmp_path):
    path = tmp_path.resolve() / "report.md"
    path.write_text(HEADER.replace("已审定", "草稿"), encoding="utf-8")
    assert read(path).metadata_label == "第一版 · 2026-11-20 · 草稿"


@pytest.mark.parametrize("depth", [31, 65, 512])
def test_deep_input_fails_instead_of_succeeding_without_tail(depth):
    with pytest.raises(ServiceError) as error:
        parse("> " * depth + "唯一深层正文")
    assert error.value.issues[0].code == "report_too_complex"


def test_inline_nesting_cannot_fall_back_to_text_that_exposes_link_destination():
    with pytest.raises(ServiceError) as error:
        parse("[" * 129 + "可见](file:///隐藏)")
    assert error.value.issues[0].code == "report_too_complex"


def test_depth_and_node_limits_accept_boundary_and_refuse_overflow():
    assert texts(parse("> " * 30 + "最深正文")) == "最深正文"
    boundary = "字\n\n" * 25_000
    assert len(parse(boundary)) == 25_000
    with pytest.raises(ServiceError) as error:
        parse(boundary + "---\n")
    assert error.value.issues[0].code == "report_too_complex"


def test_unknown_parser_tokens_fail_explicitly(monkeypatch):
    module = implementation("report_parser")
    from markdown_it import MarkdownIt
    from markdown_it.token import Token

    monkeypatch.setattr(MarkdownIt, "parse", lambda *args: [Token("unknown", "", 0)])
    with pytest.raises(ServiceError) as error:
        module.parse_report("不能丢掉")
    assert error.value.issues[0].code == "report_invalid"


@pytest.mark.parametrize("source", ["0. 起始编号不能变成一", "正文\0不能替换丢失"])
def test_unsupported_values_do_not_silently_change_the_report(source):
    with pytest.raises(ServiceError) as error:
        parse(source)
    assert error.value.issues[0].code == "report_invalid"


def test_report_byte_limit_uses_utf8_bytes_before_parsing(tmp_path):
    path = tmp_path.resolve() / "report.md"
    path.write_bytes(b"a" * (1024 * 1024))
    assert read(path).blocks
    path.write_bytes(b"a" * (1024 * 1024) + b"b")
    with pytest.raises(ServiceError) as error:
        read(path)
    assert error.value.issues[0].code == "report_too_large"
    with pytest.raises(ServiceError):
        parse("字" * 350_000)


@pytest.mark.parametrize(
    "kind", ["unset", "missing", "directory", "utf8", "empty", "file_link", "parent_link"]
)
def test_unavailable_reports_and_links_fail_without_exposing_paths(tmp_path, kind):
    root = tmp_path.resolve()
    path = root / "report.md"
    if kind == "unset":
        path = None
    elif kind == "directory":
        path.mkdir()
    elif kind == "utf8":
        path.write_bytes(b"\xff\xfe")
    elif kind == "empty":
        path.write_bytes(b"  \n")
    elif kind in {"file_link", "parent_link"}:
        actual = root / "actual"
        actual.mkdir()
        (actual / "report.md").write_text(HEADER, encoding="utf-8")
        if kind == "file_link":
            path.symlink_to(actual / "report.md")
        else:
            link = root / "linked"
            link.symlink_to(actual, target_is_directory=True)
            path = link / "report.md"
    with pytest.raises(ServiceError) as error:
        read(path)
    assert str(root) not in str(error.value)
    assert error.value.issues[0].code in {"report_unavailable", "report_invalid"}

"""提升主标题后只去重标题，保留元信息与正文的原始顺序。"""

import pytest

from novel2storyboard.server.report_service import ReportService


def test_unique_title_is_removed_after_metadata_is_computed(tmp_path):
    path = tmp_path / "报告.md"
    path.write_text("# 评测第一版\n\n- 日期：2026-11-20\n- 状态：已审定\n\n## 结论\n\n原文。\n")
    result = ReportService(path).read()
    assert result.title == "评测第一版"
    assert result.metadata_label == "第一版 · 2026-11-20 · 已审定"
    assert [block.kind for block in result.blocks] == ["list", "heading", "paragraph"]
    assert result.blocks[0].items[0][0].content[0].text == "日期：2026-11-20"
    assert result.blocks[0].items[1][0].content[0].text == "状态：已审定"
    assert result.blocks[1].level == 2
    assert result.blocks[2].content[0].text == "原文。"


@pytest.mark.parametrize(
    ("source", "kinds"),
    [
        ("# 没有元信息\n\n正文", ["paragraph"]),
        ("# 标题甲\n\n# 标题乙\n\n正文", ["heading", "heading", "paragraph"]),
        ("没有一级标题\n\n## 二级标题", ["paragraph", "heading"]),
    ],
)
def test_ambiguous_titles_are_not_silently_removed(tmp_path, source, kinds):
    path = tmp_path / "报告.md"
    path.write_text(source)
    result = ReportService(path).read()
    assert result.metadata_label is None
    assert [block.kind for block in result.blocks] == kinds

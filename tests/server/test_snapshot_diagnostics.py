from pathlib import Path

import pytest
from pydantic import BaseModel

from novel2storyboard.pipeline.store import RunStore, board_key
from novel2storyboard.schema import EpisodeDocument
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.snapshot_checks import clean_diagnostics, diagnostic, issue_view

EXAMPLE = Path(__file__).resolve().parents[2] / "desktop/packaging/examples/webnovel"
HIDDEN = "历史提示含内部信息，已隐藏，请重新检查对应产物。"


@pytest.mark.parametrize(
    "unsafe",
    [
        "历史失败：authorization=虚构凭证",
        "历史失败：session_token=虚构凭证",
        "检测到API KEY: 示例字符串",
        "历史失败：C:\\虚构目录\\运行.json",
        "带有\x1f控制符的提示",
        "Internal failure in old run",
        "",
        "旧提示" + "🎬" * 2047,
    ],
)
def test_diagnostic_replaces_messages_unsafe_for_the_desktop(unsafe: str):
    assert diagnostic(unsafe) == HIDDEN


def test_diagnostic_preserves_safe_chinese_and_line_breaks():
    message = "第 1 场需要检查。\n对应情节点 P01-02。"
    assert diagnostic(message) == message


@pytest.mark.parametrize(
    "where",
    ["/Users/虚构/n1/ch01", "n1/ch01/../../secret", "n1/ch01." + "a" * 260],
)
def test_issue_hides_unsafe_or_overlong_position_and_code(where: str):
    result = issue_view(ValidationIssue("Bad Code", where, "旧结果需要核对。"))
    assert result.code == "validation_issue"
    assert result.where == "review1"
    assert result.message == "旧结果需要核对。"


def test_issue_retains_relative_field_position_under_chinese_label():
    issue = ValidationIssue(
        "invalid_id", "第 1 章的理解结果：n1/ch01.plot_points[0]", "情节点的编号不一致。"
    )
    result = issue_view(issue).model_dump()
    assert result == {
        "code": "invalid_id",
        "where": "n1/ch01.plotPoints[0]",
        "message": "情节点的编号不一致。",
    }


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("第 2 章的理解结果：整体", "n1/ch02"),
        ("第 2 章的理解结果：plot_points[0]", "n1/ch02.plotPoints[0]"),
        ("设定库草稿：characters[1]", "n2/bible_draft.characters[1]"),
        ("分集计划", "n3/plan_draft"),
    ],
)
def test_issue_maps_core_labels_to_draft_locations(label: str, expected: str):
    issue = ValidationIssue("invalid_id", label, "请检查这一处。")
    assert issue_view(issue).model_dump()["where"] == expected


def test_clean_diagnostics_reaches_nested_shots_without_editing_story_text():
    board = RunStore(EXAMPLE).read(board_key("E01"), EpisodeDocument)
    shot = board.episode.scenes[0].shots[0]
    author_text = "他保存网址 https://example.invalid/story 和 C:\\虚构目录。"
    shot.action = author_text
    shot.issues = ["内部错误：authorization=虚构凭证", "需要编辑这个镜头。"]

    class SceneView(BaseModel):
        board: EpisodeDocument
        summary: str

    projection = clean_diagnostics(
        {
            "shots": [SceneView(board=board, summary=author_text)],
            "legacyWarnings": ["internal warning"],
            "staleReason": "历史错误：api-key: 虚构凭证",
        }
    )
    assert projection["legacyWarnings"] == [HIDDEN]
    assert projection["staleReason"] == HIDDEN
    cleaned_scene = projection["shots"][0]
    cleaned_shot = cleaned_scene["board"]["episode"]["scenes"][0]["shots"][0]
    assert cleaned_shot["issues"] == [HIDDEN, "需要编辑这个镜头。"]
    assert cleaned_shot["action"] == cleaned_scene["summary"] == author_text
    assert shot.issues[0] == "内部错误：authorization=虚构凭证"

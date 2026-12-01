from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.feedback import format_issues


def test_format_issues_lines():
    issues = [
        ValidationIssue("invalid_value", "scenes[0].shots[1].keyframe", "不能为空"),
        ValidationIssue("invalid_json", "", "不是合法的 JSON"),
    ]
    assert format_issues(issues).splitlines() == [
        "- scenes[0].shots[1].keyframe：不能为空",
        "- 整体：不是合法的 JSON",
    ]


def test_format_issues_respects_limit():
    issues = [ValidationIssue("invalid_value", f"a[{i}]", "不能为空") for i in range(25)]
    lines = format_issues(issues, limit=20).splitlines()
    assert len(lines) == 21
    assert lines[19] == "- a[19]：不能为空"
    assert "另有 5 条" in lines[20]


def test_format_issues_empty():
    assert format_issues([]) == ""

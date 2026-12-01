import json
import re
from pathlib import Path

import pytest
from pydantic import Field

from novel2storyboard.schema.common import StrictModel
from novel2storyboard.schema.parse import ValidationIssue, parse_episode_json, parse_json_as

FIXTURES = Path(__file__).parent.parent / "fixtures"
SHOT_PATH = "episode.scenes[0].shots[0]"


def example_text(mutate=None) -> str:
    d = json.loads((FIXTURES / "example_episode.json").read_text(encoding="utf-8"))
    if mutate:
        mutate(d)
    return json.dumps(d, ensure_ascii=False)


def shot(d: dict) -> dict:
    return d["episode"]["scenes"][0]["shots"][0]


def has_chinese(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)


def looks_english(text: str) -> bool:
    """连续三个英文单词，说明走了 Pydantic 的英文原始说明，没有翻译成中文。"""
    return re.search(r"[A-Za-z]+ [A-Za-z]+ [A-Za-z]+", text) is not None


def issues_for(mutate) -> list[ValidationIssue]:
    doc, issues = parse_episode_json(example_text(mutate))
    assert doc is None
    return issues


def test_valid_example_parses():
    doc, issues = parse_episode_json(example_text())
    assert doc is not None and issues == []
    assert doc.episode.episode_id == "E01"


def test_broken_json():
    doc, issues = parse_episode_json("{不是 JSON")
    assert doc is None
    assert issues[0].code == "invalid_json"
    assert has_chinese(issues[0].message)


def test_json_that_is_not_an_object():
    doc, issues = parse_episode_json("[]")
    assert doc is None
    assert issues[0].code == "invalid_value"


def test_invalid_choice_lists_all_valid_codes():
    issue = issues_for(lambda d: shot(d).update(shot_size="特写"))[0]
    assert issue.code == "invalid_choice"
    assert issue.where == f"{SHOT_PATH}.shot_size"
    assert "特写" in issue.message
    for code in ["extreme_long", "long", "medium", "close", "close_up"]:
        assert code in issue.message


def test_wrong_schema_version_is_invalid_choice():
    def mutate(d):
        d["schema_version"] = "0.2"

    issue = issues_for(mutate)[0]
    assert issue.code == "invalid_choice"
    assert issue.where == "schema_version"
    assert "0.1" in issue.message


def test_missing_and_unknown_fields():
    def mutate(d):
        del shot(d)["keyframe"]
        shot(d)["prompt"] = "x"

    issues = issues_for(mutate)
    by_code = {i.code: i for i in issues}
    assert set(by_code) == {"missing_field", "unknown_field"}
    assert by_code["missing_field"].where == f"{SHOT_PATH}.keyframe"
    assert "keyframe" in by_code["missing_field"].message
    assert by_code["unknown_field"].where == f"{SHOT_PATH}.prompt"


def test_custom_rule_message_is_passed_through():
    def mutate(d):
        shot(d)["dialogues"][0]["speaker_id"] = None

    issue = issues_for(mutate)[0]
    assert issue.code == "invalid_value"
    assert issue.where == f"{SHOT_PATH}.dialogues[0]"
    assert "必须填写 speaker_id" in issue.message


def test_common_constraint_messages_are_translated():
    def mutate(d):
        shot(d)["duration_sec"] = 0
        shot(d)["summary"] = "字" * 31
        shot(d)["action"] = " "

    by_where = {i.where: i.message for i in issues_for(mutate)}
    assert "大于或等于 1" in by_where[f"{SHOT_PATH}.duration_sec"]
    assert "30" in by_where[f"{SHOT_PATH}.summary"]
    assert "不能为空" in by_where[f"{SHOT_PATH}.action"]


def test_all_messages_contain_chinese():
    def mutate(d):
        s = shot(d)
        s["shot_size"] = "特写"
        del s["keyframe"]
        s["prompt"] = "x"
        s["duration_sec"] = 0
        s["order"] = "abc"
        s["source_ref"]["paragraphs"] = [3]
        d["episode"]["scenes"][0]["time_of_day"] = 5

    issues = issues_for(mutate)
    assert len(issues) == 7
    assert all(has_chinese(i.message) for i in issues)
    assert not any(looks_english(i.message) for i in issues)


def test_type_errors_are_explained_in_chinese():
    # 大模型常见的类型错误：数字写成文字、列表写成一句话、列表写成 null
    def mutate(d):
        s = shot(d)
        s["order"] = "abc"
        s["duration_sec"] = "六秒"
        s["characters"] = "林晚"
        s["dialogues"] = None
        s["edited_by_human"] = "也许"
        s["source_ref"]["paragraphs"] = [1, 2, 3]

    by_where = {i.where: i.message for i in issues_for(mutate)}
    assert "整数" in by_where[f"{SHOT_PATH}.order"]
    assert "数字" in by_where[f"{SHOT_PATH}.duration_sec"]
    assert "列表" in by_where[f"{SHOT_PATH}.characters"]
    assert "列表" in by_where[f"{SHOT_PATH}.dialogues"]
    assert "true 或 false" in by_where[f"{SHOT_PATH}.edited_by_human"]
    assert "最多" in by_where[f"{SHOT_PATH}.source_ref.paragraphs"]
    assert not any("Input should" in message for message in by_where.values())


def test_top_level_must_be_an_object():
    _, issues = parse_episode_json("[]")
    assert "对象" in issues[0].message


def test_saved_document_can_be_loaded_back_unchanged():
    # 每个节点的输出都要落盘再读回，写出去和读回来必须完全一致
    doc, _ = parse_episode_json(example_text())
    reloaded, issues = parse_episode_json(doc.model_dump_json())
    assert issues == []
    assert reloaded == doc


def raw_example(old: str, new: str) -> str:
    """直接改 JSON 文本，用来构造 json.dumps 写不出来的内容。"""
    text = (FIXTURES / "example_episode.json").read_text(encoding="utf-8")
    assert old in text
    return text.replace(old, new)


def test_infinite_number_is_rejected_with_chinese_message():
    doc, issues = parse_episode_json(raw_example('"duration_sec": 6', '"duration_sec": 1e999'))
    assert doc is None
    assert issues[0].where == f"{SHOT_PATH}.duration_sec"
    assert "有限" in issues[0].message


def test_overlong_number_does_not_raise():
    # 大模型“复读”故障：把同一个数字重复输出几千遍
    doc, issues = parse_episode_json(raw_example('"order": 5', '"order": ' + "1" * 5000))
    assert doc is None
    assert issues[0].code == "invalid_json"
    assert has_chinese(issues[0].message)


def test_deeply_nested_json_does_not_raise():
    doc, issues = parse_episode_json("[" * 100000)
    assert doc is None
    assert issues[0].code == "invalid_json"


def test_empty_optional_text_tells_model_to_use_null():
    # 只说“不能为空”会诱导模型编造一个值，比如编一个不存在的服饰编号
    issue = issues_for(lambda d: shot(d)["characters"][0].update(outfit_id=""))[0]
    assert issue.where == f"{SHOT_PATH}.characters[0].outfit_id"
    assert "null" in issue.message


def test_number_given_for_schema_version_shows_the_quotes():
    def mutate(d):
        d["schema_version"] = 0.1

    assert '可选值："0.1"' in issues_for(mutate)[0].message


def test_given_value_is_shown_in_json_style_not_python_style():
    message = issues_for(lambda d: shot(d).update(dialogues=None))[0].message
    assert "null" in message
    assert "None" not in message


def test_every_translated_constraint_has_a_chinese_message():
    def mutate(d):
        s = shot(d)
        s["order"] = 5.5  # 整数填成小数
        s["summary"] = "字" * 31  # 文本过长
        s["source_ref"]["chapter"] = 0  # 小于下限
        s["source_ref"]["paragraphs"] = [1, 2, 3]  # 列表过长
        s["characters"][0] = "林晚"  # 该填对象却填了文字
        d["episode"]["source_chapters"] = []  # 列表过短

    issues = issues_for(mutate)
    by_where = {i.where: i.message for i in issues}
    assert len(issues) == 6
    assert "整数" in by_where[f"{SHOT_PATH}.order"]
    # 写出现在多长、要删多少：模型数不准中文字数，只说上限时常常原样交回（devlog #45）
    assert (
        by_where[f"{SHOT_PATH}.summary"]
        == "长度不能超过 30 个字，现在是 31 个字，请至少删掉 1 个字"
    )
    assert by_where[f"{SHOT_PATH}.source_ref.chapter"] == "必须大于或等于 1"
    assert by_where[f"{SHOT_PATH}.source_ref.paragraphs"] == "最多只能有 2 项"
    assert "对象" in by_where[f"{SHOT_PATH}.characters[0]"]
    assert by_where["episode.source_chapters"] == "至少需要 1 项"
    assert not any(looks_english(message) for message in by_where.values())


def test_missing_list_item_is_numbered_from_1():
    def mutate(d):
        shot(d)["source_ref"]["paragraphs"] = [3]

    issue = issues_for(mutate)[0]
    assert issue.where == f"{SHOT_PATH}.source_ref.paragraphs[1]"
    assert issue.message == "缺少第 2 项"


# ---- 通用解析函数：任何数据模型都能用，流水线各节点的草稿靠它解析 ----


class _Note(StrictModel):
    title: str
    stars: int


def test_parse_json_as_works_for_any_model():
    note, issues = parse_json_as(_Note, '{"title": "标题", "stars": 3}')
    assert note == _Note(title="标题", stars=3) and issues == []
    note, issues = parse_json_as(_Note, '{"title": "标题"}')
    assert note is None
    assert [(i.code, i.where) for i in issues] == [("missing_field", "stars")]


@pytest.mark.parametrize("fence", ["```json\n{}\n```", "```\n{}\n```", "  ```json\n{}\n```  \n"])
def test_code_fence_is_stripped(fence):
    doc, issues = parse_episode_json(fence.replace("{}", example_text()))
    assert issues == []
    assert doc is not None


def test_text_around_json_gets_clear_hint():
    doc, issues = parse_episode_json("好的，结果如下：" + example_text())
    assert doc is None
    assert issues[0].code == "invalid_json"
    assert "不要加代码围栏或解释文字" in issues[0].message


def test_empty_required_text_must_not_suggest_null():
    # 《阿Q正传》试跑（devlog #21）：情节点地点必填，反馈却建议“填 null 或删除”，
    # 模型照做后又被退回，3 次用尽后降级
    issue = issues_for(lambda d: shot(d).update(summary=""))[0]
    assert issue.where == f"{SHOT_PATH}.summary"
    assert "必填" in issue.message
    assert "请填 null" not in issue.message and "删除这个字段" not in issue.message


def test_empty_required_text_inside_list_of_nested_models():
    from novel2storyboard.pipeline.nodes.n1_understand import UnderstandingDraft

    point = {
        "summary": "",  # 情节点的一句话摘要是必填的
        "paragraphs": [1, 2],
        "importance": "core",
        "characters": [],
        "location": "未庄",
    }
    text = json.dumps(
        {
            "summary": "梗概",
            "plot_points": [point],
            "character_mentions": [],
            "location_mentions": [],
        },
        ensure_ascii=False,
    )
    _, issues = parse_json_as(UnderstandingDraft, text)
    summary = [i for i in issues if i.where == "plot_points[0].summary"]
    assert summary and "必填" in summary[0].message
    assert "请填 null" not in summary[0].message


class _Bounded(StrictModel):
    at_most: int = Field(le=5)
    below: float = Field(lt=10)


def test_upper_bound_messages_are_chinese_with_limit():
    _, issues = parse_json_as(_Bounded, '{"at_most": 6, "below": 10}')
    by_where = {i.where: i.message for i in issues}
    assert by_where["at_most"] == "必须小于或等于 5"
    assert by_where["below"] == "必须小于 10"
    assert not any(looks_english(message) for message in by_where.values())

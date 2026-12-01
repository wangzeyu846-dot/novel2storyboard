import json

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n1_understand import (
    ChapterUnderstanding,
    UnderstandingDraft,
    assemble_understanding,
    check_understanding,
    fallback_understanding,
    n1_input,
    run_n1,
)
from novel2storyboard.schema import PLACEHOLDER, parse_json_as


def draft_from(data: dict) -> UnderstandingDraft:
    return UnderstandingDraft.model_validate(data)


def codes(data: dict, chapter) -> set[str]:
    return {i.code for i in check_understanding(draft_from(data), chapter).issues}


def test_valid_reply_passes_and_gets_ids(source, reply_data):
    chapter = source.chapter(1)
    draft = draft_from(reply_data("n1_ch01"))
    result = check_understanding(draft, chapter)
    assert result.issues == [] and result.warnings == []
    understanding = assemble_understanding(draft, chapter)
    assert [p.plot_point_id for p in understanding.plot_points] == [
        "P01-01",
        "P01-02",
        "P01-03",
        "P01-04",
    ]
    assert {p.chapter for p in understanding.plot_points} == {1}
    assert understanding.chapter == 1 and understanding.degraded is False
    assert understanding.format_version == "0.1"


def test_assembled_result_can_be_rechecked(source, reply_data):
    # 审核点 1 要对作者改过的结果重新做同样的检查
    chapter = source.chapter(2)
    understanding = assemble_understanding(draft_from(reply_data("n1_ch02")), chapter)
    assert check_understanding(understanding, chapter).issues == []


def test_paragraph_out_of_range_is_an_issue(source, reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][3]["paragraphs"] = [7, 9]  # 第 1 章只有 8 段
    issues = check_understanding(draft_from(data), source.chapter(1)).issues
    assert [i.code for i in issues] == ["paragraph_out_of_range"]
    assert issues[0].where == "plot_points[3].paragraphs"
    assert "8" in issues[0].message


def test_reversed_paragraph_range_is_an_issue(source, reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][0]["paragraphs"] = [3, 1]
    assert "paragraph_out_of_range" in codes(data, source.chapter(1))


def test_plot_points_must_follow_source_order(source, reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][0], data["plot_points"][2] = data["plot_points"][2], data["plot_points"][0]
    assert codes(data, source.chapter(1)) == {"plot_points_out_of_order"}


def test_character_or_location_not_in_mentions_is_an_issue(source, reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][0]["characters"] = ["林晚", "路人甲"]
    data["plot_points"][1]["location"] = "不存在的地方"
    issues = check_understanding(draft_from(data), source.chapter(1)).issues
    assert [i.code for i in issues] == ["unknown_name", "unknown_name"]
    assert "路人甲" in issues[0].message and "不存在的地方" in issues[1].message


def test_character_can_be_referred_to_by_alias(source, reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][1]["characters"] = ["太太", "管家"]
    assert codes(data, source.chapter(1)) == set()


def test_uncovered_stretch_is_a_warning_not_an_issue(source, reply_data):
    chapter = source.chapter(2).model_copy(deep=True)
    data = reply_data("n1_ch02")
    data["plot_points"] = data["plot_points"][:1]  # 只覆盖第 1～2 段，后面 8 段没有覆盖
    assert check_understanding(draft_from(data), chapter).warnings == []
    extra = [p.model_copy(update={"index": p.index + 10}) for p in chapter.paragraphs[:4]]
    longer = chapter.model_copy(update={"paragraphs": [*chapter.paragraphs, *extra]})
    result = check_understanding(draft_from(data), longer)
    assert result.issues == []
    assert len(result.warnings) == 1 and "第 3～14 段" in result.warnings[0]


def test_draft_with_plot_point_id_is_rejected(reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][0]["plot_point_id"] = "P99-99"
    draft, issues = parse_json_as(UnderstandingDraft, json.dumps(data, ensure_ascii=False))
    assert draft is None
    assert [(i.code, i.where) for i in issues] == [
        ("unknown_field", "plot_points[0].plot_point_id")
    ]


def test_fallback_is_one_core_point_covering_the_chapter(source):
    understanding = fallback_understanding(source.chapter(2), ["连续 3 次输出不合格"])
    assert understanding.degraded is True
    assert understanding.issues == ["连续 3 次输出不合格"]
    [point] = understanding.plot_points
    assert (point.plot_point_id, point.paragraphs, point.importance) == ("P02-01", (1, 10), "core")
    assert point.summary == PLACEHOLDER
    assert check_understanding(understanding, source.chapter(2)).issues == []


def test_n1_input_contains_exactly_what_the_node_reads(source):
    data = n1_input(source.chapter(1), ["林晚"])
    assert set(data) == {"chapter", "title", "paragraphs", "known_names"}
    assert data["paragraphs"][0] == {
        "index": 1,
        "text": "雨从傍晚下到深夜，顾家老宅的屋檐一直在滴水。",
    }


def test_run_n1_passes_first_time(source, config, reply_text):
    llm = FakeLLM({"n1": [reply_text("n1_ch01")]})
    understanding, outcome = run_n1(source.chapter(1), [], llm, config)
    assert isinstance(understanding, ChapterUnderstanding)
    assert not understanding.degraded and not outcome.exhausted
    assert "雨从傍晚下到深夜" in llm.calls[0][1][1]["content"]


def test_run_n1_retries_then_falls_back(source, config):
    llm = FakeLLM({"n1": ["不是 JSON"] * 3})
    understanding, outcome = run_n1(source.chapter(1), [], llm, config)
    assert len(llm.calls) == 3 and outcome.exhausted
    assert understanding.degraded is True
    assert understanding.plot_points[0].paragraphs == (1, 8)
    assert any("不是合法的 JSON" in issue for issue in understanding.issues)


def test_prompt_mentions_every_draft_field(assert_prompt_covers):
    assert_prompt_covers("n1", UnderstandingDraft)


def test_plot_point_without_location_passes(source, reply_data):
    # 议论、回忆、心理活动这类情节点没有具体场景（ADR-015，《阿Q正传》第 1 章“序”）
    chapter = source.chapter(1)
    data = reply_data("n1_ch01")
    data["plot_points"][0]["location"] = None
    del data["plot_points"][1]["location"]
    draft = draft_from(data)
    assert check_understanding(draft, chapter).issues == []
    understanding = assemble_understanding(draft, chapter)
    assert understanding.plot_points[0].location is None
    assert understanding.plot_points[1].location is None
    # 审核点 1 会对存盘结果重查一遍
    assert check_understanding(understanding, chapter).issues == []


def test_empty_location_feedback_suggests_null(reply_data):
    data = reply_data("n1_ch01")
    data["plot_points"][0]["location"] = ""
    _, issues = parse_json_as(UnderstandingDraft, json.dumps(data, ensure_ascii=False))
    assert [i.where for i in issues] == ["plot_points[0].location"]
    assert "请填 null" in issues[0].message


def test_prompt_explains_plot_points_without_location():
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n1")
    assert version >= 3
    assert "没有具体场景" in prompt and "null" in prompt


def test_missing_location_is_added_to_mentions_by_program(source, reply_data):
    """情节点用了地点表里没有的地名，程序补进地点表，不再让模型重试（ADR-022）。"""
    from novel2storyboard.pipeline.nodes.n1_understand import add_missing_locations

    data = reply_data("n1_ch01")
    data["plot_points"][0]["location"] = "城西旧码头"
    data["plot_points"][1]["location"] = "城西旧码头"
    draft, notes = add_missing_locations(draft_from(data), source.chapter(1))
    names = [m.name for m in draft.location_mentions]
    assert names.count("城西旧码头") == 1
    added = next(m for m in draft.location_mentions if m.name == "城西旧码头")
    assert added.description_quotes == []
    assert check_understanding(draft, source.chapter(1)).issues == []
    assert len(notes) == 1 and "城西旧码头" in notes[0]


def test_nothing_to_add_leaves_draft_alone(source, reply_data):
    from novel2storyboard.pipeline.nodes.n1_understand import add_missing_locations

    draft = draft_from(reply_data("n1_ch01"))
    assert add_missing_locations(draft, source.chapter(1)) == (draft, [])


def test_unknown_character_is_still_sent_back(source, reply_data):
    """人物名关系到角色卡，叫法不对会建出两张卡，所以不自动补，仍让模型改。"""
    from novel2storyboard.pipeline.nodes.n1_understand import add_missing_locations

    data = reply_data("n1_ch01")
    data["plot_points"][0]["characters"] = ["林晚", "路人甲"]
    draft, _ = add_missing_locations(draft_from(data), source.chapter(1))
    assert [i.code for i in check_understanding(draft, source.chapter(1)).issues] == [
        "unknown_name"
    ]

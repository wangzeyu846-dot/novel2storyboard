from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n1_understand import fallback_understanding
from novel2storyboard.pipeline.nodes.n2_bible import (
    BibleReply,
    assemble_bible,
    check_bible,
    fallback_bible,
    n2_input,
    resolve_character,
    resolve_location,
    run_n2,
    to_story_bible,
)
from novel2storyboard.schema import PLACEHOLDER, ProjectSettings, StoryBible


def reply_from(data: dict) -> BibleReply:
    return BibleReply.model_validate(data)


def codes(data: dict, understandings) -> list[str]:
    return [i.code for i in check_bible(reply_from(data), understandings).issues]


def test_valid_reply_passes_and_gets_ids(understandings, reply_data):
    reply = reply_from(reply_data("n2"))
    assert check_bible(reply, understandings).issues == []
    draft = assemble_bible(reply)
    assert [c.character_id for c in draft.characters] == ["C01", "C02", "C03"]
    assert [loc.location_id for loc in draft.locations] == ["L01", "L02", "L03", "L04"]
    assert draft.format_version == "0.1" and draft.degraded is False
    assert check_bible(draft, understandings).issues == []  # 审核点 1 重查用


def test_mention_matched_by_alias_counts_as_assigned(understandings, reply_data):
    data = reply_data("n2")
    data["characters"][2]["name"] = "陈管家"
    data["characters"][2]["aliases"] = ["陈伯", "管家"]
    assert codes(data, understandings) == []


def test_mention_assigned_through_its_own_alias(understandings, reply_data):
    # 线索“陈伯”自带别名“管家”；卡片只写了“管家”这个称呼，也算有归属
    # 只用第 1 章：第 3 章里“陈伯”那条线索没有带别名
    data = reply_data("n2")
    data["characters"][2]["name"] = "管家"
    data["characters"][2]["aliases"] = []
    assert codes(data, understandings[:1]) == []
    assert codes(data, understandings) == ["unassigned_mention"]


def test_ignored_name_counts_as_assigned(understandings, reply_data):
    data = reply_data("n2")
    del data["characters"][2]
    assert codes(data, understandings) == ["unassigned_mention"]
    data["ignored_names"] = [{"name": "陈伯", "reason": "戏份很少，不单独建卡"}]
    assert codes(data, understandings) == []


def test_location_can_be_ignored(understandings, reply_data):
    data = reply_data("n2")
    del data["locations"][3]
    data["ignored_names"] = [{"name": "顾家老宅卧室", "reason": "并入别的场景"}]
    assert codes(data, understandings) == []


def test_unassigned_location_is_an_issue(understandings, reply_data):
    data = reply_data("n2")
    del data["locations"][3]
    issues = check_bible(reply_from(data), understandings).issues
    assert [i.code for i in issues] == ["unassigned_mention"]
    assert "顾家老宅卧室" in issues[0].message


def test_duplicate_names_are_issues(understandings, reply_data):
    data = reply_data("n2")
    data["characters"].append(dict(data["characters"][0]))
    data["locations"].append(dict(data["locations"][0]))
    assert codes(data, understandings) == ["duplicate_name", "duplicate_name"]


def test_needs_at_least_one_location(reply_data):
    import pytest
    from pydantic import ValidationError

    data = reply_data("n2")
    data["locations"] = []
    with pytest.raises(ValidationError):
        reply_from(data)


def test_resolve_names_to_ids(understandings, reply_data):
    draft = assemble_bible(reply_from(reply_data("n2")))
    assert resolve_character(draft, "林晚") == "C01"
    assert resolve_character(draft, "先生") == "C02"
    assert resolve_character(draft, "路人") is None
    assert resolve_location(draft, "书房") == "L03"


def test_fallback_covers_every_mentioned_name_and_location(understandings):
    draft = fallback_bible(understandings, ["原因"])
    assert draft.degraded is True and draft.issues == ["原因"]
    assert [c.name for c in draft.characters] == ["林晚", "陈伯", "顾川"]
    assert {c.appearance for c in draft.characters} == {PLACEHOLDER}
    assert {c.role for c in draft.characters} == {"minor"}
    assert "太太" in draft.characters[0].aliases
    assert [loc.name for loc in draft.locations] == [
        "顾家老宅玄关",
        "顾家老宅走廊",
        "顾家老宅书房",
        "顾家老宅卧室",
    ]
    assert check_bible(draft, understandings).issues == []


def test_fallback_adds_placeholder_location_when_none_mentioned(source):
    degraded_chapters = [fallback_understanding(c, ["x"]) for c in source.chapters]
    draft = fallback_bible(degraded_chapters, ["原因"])
    assert draft.characters == []
    assert [loc.name for loc in draft.locations] == [PLACEHOLDER]
    assert check_bible(draft, degraded_chapters).issues == []


def test_to_story_bible_is_valid_and_drops_draft_only_fields(reply_data):
    draft = assemble_bible(reply_from(reply_data("n2")))
    bible = to_story_bible(draft, ProjectSettings())
    assert isinstance(bible, StoryBible) and bible.schema_version == "0.1"
    assert bible.characters[0].character_id == "C01"
    assert bible.characters[0].default_outfit == "米白色针织开衫，浅色长裙"
    dumped = bible.model_dump()
    assert "appearance_basis" not in dumped["characters"][0]
    assert "aliases" not in dumped["locations"][0]
    assert StoryBible.model_validate(dumped) == bible


def test_n2_input_merges_mentions_from_all_chapters(understandings):
    data = n2_input(understandings)
    assert set(data) == {"character_mentions", "location_mentions"}
    assert [m["chapter"] for m in data["character_mentions"]].count(1) == 3
    assert "plot_points" not in str(data)


def test_run_n2_passes_and_falls_back(understandings, source, config, reply_text):
    draft, outcome = run_n2(understandings, source, FakeLLM({"n2": [reply_text("n2")]}), config)
    assert not draft.degraded and not outcome.exhausted
    draft, outcome = run_n2(understandings, source, FakeLLM({"n2": ["{}"] * 3}), config)
    assert draft.degraded and outcome.exhausted and len(outcome.attempts) == 3


def test_prompt_mentions_every_draft_field(assert_prompt_covers):
    assert_prompt_covers("n2", BibleReply)


def test_story_bible_gets_the_builtin_crowd_card(reply_data):
    """作者确认审核点 1、转成正式设定库时，程序加上内置路人卡（ADR-023）。"""
    from novel2storyboard.schema import CROWD_CHARACTER_ID, crowd_character

    draft = assemble_bible(reply_from(reply_data("n2")))
    bible = to_story_bible(draft, ProjectSettings())
    assert bible.characters[-1] == crowd_character()
    assert [c.character_id for c in bible.characters].count(CROWD_CHARACTER_ID) == 1


def test_model_may_not_create_extra_cards(understandings, reply_data):
    """群众类型只给内置路人卡用；模型自己建会和它重复，出图时也分不清该不该套长相。"""
    data = reply_data("n2")
    data["characters"][1]["role"] = "extra"
    assert "reserved_role" in codes(data, understandings)

import pytest

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n4_script import (
    ScriptReply,
    assemble_script,
    check_script,
    fallback_script,
    max_line_chars,
    n4_input,
    run_n4,
)
from novel2storyboard.schema import PLACEHOLDER


def reply_from(data: dict) -> ScriptReply:
    return ScriptReply.model_validate(data)


def line(data: dict, scene: int, index: int) -> dict:
    return data["scenes"][scene]["lines"][index]


def issues_of(data, ctx):
    return check_script(reply_from(data), ctx).issues


def test_valid_reply_passes_and_gets_ids(n4_context, reply_data):
    reply = reply_from(reply_data("n4_E01"))
    assert check_script(reply, n4_context()).issues == []
    script = assemble_script(reply, "E01")
    assert [s.scene_id for s in script.scenes] == ["E01-S01", "E01-S02"]
    assert script.scenes[0].lines[0].line_id == "E01-L001"
    assert script.scenes[1].lines[0].line_id == "E01-L006"  # 一集之内连续编号
    assert script.line("E01-L008").text == "这封信，你打算瞒我到什么时候？"
    assert len(script.spoken_lines()) == 6
    assert script.episode_id == "E01" and script.format_version == "0.1"
    assert check_script(script, n4_context()).issues == []


def test_second_episode_reply_is_valid_too(n4_context, reply_data):
    assert issues_of(reply_data("n4_E02"), n4_context("E02")) == []


def test_unknown_location_character_and_plot_point(n4_context, reply_data):
    data = reply_data("n4_E01")
    data["scenes"][0]["location_id"] = "L99"
    line(data, 0, 2)["speaker_id"] = "C99"
    line(data, 0, 0)["plot_point_id"] = "P09-09"
    found = issues_of(data, n4_context())
    assert [i.code for i in found] == ["unknown_location", "unknown_plot_point", "unknown_speaker"]
    assert found[1].where == "scenes[0].lines[0].plot_point_id"


def test_plot_point_of_another_episode_is_rejected(n4_context, reply_data):
    data = reply_data("n4_E01")
    line(data, 1, 8)["plot_point_id"] = "P03-02"  # 属于第 2 集
    assert [i.code for i in issues_of(data, n4_context())] == ["unknown_plot_point"]


def test_merged_plot_point_may_be_referenced(n4_context, reply_data, plan):
    assert "P01-01" not in plan.episode("E01").plot_point_ids  # 它是被合并进来的
    data = reply_data("n4_E01")
    assert line(data, 0, 0)["plot_point_id"] == "P01-01"
    assert issues_of(data, n4_context()) == []


def test_every_kept_point_must_be_covered(n4_context, reply_data):
    data = reply_data("n4_E01")
    data["scenes"][1]["lines"] = data["scenes"][1]["lines"][:6]  # 去掉 P02-04 的全部内容
    found = issues_of(data, n4_context())
    assert [i.code for i in found] == ["uncovered_plot_point"]
    assert "P02-04" in found[0].message


def test_merged_point_need_not_be_covered(n4_context, reply_data):
    data = reply_data("n4_E01")
    del data["scenes"][0]["lines"][0]  # 唯一引用 P01-01 的一行
    assert issues_of(data, n4_context()) == []


@pytest.mark.parametrize("text", ["……", "？！"])
def test_spoken_line_must_have_speakable_chars(n4_context, reply_data, text):
    data = reply_data("n4_E01")
    line(data, 0, 4)["text"] = text
    assert [i.code for i in issues_of(data, n4_context())] == ["unspeakable_line"]


def test_line_too_long(n4_context, reply_data):
    data = reply_data("n4_E01")
    line(data, 0, 4)["text"] = "字" * 31
    found = issues_of(data, n4_context())
    assert [i.code for i in found] == ["line_too_long"]
    assert "30" in found[0].message
    line(data, 0, 4)["text"] = "字" * 30
    assert issues_of(data, n4_context()) == []


def test_action_line_may_be_long_and_must_not_have_speaker(n4_context, reply_data):
    data = reply_data("n4_E01")
    line(data, 0, 0)["text"] = "字" * 80
    assert issues_of(data, n4_context()) == []
    line(data, 0, 0)["speaker_id"] = "C01"
    assert [i.code for i in issues_of(data, n4_context())] == ["invalid_speaker"]


def test_speaker_rules_for_spoken_lines(n4_context, reply_data):
    data = reply_data("n4_E01")
    line(data, 0, 4)["speaker_id"] = None  # 对白没填说话人
    assert [i.code for i in issues_of(data, n4_context())] == ["invalid_speaker"]
    data = reply_data("n4_E02")
    line(data, 0, 3)["speaker_id"] = "C01"  # 旁白不能有说话人
    assert [i.code for i in issues_of(data, n4_context("E02"))] == ["invalid_speaker"]


def test_line_limit_follows_shot_duration_cap(n4_context, reply_data, config, bible):
    assert max_line_chars(config, bible) == 30
    short = bible.model_copy(deep=True)
    short.settings.max_shot_duration_sec = 5
    assert max_line_chars(config, short) == 20
    ctx = n4_context()
    ctx.max_line_chars = 20
    data = reply_data("n4_E01")
    line(data, 0, 4)["text"] = "字" * 21
    assert [i.code for i in issues_of(data, ctx)] == ["line_too_long"]


def test_dialogue_total_off_target_is_a_warning(n4_context, reply_data):
    result = check_script(reply_from(reply_data("n4_E01")), n4_context())
    assert result.issues == []
    assert len(result.warnings) == 1 and "台词" in result.warnings[0]  # 示例只有几十个字


def test_fallback_has_one_action_line_per_kept_point(n4_context, points_by_id):
    ctx = n4_context()
    script = fallback_script(ctx, points_by_id, ["原因"])
    assert script.degraded is True and script.issues == ["原因"]
    assert len(script.scenes) == 5  # 第 1 集保留了 5 个情节点
    first = script.scenes[0]
    assert first.location_id == "L01"
    [only] = first.lines
    assert only.type == "action" and only.plot_point_id == "P01-03"
    assert only.text.startswith(PLACEHOLDER) and "林晚在边柜上发现一封信" in only.text
    assert check_script(script, ctx).issues == []


def test_n4_input_has_source_text_but_no_appearance(n4_context, points_by_id, source):
    data = n4_input(n4_context("E02"), points_by_id, source)
    assert data["previous"]["hook"].startswith("顾川承诺")
    assert "先生一早出门了" in str(data["plot_points"])
    assert "泪痣" not in str(data)  # 外貌不给剧本节点
    assert data["max_line_chars"] == 30
    assert n4_input(n4_context("E01"), points_by_id, source)["previous"] is None


def test_run_n4_passes_and_falls_back(n4_context, points_by_id, source, config, reply_text):
    ctx = n4_context()
    llm = FakeLLM({"n4": [reply_text("n4_E01")]})
    script, outcome = run_n4(ctx, points_by_id, source, llm, config)
    assert not script.degraded and not outcome.exhausted
    script, outcome = run_n4(ctx, points_by_id, source, FakeLLM({"n4": ["{}"] * 3}), config)
    assert script.degraded and outcome.exhausted


def test_prompt_mentions_every_draft_field(assert_prompt_covers):
    assert_prompt_covers("n4", ScriptReply)


def test_prompt_forbids_acting_out_next_episode_from_hook():
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n4")
    assert version >= 3 and "只演本集" in prompt


def test_prompt_puts_narrator_commentary_in_narration():
    # 《阿Q正传》序言改编时，作者的议论被写成了阿Q的内心独白：“自传？我又不是他。”（devlog #30）
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n4")
    assert version >= 4
    assert "叙述者" in prompt and "narration" in prompt and "不要安到" in prompt


def test_prompt_sends_unnamed_speakers_to_crowd_card():
    """无名的人说话用内置路人卡，不借有名角色的卡（ADR-023）。"""
    from novel2storyboard.pipeline.repair import load_prompt

    version, text = load_prompt("n4")
    assert version >= 5 and "路人" in text and "C00" in text


# ---- 台词超过上限：只提示作者，并写明可以先删什么（ADR-026）----


def test_too_much_dialogue_warns_author_with_cut_order(n4_context, reply_data):
    from dataclasses import replace

    from novel2storyboard.pipeline.config import EpisodeTargets
    from novel2storyboard.pipeline.nodes.n4_script import N4

    # 自动删减验证过两轮：删多了丢线索，删少了进不了时长，所以只提示、不退回（devlog #64）
    assert N4.soft_check is None
    reply = reply_from(reply_data("n4_E01"))
    tight = replace(n4_context(), targets=EpisodeTargets(dialogue_chars=(1, 5)))
    result = check_script(reply, tight)
    assert result.issues == []
    [warning] = [w for w in result.warnings if "台词" in w and "上限" in w]
    assert "超过上限 5 字" in warning and "秒" in warning
    assert "寒暄" in warning and "推动剧情" in warning


def test_prompt_says_what_to_cut_first():
    # 网文剧本 97% 的台词来自原文，超长是原文对白太密，只能删（devlog #64）
    from novel2storyboard.pipeline.repair import load_prompt

    for node, minimum in (("n4", 6), ("baseline_episode", 3)):
        version, prompt = load_prompt(node)
        assert version >= minimum and "寒暄" in prompt and "推动剧情" in prompt, node
        # 交代新信息的内心独白曾被当成“重复”删掉（devlog #64）
        assert "新信息" in prompt and "不要删过头" in prompt, node

import json

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n5_storyboard import StoryboardReply
from novel2storyboard.pipeline.nodes.n6_assemble import (
    assemble_episode,
    check_storyboard,
    degrade,
    fallback_episode,
    run_n5,
)
from novel2storyboard.schema import SourceRef, validate_episode


def reply_from(data: dict) -> StoryboardReply:
    return StoryboardReply.model_validate(data)


def shots_of(doc):
    return [shot for scene in doc.episode.scenes for shot in scene.shots]


def raw_shots(data: dict, scene: int) -> list[dict]:
    return data["scenes"][scene]["shots"]


def text(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False)


def test_valid_reply_assembles_into_valid_episode(n5_context, reply_data, scripts, bible, source):
    doc = assemble_episode(reply_from(reply_data("n5_E01")), n5_context())
    assert validate_episode(doc, bible, source.source_index()) == []
    shots = shots_of(doc)
    assert [s.shot_id for s in shots][:4] == [
        "E01-S01-K01",
        "E01-S01-K02",
        "E01-S01-K03",
        "E01-S02-K01",
    ]
    assert [s.order for s in doc.episode.scenes[1].shots] == [1, 2, 3, 4, 5, 6]
    assert {s.status for s in shots} == {"draft"}
    assert not any(s.edited_by_human for s in shots) and all(s.issues == [] for s in shots)
    # 台词与剧本逐字相同、顺序相同、每句恰好一次
    assert [d.text for s in shots for d in s.dialogues] == [
        line.text for line in scripts["E01"].spoken_lines()
    ]
    line = doc.episode.scenes[1].shots[1].dialogues[0]
    assert (line.type, line.speaker_id, line.emotion) == ("dialogue", "C01", "压抑怒气")
    second = doc.episode.scenes[1]
    assert (second.scene_id, second.order, second.location_id, second.time_of_day) == (
        "E01-S02",
        2,
        "L03",
        "night",
    )


def test_source_ref_is_derived_from_plot_points(n5_context, reply_data):
    doc = assemble_episode(reply_from(reply_data("n5_E01")), n5_context())
    first, second = doc.episode.scenes
    assert first.shots[0].source_ref == SourceRef(chapter=1, paragraphs=(1, 3))  # P01-01
    assert first.shots[1].source_ref == SourceRef(chapter=1, paragraphs=(6, 6))  # P01-03
    assert second.shots[1].source_ref == SourceRef(chapter=2, paragraphs=(3, 4))  # P02-02
    assert second.shots[4].source_ref == SourceRef(chapter=2, paragraphs=(8, 10))  # P02-04


def test_source_chapters_title_synopsis_come_from_plan(n5_context, reply_data, plan):
    doc = assemble_episode(reply_from(reply_data("n5_E01")), n5_context())
    assert doc.episode.episode_id == "E01"
    assert doc.episode.source_chapters == [1, 2]
    assert doc.episode.title == "被隐瞒的信"
    assert doc.episode.synopsis == plan.episode("E01").synopsis
    assert doc.schema_version == "0.1"


def test_check_passes_with_target_warnings(n5_context, reply_data):
    result = check_storyboard(reply_from(reply_data("n5_E01")), n5_context())
    assert result.issues == []
    assert len(result.warnings) == 2  # 示例只有 9 个镜头、39 秒
    assert "9 个镜头" in result.warnings[0] and "39 秒" in result.warnings[1]


def test_cross_object_issue_points_back_to_draft_position(n5_context, reply_data):
    data = reply_data("n5_E01")
    raw_shots(data, 0)[1]["characters"][0]["character_id"] = "C99"
    issues = check_storyboard(reply_from(data), n5_context()).issues
    assert [(i.code, i.where) for i in issues] == [("unknown_character", "第 1 场第 2 个镜头")]


def test_short_duration_is_padded_to_speech_time(n5_context, reply_data):
    # 模型不会按“每秒 4 个字”算时长，《阿Q正传》10 集里 9 集为此重试（devlog #26）。
    # 能用代码保证的不交给模型：程序直接把时长补到念完台词所需（ADR-016）
    data = reply_data("n5_E01")
    raw_shots(data, 1)[4]["duration_sec"] = 2  # 19 个字约需 4.75 秒
    reply = reply_from(data)
    result = check_storyboard(reply, n5_context())
    assert result.issues == []
    assert any("补" in w and "1 个镜头" in w for w in result.warnings)
    shot = shots_of(assemble_episode(reply, n5_context()))[3 + 4]  # 第 1 场 3 个镜头之后
    assert shot.duration_sec == 5  # 向上取到半秒


def test_speech_beyond_max_shot_duration_is_still_an_issue(n5_context, reply_data, bible):
    # 补到上限也念不完，只能拆成多个镜头，这要模型来做
    data = reply_data("n5_E01")
    raw_shots(data, 1)[4]["duration_sec"] = 2
    ctx = n5_context()
    settings = ctx.bible.settings.model_copy(update={"max_shot_duration_sec": 4})
    ctx.bible = ctx.bible.model_copy(update={"settings": settings})
    issues = check_storyboard(reply_from(data), ctx).issues
    assert ("speech_exceeds_duration", "第 2 场第 5 个镜头") in [(i.code, i.where) for i in issues]


def test_coverage_issue_short_circuits(n5_context, reply_data):
    data = reply_data("n5_E01")
    raw_shots(data, 0)[1]["line_ids"] = ["E01-L002"]
    issues = check_storyboard(reply_from(data), n5_context()).issues
    assert [i.code for i in issues] == ["line_not_covered"]


def test_coverage_problem_degrades_whole_episode(n5_context, reply_data, scripts, bible, source):
    # 反目标：两个镜头引用同一句台词时，最终这句台词只能出现一次
    data = reply_data("n5_E01")
    raw_shots(data, 0)[2]["line_ids"] = ["E01-L003", "E01-L004", "E01-L005"]
    doc = degrade(text(data), [], n5_context())
    shots = shots_of(doc)
    assert len(shots) == 14 and {s.status for s in shots} == {"needs_human"}
    assert [d.text for s in shots for d in s.dialogues] == [
        line.text for line in scripts["E01"].spoken_lines()
    ]
    assert "对应关系有误" in shots[0].issues[1]
    assert validate_episode(doc, bible, source.source_index()) == []


def test_unparseable_reply_degrades_whole_episode(n5_context):
    doc = degrade("不是 JSON", [], n5_context())
    shots = shots_of(doc)
    assert len(shots) == 14 and {s.status for s in shots} == {"needs_human"}
    assert "无法解析" in shots[0].issues[1]


def test_missing_line_ids_degrades_whole_episode(n5_context, reply_data):
    data = reply_data("n5_E01")
    del raw_shots(data, 0)[0]["line_ids"]
    assert {s.status for s in shots_of(degrade(text(data), [], n5_context()))} == {"needs_human"}


def test_bad_fields_degrade_only_that_shot(n5_context, reply_data):
    ctx = n5_context()
    normal = shots_of(assemble_episode(reply_from(reply_data("n5_E01")), ctx))
    data = reply_data("n5_E01")
    raw_shots(data, 0)[1]["shot_size"] = "特写"
    shots = shots_of(degrade(text(data), [], ctx))
    assert [s.status for s in shots] == ["draft", "needs_human"] + ["draft"] * 7
    assert shots[0] == normal[0] and shots[2:] == normal[2:]
    bad = shots[1]
    assert bad.shot_id == "E01-S01-K02" and bad.order == 2
    assert [d.text for d in bad.dialogues] == ["这个字迹，三年前就该断了联系的。"]
    assert bad.source_ref == SourceRef(chapter=1, paragraphs=(6, 6))
    assert any("特写" in issue for issue in bad.issues)
    assert any(issue.startswith("原文：") for issue in bad.issues)


def test_cross_object_failure_degrades_only_that_shot(n5_context, reply_data):
    data = reply_data("n5_E01")
    raw_shots(data, 0)[1]["characters"][0]["character_id"] = "C99"
    shots = shots_of(degrade(text(data), [], n5_context()))
    assert [s.status for s in shots] == ["draft", "needs_human"] + ["draft"] * 7
    assert any("C99" in issue for issue in shots[1].issues)


def test_fallback_episode_is_marked_explained_and_self_consistent(n5_context, bible, source):
    doc = fallback_episode(n5_context(), ["原因甲"])
    shots = shots_of(doc)
    assert {s.status for s in shots} == {"needs_human"}
    assert shots[0].issues[0] == "原因甲"
    assert "剧本：林晚收了伞走进走廊，肩上还带着雨水。" in shots[0].issues
    # 保底镜头里对白的说话人已经出镜，不会自己触发校验问题
    assert validate_episode(doc, bible, source.source_index()) == []
    speaking = next(s for s in shots if s.dialogues and s.dialogues[0].type == "dialogue")
    assert [c.character_id for c in speaking.characters] == [speaking.dialogues[0].speaker_id]


def test_run_n5_passes_first_time(n5_context, config, reply_text):
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    doc, outcome = run_n5(n5_context(), llm, config)
    assert not outcome.exhausted and {s.status for s in shots_of(doc)} == {"draft"}
    assert "E01-L001" in llm.calls[0][1][1]["content"]


def test_run_n5_feedback_uses_draft_positions(n5_context, config, reply_data, reply_text):
    data = reply_data("n5_E01")
    raw_shots(data, 0)[1]["characters"][0]["character_id"] = "C99"
    llm = FakeLLM({"n5": [text(data), reply_text("n5_E01")]})
    doc, outcome = run_n5(n5_context(), llm, config)
    assert not outcome.exhausted and len(llm.calls) == 2
    assert "第 1 场第 2 个镜头" in llm.calls[1][1][3]["content"]
    assert {s.status for s in shots_of(doc)} == {"draft"}


def test_run_n5_degrades_after_retries(n5_context, config):
    doc, outcome = run_n5(n5_context(), FakeLLM({"n5": ["坏的"] * 3}), config)
    assert outcome.exhausted and {s.status for s in shots_of(doc)} == {"needs_human"}


def test_source_ref_spans_all_plot_points_of_the_shot(n5_context, scripts):
    # 镜头引用的剧本行来自多个情节点时（不论先后顺序），段落范围都要覆盖全部
    from novel2storyboard.pipeline.nodes.n6_assemble import fallback_shot

    script = scripts["E01"]
    earlier = script.line("E01-L003")  # P01-03：第 6 段
    later = script.line("E01-L004")  # P01-04：第 7～8 段
    for lines in ([earlier, later], [later, earlier]):
        shot = fallback_shot(lines, "E01-S01-K01", 1, n5_context(), ["原因"])
        assert shot.source_ref == SourceRef(chapter=1, paragraphs=(6, 8))


def test_source_ref_ignores_plot_points_from_another_chapter(n5_context, scripts):
    from novel2storyboard.pipeline.nodes.n6_assemble import fallback_shot

    script = scripts["E01"]
    lines = [script.line("E01-L005"), script.line("E01-L006")]  # 第 1 章 P01-04、第 2 章 P02-01
    shot = fallback_shot(lines, "E01-S01-K01", 1, n5_context(), ["原因"])
    assert shot.source_ref == SourceRef(chapter=1, paragraphs=(7, 8))


def test_storyboard_prompt_sends_unnamed_people_to_crowd_card():
    """无名的人出镜用内置路人卡，不借有名角色的卡（ADR-023）。"""
    from novel2storyboard.pipeline.repair import load_prompt

    version, text = load_prompt("n5")
    assert version >= 2 and "路人" in text and "C00" in text
    # 对照组一次写剧本和分镜，两条规则都要有，对照实验才公平
    version, text = load_prompt("baseline_episode")
    assert version >= 2 and text.count("C00") == 2


def test_assembled_shots_keep_line_ids(n5_context, reply_data):
    """镜头记住对应的剧本行，审核界面才能从镜头追溯到情节点（ADR-028）。"""
    data = reply_data("n5_E01")
    doc = assemble_episode(reply_from(data), n5_context())
    drafts = [d for scene in data["scenes"] for d in scene["shots"]]
    assert [s.line_ids for s in shots_of(doc)] == [d["line_ids"] for d in drafts]

    from novel2storyboard.pipeline.nodes.n6_assemble import fallback_shot

    ctx = n5_context()
    lines = ctx.script.scenes[0].lines[:2]
    shot = fallback_shot(lines, "E01-S01-K01", 1, ctx, ["原因"])
    assert shot.line_ids == [line.line_id for line in lines]
    assert all(s.line_ids for s in shots_of(fallback_episode(ctx, ["原因"])))


def test_episode_warnings_from_document(n5_context, reply_data):
    from dataclasses import replace

    from novel2storyboard.pipeline.config import EpisodeTargets
    from novel2storyboard.pipeline.nodes.n6_targets import episode_warnings

    ctx = n5_context()
    doc = assemble_episode(reply_from(reply_data("n5_E01")), ctx)
    narrow = replace(ctx, targets=EpisodeTargets(shots=(1, 3), duration_sec=(5, 10)))
    warnings = episode_warnings(doc, narrow)
    assert len(warnings) == 2
    assert "9 个镜头" in warnings[0] and "39 秒" in warnings[1]

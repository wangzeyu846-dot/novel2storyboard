import pytest

from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n3_estimate import estimate_seconds
from novel2storyboard.pipeline.nodes.n3_plan import (
    N3Context,
    PlanReply,
    assemble_plan,
    check_plan,
    fallback_plan,
    flatten_merges,
    n3_input,
    overlong_episodes,
    run_n3,
)
from novel2storyboard.schema import PLACEHOLDER

TARGETS = EpisodeTargets()


def reply_from(data: dict) -> PlanReply:
    return PlanReply.model_validate(data)


def decision(data: dict, plot_point_id: str) -> dict:
    return next(d for d in data["decisions"] if d["plot_point_id"] == plot_point_id)


def test_valid_reply_passes(plot_points, source, reply_data):
    result = check_plan(reply_from(reply_data("n3")), plot_points, source, TARGETS)
    assert result.issues == []


def run_codes(data, plot_points, source) -> list[str]:
    return [i.code for i in check_plan(reply_from(data), plot_points, source, TARGETS).issues]


def test_every_plot_point_needs_a_decision(plot_points, source, reply_data):
    data = reply_data("n3")
    data["decisions"] = [d for d in data["decisions"] if d["plot_point_id"] != "P01-02"]
    assert run_codes(data, plot_points, source) == ["missing_decision"]


def test_duplicate_and_unknown_decisions(plot_points, source, reply_data):
    data = reply_data("n3")
    data["decisions"].append(dict(decision(data, "P01-02")))
    data["decisions"].append(
        {"plot_point_id": "P09-09", "decision": "drop", "merged_into": None, "reason": "不存在"}
    )
    assert run_codes(data, plot_points, source) == ["duplicate_decision", "unknown_plot_point"]


@pytest.mark.parametrize("assigned", [False, True])
def test_unknown_kept_point_returns_existing_issue(plot_points, source, reply_data, assigned):
    data = reply_data("n3")
    data["decisions"].append({"plot_point_id": "P09-09", "decision": "keep"})
    if assigned:
        data["episodes"][0]["plot_point_ids"].insert(1, "P09-09")
    result = check_plan(reply_from(data), plot_points, source, TARGETS)
    assert "unknown_plot_point" in [i.code for i in result.issues]
    assert result.warnings == []


def test_kept_point_must_belong_to_exactly_one_episode(plot_points, source, reply_data):
    data = reply_data("n3")
    data["episodes"][1]["plot_point_ids"].remove("P03-04")
    assert run_codes(data, plot_points, source) == ["unassigned_plot_point"]
    data = reply_data("n3")
    data["episodes"][1]["plot_point_ids"].insert(0, "P02-04")
    assert "duplicate_assignment" in run_codes(data, plot_points, source)


def test_merge_target_must_exist_and_be_kept(plot_points, source, reply_data):
    for target in ("P09-09", "P01-02", "P01-01", None):  # 不存在、被删除的、自己、没填
        data = reply_data("n3")
        decision(data, "P01-01")["merged_into"] = target
        assert run_codes(data, plot_points, source) == ["invalid_merge"], target


def test_merge_and_drop_need_a_reason(plot_points, source, reply_data):
    data = reply_data("n3")
    decision(data, "P01-01")["reason"] = None
    decision(data, "P01-02")["reason"] = None
    assert run_codes(data, plot_points, source) == ["missing_reason", "missing_reason"]


def test_episode_cannot_contain_dropped_or_merged_point(plot_points, source, reply_data):
    data = reply_data("n3")
    data["episodes"][0]["plot_point_ids"].insert(0, "P01-02")
    assert run_codes(data, plot_points, source) == ["not_kept_plot_point"]


def test_points_must_follow_source_order_within_and_across_episodes(
    plot_points, source, reply_data
):
    data = reply_data("n3")
    ids = data["episodes"][0]["plot_point_ids"]
    ids[0], ids[1] = ids[1], ids[0]
    assert run_codes(data, plot_points, source) == ["out_of_order"]
    data = reply_data("n3")
    data["episodes"].reverse()
    assert run_codes(data, plot_points, source) == ["out_of_order"]


def test_dropping_a_core_point_is_a_warning(plot_points, source, reply_data):
    data = reply_data("n3")
    target = decision(data, "P03-02")
    target.update(decision="drop", reason="篇幅不够")
    data["episodes"][1]["plot_point_ids"].remove("P03-02")
    result = check_plan(reply_from(data), plot_points, source, TARGETS)
    assert result.issues == []
    assert any("P03-02" in w and "主线" in w for w in result.warnings)


def test_long_synopsis_is_a_warning_not_a_rejection(plot_points, source, reply_data):
    """梗概给作者看，超出建议的 100 字只提示；一字之差就整份降级代价太大（ADR-021）。"""
    data = reply_data("n3")
    data["episodes"][0]["synopsis"] = "字" * 120
    result = check_plan(reply_from(data), plot_points, source, TARGETS)
    assert result.issues == []
    assert any("第 1 集" in w and "梗概" in w and "120" in w for w in result.warnings)


def test_episode_far_off_target_duration_is_a_warning(plot_points, source, reply_data):
    result = check_plan(reply_from(reply_data("n3")), plot_points, source, TARGETS)
    # 第 2 集只对应第 3 章的 5 段原文，预计远短于 60 秒（ADR-025）
    assert any("第 2 集" in w and "预计" in w and "秒" in w for w in result.warnings)


def test_assemble_assigns_episode_ids_and_points_of_includes_merged(reply_data):
    plan = assemble_plan(reply_from(reply_data("n3")))
    assert [e.episode_id for e in plan.episodes] == ["E01", "E02"]
    assert plan.format_version == "0.1" and plan.degraded is False
    assert plan.points_of("E01") == [
        "P01-01",
        "P01-03",
        "P01-04",
        "P02-01",
        "P02-02",
        "P02-03",
        "P02-04",
    ]
    assert plan.points_of("E02") == ["P03-02", "P03-03", "P03-04"]
    assert plan.episode("E02").title == "旧照片"


def test_assembled_plan_can_be_rechecked(plot_points, source, reply_data):
    plan = assemble_plan(reply_from(reply_data("n3")))
    assert check_plan(plan, plot_points, source, TARGETS).issues == []


def test_assemble_keeps_confirmed_ids_and_appends_new(reply_data):
    data = reply_data("n3")
    data["episodes"].append(
        {"title": "新增", "synopsis": "新增的一集", "plot_point_ids": ["P03-04"], "hook": "钩子"}
    )
    plan = assemble_plan(reply_from(data), confirmed_ids=["E01", "E05"])
    assert [e.episode_id for e in plan.episodes] == ["E01", "E05", "E06"]


def test_fallback_keeps_everything_one_episode_per_chapter(understandings, plot_points, source):
    plan = fallback_plan(understandings, ["原因"])
    assert plan.degraded is True and plan.issues == ["原因"]
    assert {d.decision for d in plan.decisions} == {"keep"}
    assert [e.episode_id for e in plan.episodes] == ["E01", "E02", "E03"]
    assert plan.episodes[1].plot_point_ids == ["P02-01", "P02-02", "P02-03", "P02-04"]
    assert plan.episodes[0].title == PLACEHOLDER and plan.episodes[0].hook == PLACEHOLDER
    assert check_plan(plan, plot_points, source, TARGETS).issues == []


def test_n3_input_has_points_but_no_source_text(plot_points, source):
    data = n3_input(plot_points, TARGETS, source)
    assert set(data) == {"plot_points", "targets"}
    assert set(data["plot_points"][0]) == {
        "plot_point_id",
        "chapter",
        "summary",
        "importance",
        "characters",
        "estimated_sec",
    }
    # 给模型的是程序估算的秒数，不再是原文字数（ADR-025）
    first = plot_points[0]
    expected = round(estimate_seconds(source, first.chapter, first.paragraphs, TARGETS))
    assert data["plot_points"][0]["estimated_sec"] == expected
    assert data["targets"] == {"duration_sec": list(TARGETS.duration_sec)}
    assert "雨从傍晚下到深夜" not in str(data)


def test_run_n3_passes_and_falls_back(understandings, source, config, reply_text):
    plan, outcome = run_n3(understandings, source, FakeLLM({"n3": [reply_text("n3")]}), config)
    assert not plan.degraded and not outcome.exhausted
    plan, outcome = run_n3(understandings, source, FakeLLM({"n3": ["{}"] * 3}), config)
    assert plan.degraded and len(plan.episodes) == 3


def test_prompt_mentions_every_draft_field(assert_prompt_covers):
    assert_prompt_covers("n3", PlanReply)


def test_prompt_limits_hook_to_last_plot_point():
    # 《阿Q正传》第 9 集的钩子写了第 10 集的内容，剧本照着演，同一段戏演了两遍（devlog #26）
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n3")
    assert version >= 4 and "最后一个情节点" in prompt


def test_duration_warning_range_follows_targets(plot_points, source, reply_data):
    # 预计时长低于下限的一半、或超过上限 15 秒（约一个平均误差）才提示，跟着目标走（ADR-025）
    reply = reply_from(reply_data("n3"))
    tight = EpisodeTargets(duration_sec=(2, 4))
    warnings = check_plan(reply, plot_points, source, tight).warnings
    assert any("1～19 秒" in w for w in warnings)
    loose = EpisodeTargets(duration_sec=(1, 5000))
    assert not any("预计" in w for w in check_plan(reply, plot_points, source, loose).warnings)


def test_prompt_plans_by_estimated_seconds():
    # 对白多的网文，按原文字数分集后每集都超时长（ADR-025）
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n3")
    assert version >= 6 and "estimated_sec" in prompt and "source_chars" not in prompt


def test_prompt_asks_for_concrete_hooks():
    # 只许用本集最后一个情节点之后，钩子变成了“阿Q的命运将如何？”这类空泛问句（devlog #29）
    from novel2storyboard.pipeline.repair import load_prompt

    version, prompt = load_prompt("n3")
    assert version >= 5
    assert "具体" in prompt and "空泛" in prompt and "最后一个情节点" in prompt


def test_overlong_episode_is_a_soft_issue_listing_point_seconds(plot_points, source, reply_data):
    # 模型拿到预计秒数也不会加总，仍按章分集（ADR-025）：超长的集退回重试，把账算给它看
    reply = reply_from(reply_data("n3"))
    tight = N3Context(plot_points, source, EpisodeTargets(duration_sec=(2, 4)))
    issues = overlong_episodes(reply, tight)
    assert issues and issues[0].where == "第 1 集"
    first = reply.episodes[0].plot_point_ids[0]
    assert "预计" in issues[0].message and "19 秒" in issues[0].message
    assert "拆成两集" in issues[0].message and first in issues[0].message
    assert overlong_episodes(reply, N3Context(plot_points, source, EpisodeTargets())) == []


def test_run_n3_keeps_overlong_plan_after_retries(understandings, source, config, reply_text):
    tight = config.model_copy(update={"targets": EpisodeTargets(duration_sec=(2, 4))})
    llm = FakeLLM({"n3": [reply_text("n3")] * 3})
    plan, outcome = run_n3(understandings, source, llm, tight)
    assert len(llm.calls) == 3
    assert not plan.degraded and not outcome.exhausted  # 不降级，交给作者拆集
    assert any("重试 2 次后" in w for w in outcome.warnings)


def test_merge_chain_is_flattened_to_the_kept_point(plot_points, source, reply_data):
    # 模型写过 P06-12→P06-11→P06-10→P06-09 的合并链，整份计划因此不合格（ADR-025）
    data = reply_data("n3")
    decision(data, "P01-03").update(decision="merge", merged_into="P01-04", reason="并入")
    data["episodes"][0]["plot_point_ids"].remove("P01-03")
    reply = reply_from(data)  # 现在 P01-01→P01-03→P01-04
    assert any(
        i.code == "invalid_merge" for i in check_plan(reply, plot_points, source, TARGETS).issues
    )

    ctx = N3Context(plot_points, source, TARGETS)
    fixed, notes = flatten_merges(reply, ctx)
    assert decision(fixed.model_dump(), "P01-01")["merged_into"] == "P01-04"
    assert check_plan(fixed, plot_points, source, TARGETS).issues == []
    assert len(notes) == 1 and "P01-01" in notes[0] and "P01-04" in notes[0]
    assert flatten_merges(reply_from(reply_data("n3")), ctx)[1] == []  # 没有链就不改


def test_soft_issue_and_warning_count_merged_points_alike(plot_points, source, reply_data):
    import re

    reply = reply_from(reply_data("n3"))  # 第 1 集有并入的 P01-01、P02-01
    tight = EpisodeTargets(duration_sec=(2, 4))
    soft = overlong_episodes(reply, N3Context(plot_points, source, tight))[0].message
    warning = next(
        w for w in check_plan(reply, plot_points, source, tight).warnings if "第 1 集按原文" in w
    )
    seconds = [re.search(r"预计约 (\d+) 秒", text).group(1) for text in (soft, warning)]
    assert seconds[0] == seconds[1]
    assert "P01-01" in soft  # 并入的情节点也列出秒数

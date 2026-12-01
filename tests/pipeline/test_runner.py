import json

import pytest

from novel2storyboard.pipeline.cost import estimate_cost
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.llm import FakeLLM, LLMError
from novel2storyboard.pipeline.review import confirm_review1, confirm_review2
from novel2storyboard.pipeline.runner import keep_as_valid, refresh_staleness, rerun, run
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN_DRAFT,
    Status,
    board_key,
    chapter_key,
    pristine_key,
    script_key,
)
from novel2storyboard.schema import StoryBible, validate_episode

YES = lambda _estimate: True


def go(store, llm, config, approve=True):
    return run(store, llm, config, approve_cost=lambda estimate: approve)


def nodes(llm) -> list[str]:
    return [node for node, _ in llm.calls]


def test_full_run_stops_at_review1_then_finishes_after_confirm(
    fresh_store, config, full_replies, source
):
    store, llm = fresh_store, FakeLLM(full_replies())
    report = go(store, llm, config)
    assert report.stopped_at == "review1"
    assert nodes(llm) == ["n1", "n1", "n1", "n2", "n3"]
    assert store.state(PLAN_DRAFT).status == Status.AWAITING_REVIEW
    assert not store.exists(script_key("E01"))

    assert confirm_review1(store, source, config).ok
    report = go(store, llm, config)
    assert report.stopped_at == "review2"
    assert nodes(llm)[5:] == ["n4", "n5", "n4", "n5"]
    bible = store.read(BIBLE, StoryBible)
    for episode_id in ("E01", "E02"):
        doc = load_episode(store, board_key(episode_id))
        assert validate_episode(doc, bible, source.source_index()) == []
        assert store.state(board_key(episode_id)).status == Status.AWAITING_REVIEW
        assert store.exists(pristine_key(episode_id))
        assert confirm_review2(store, episode_id, source, config).ok

    report = go(store, llm, config)
    assert report.stopped_at == "done" and len(llm.calls) == 9


def test_second_run_makes_no_llm_calls(finished, config):
    store, llm = finished
    report = go(store, llm, config)
    assert report.ran == [] and len(llm.calls) == 9
    assert report.stopped_at == "review2"


def test_later_chapters_are_told_the_names_seen_so_far(finished):
    _, llm = finished
    first, second = (json.loads(llm.calls[i][1][1]["content"]) for i in (0, 1))
    assert first["known_names"] == []
    assert second["known_names"] == ["林晚", "太太", "陈伯", "管家", "顾川", "先生"]


def test_every_call_is_recorded_with_cost(finished):
    store, _ = finished
    records = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((store.root / "calls").glob("*.json"))
    ]
    calls = [r for r in records if r["kind"] == "call"]
    assert len(calls) == 9
    assert {"node", "prompt_version", "messages", "reply", "model", "cost"} <= set(calls[0])
    assert (
        store.total_cost() == pytest.approx(sum(r["cost"] for r in calls))
        and store.total_cost() > 0
    )
    summaries = [r for r in records if r["kind"] == "summary"]
    assert len(summaries) == 9 and not any(s["exhausted"] for s in summaries)


def test_network_failure_marks_failed_and_resumes(fresh_store, config, full_replies):
    replies = full_replies()
    replies["n3"] = [LLMError("调用模型失败：网络不通")]
    report = go(fresh_store, FakeLLM(replies), config)
    assert report.stopped_at == PLAN_DRAFT and "网络不通" in report.reason
    state = fresh_store.state(PLAN_DRAFT)
    assert state.status == Status.FAILED and "网络不通" in state.failure
    assert fresh_store.exists(BIBLE_DRAFT)  # 已完成的不受影响

    retry = FakeLLM({"n3": full_replies()["n3"]})
    assert go(fresh_store, retry, config).stopped_at == "review1"
    assert nodes(retry) == ["n3"]  # 只重跑失败的节点
    assert fresh_store.state(PLAN_DRAFT).failure is None


def test_budget_exceeded_stops_immediately(fresh_store, config, full_replies):
    tight = config.model_copy(update={"max_cost_per_run": 0.01})
    llm = FakeLLM(full_replies())
    report = go(fresh_store, llm, tight)
    assert report.stopped_at == chapter_key(1) and "费用" in report.reason
    assert nodes(llm) == ["n1"]  # 第一次调用后就发现超限，立即停下
    assert fresh_store.state(chapter_key(1)).status == Status.FAILED
    assert fresh_store.total_cost() > 0.01


def test_budget_counts_only_this_run(finished, config, reply_text):
    # 以前的运行已经花了不少钱；这一次的上限只管这一次，不能因为历史花费而拒绝调用
    store, _ = finished
    spent_before = store.total_cost()
    tight = config.model_copy(update={"max_cost_per_run": spent_before * 0.9})
    report = rerun(store, BIBLE_DRAFT, FakeLLM({"n2": [reply_text("n2")]}), tight, approve_cost=YES)
    assert report.ran == [BIBLE_DRAFT], report.reason
    assert store.total_cost() > tight.max_cost_per_run  # 累计已超过上限，但这一次没有


def test_cost_not_approved_means_no_calls(fresh_store, config, full_replies):
    llm = FakeLLM(full_replies())
    report = go(fresh_store, llm, config, approve=False)
    assert report.stopped_at == "cost" and llm.calls == []
    assert not fresh_store.exists(chapter_key(1))


def test_stage2_refuses_when_review1_was_edited(
    fresh_store, config, full_replies, source, edit_json
):
    llm = FakeLLM(full_replies())
    go(fresh_store, llm, config)
    assert confirm_review1(fresh_store, source, config).ok
    edit_json(fresh_store, PLAN_DRAFT, lambda d: d["episodes"][0].update(title="改过"))
    report = go(fresh_store, llm, config)
    assert report.stopped_at == "review1" and "确认" in report.reason
    assert len(llm.calls) == 5


def test_estimate_cost_counts_only_unfinished_units(fresh_store, config, full_replies, source):
    estimate = estimate_cost(source, fresh_store, config)
    assert estimate.calls >= 7  # 3 章理解 + 设定库 + 分集 + 至少 1 集的剧本和分镜
    assert estimate.max_calls == estimate.calls * 3
    assert estimate.max_cost > 0 and "最多" in estimate.detail

    llm = FakeLLM(full_replies())
    go(fresh_store, llm, config)
    confirm_review1(fresh_store, source, config)
    assert estimate_cost(source, fresh_store, config).calls == 4  # 2 集 × （剧本 + 分镜）
    go(fresh_store, llm, config)
    done = estimate_cost(source, fresh_store, config)
    assert (done.calls, done.max_cost) == (0, 0)


def test_editing_one_episode_title_only_stales_that_episode(finished, config, source, edit_json):
    store, _ = finished
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新的标题"))
    assert confirm_review1(store, source, config).ok
    assert refresh_staleness(store, source, config) == [script_key("E02"), board_key("E02")]
    assert store.state(script_key("E01")).stale_reason is None
    assert store.state(board_key("E01")).stale_reason is None
    assert "改" in store.state(script_key("E02")).stale_reason
    assert refresh_staleness(store, source, config) == []  # 已经标过的不重复报告


def test_editing_appearance_does_not_stale_scripts(finished, config, source, edit_json):
    store, _ = finished
    edit_json(
        store, BIBLE_DRAFT, lambda d: d["characters"][0].update(appearance="换了一种外貌描述")
    )
    assert confirm_review1(store, source, config).ok
    assert refresh_staleness(store, source, config) == []


def test_removed_episode_is_marked_stale(finished, config, source, edit_json):
    store, _ = finished

    def remove_second(d):
        del d["episodes"][1]
        for decision in d["decisions"]:
            if decision["plot_point_id"].startswith("P03") and decision["decision"] == "keep":
                decision.update(decision="drop", reason="这一集整体删掉")

    edit_json(store, PLAN_DRAFT, remove_second)
    assert confirm_review1(store, source, config).ok
    assert refresh_staleness(store, source, config) == [script_key("E02"), board_key("E02")]
    assert "删除" in store.state(board_key("E02")).stale_reason
    assert store.exists(board_key("E02"))  # 文件保留，不自动删除


def test_keep_as_valid_clears_stale_and_keeps_content(finished, config, source, edit_json):
    store, llm = finished
    before = store.read_text(board_key("E02"))
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新的标题"))
    confirm_review1(store, source, config)
    refresh_staleness(store, source, config)
    for key in (script_key("E02"), board_key("E02")):
        assert keep_as_valid(store, key, source, config).ok
        assert store.state(key).stale_reason is None
    assert refresh_staleness(store, source, config) == []
    assert store.read_text(board_key("E02")) == before and len(llm.calls) == 9


def test_keep_board_rejects_unknown_line_ids(finished, config, source):
    store, _ = finished
    key = board_key("E01")
    doc = load_episode(store, key)
    shot = doc.episode.scenes[0].shots[0]
    shot.line_ids = ["E01-L999"]
    store.write_as_author(key, doc)
    store.set_input_fingerprint(key, "原输入指纹")
    store.mark_stale(key, "原过期原因")
    before = store.state(key), store.read_text(key)
    result = keep_as_valid(store, key, source, config)
    assert not result.ok
    assert [(i.code, i.where) for i in result.issues] == [("unknown_line_id", shot.shot_id)]
    assert (store.state(key), store.read_text(key)) == before
    # N4 的保留不应因下游分镜的坏引用而被新增检查拦住。
    assert keep_as_valid(store, script_key("E01"), source, config).ok


def test_stale_units_are_not_rerun_automatically(finished, config, source, edit_json):
    store, llm = finished
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新的标题"))
    confirm_review1(store, source, config)
    report = go(store, llm, config)
    assert report.ran == [] and len(llm.calls) == 9
    assert store.state(board_key("E02")).stale_reason is not None


def test_degraded_script_skips_n5_and_blocks_review2(fresh_store, config, full_replies, source):
    replies = full_replies()
    replies["n4"] = ["坏的"] * 3 + replies["n4"][1:]  # 第 1 集的剧本三次都不合格
    replies["n5"] = replies["n5"][1:]  # 只准备了第 2 集的分镜回复
    llm = FakeLLM(replies)
    go(fresh_store, llm, config)
    confirm_review1(fresh_store, source, config)
    assert go(fresh_store, llm, config).stopped_at == "review2"
    assert nodes(llm)[5:] == ["n4", "n4", "n4", "n4", "n5"]
    assert fresh_store.state(script_key("E01")).degraded is True
    shots = [
        s for sc in load_episode(fresh_store, board_key("E01")).episode.scenes for s in sc.shots
    ]
    assert {s.status for s in shots} == {"needs_human"}
    assert "剧本生成失败" in shots[0].issues[0]
    assert not confirm_review2(fresh_store, "E01", source, config).ok
    assert confirm_review2(fresh_store, "E02", source, config).ok


def test_rerun_refuses_to_overwrite_human_edits_without_force(
    finished, config, source, edit_json, reply_text
):
    store, _ = finished
    key = board_key("E01")
    edit_json(
        store, key, lambda d: d["episode"]["scenes"][0]["shots"][0].update(keyframe="作者改的")
    )
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    report = rerun(store, key, llm, config, approve_cost=YES)
    assert report.ran == [] and llm.calls == []
    assert "人工" in report.reason and "E01-S01-K01" in report.reason
    assert "作者改的" in store.read_text(key)

    report = rerun(store, key, llm, config, force=True, approve_cost=YES)
    assert report.ran == [key] and nodes(llm) == ["n5"]
    assert "作者改的" not in store.read_text(key)


def test_rerun_refuses_when_a_shot_was_deleted(finished, config, source, edit_json, reply_text):
    store, _ = finished
    key = board_key("E01")
    deleted = load_episode(store, key).episode.scenes[0].shots[1].shot_id
    # 和命令行手改一样：直接把镜头从文件里删掉
    edit_json(store, key, lambda d: d["episode"]["scenes"][0]["shots"].pop(1))
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    report = rerun(store, key, llm, config, approve_cost=YES)
    assert report.ran == [] and llm.calls == []
    assert deleted in report.reason and "已删除" in report.reason

    report = rerun(store, key, llm, config, force=True, approve_cost=YES)
    assert report.ran == [key] and nodes(llm) == ["n5"]


def test_rerun_first_stage_unit_reopens_review1(finished, config, source, reply_text):
    store, _ = finished
    llm = FakeLLM({"n2": [reply_text("n2")]})
    report = rerun(store, BIBLE_DRAFT, llm, config, approve_cost=YES)
    assert report.ran == [BIBLE_DRAFT]
    assert store.state(BIBLE_DRAFT).status == Status.AWAITING_REVIEW
    assert rerun(store, "n9/x", llm, config, approve_cost=YES).reason.startswith("不认识")


def test_estimate_after_review1_follows_each_episode_length(
    fresh_store, config, full_replies, source
):
    # 审核点 1 之后每集对应多少原文已经确定，剧本和分镜按实际字数估算（ADR-016）
    from novel2storyboard.pipeline.cost import estimate_unit_cost

    go(fresh_store, FakeLLM(full_replies()), config)
    confirm_review1(fresh_store, source, config)
    e01 = estimate_unit_cost(source, config, "n5/E01", fresh_store).max_cost
    e02 = estimate_unit_cost(source, config, "n5/E02", fresh_store).max_cost
    assert e01 != e02  # 示例的两集对应的原文字数不同
    total = estimate_cost(source, fresh_store, config).max_cost
    parts = sum(
        estimate_unit_cost(source, config, key, fresh_store).max_cost
        for key in ("n4/E01", "n4/E02", "n5/E01", "n5/E02")
    )
    assert abs(total - parts) < 1e-9


def test_rerun_chapter_reminds_to_check_bible_and_plan(finished, config, reply_text):
    # 《阿Q正传》重跑第 1 章后，作者要到确认审核点 1 时才发现草稿对不上（devlog #24）
    store, _ = finished
    llm = FakeLLM({"n1": [reply_text("n1_ch01")]})
    report = rerun(store, "n1/ch01", llm, config, approve_cost=YES)
    assert report.ran == ["n1/ch01"]
    assert "n2/bible_draft" in report.reason and "n3/plan_draft" in report.reason
    other = rerun(store, BIBLE_DRAFT, FakeLLM({"n2": [reply_text("n2")]}), config, approve_cost=YES)
    assert "n3/plan_draft" not in other.reason


def test_run_reports_progress(fresh_store, config, full_replies):
    events: list[tuple[str, str]] = []
    report = run(
        fresh_store,
        FakeLLM(full_replies()),
        config,
        approve_cost=YES,
        on_progress=lambda key, phase: events.append((key, phase)),
    )
    expected = [(key, phase) for key in report.ran for phase in ("start", "done")]
    assert report.ran and events == expected


def test_run_progress_skips_finished_units(finished, config):
    store, llm = finished
    events: list[tuple[str, str]] = []
    run(store, llm, config, approve_cost=YES, on_progress=lambda k, p: events.append((k, p)))
    assert events == []


def test_rerun_reports_progress(finished, config, reply_text):
    store, _ = finished
    events: list[tuple[str, str]] = []
    llm = FakeLLM({"n2": [reply_text("n2")]})
    rerun(
        store,
        BIBLE_DRAFT,
        llm,
        config,
        approve_cost=YES,
        on_progress=lambda key, phase: events.append((key, phase)),
    )
    assert events == [(BIBLE_DRAFT, "start"), (BIBLE_DRAFT, "done")]

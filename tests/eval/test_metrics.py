import pytest

from novel2storyboard.eval.evalset import freeze_run
from novel2storyboard.eval.metrics import CallStats, call_stats, node_metrics
from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.pipeline.store import RunStore


def _targets(config, **changes):
    return config.model_copy(update={"targets": EpisodeTargets(**changes)})


def _call(version, *, cost=0.1, tokens=(10, 20), seconds=1.5) -> dict:
    return {
        "kind": "call",
        "prompt_version": version,
        "cost": cost,
        "input_tokens": tokens[0],
        "output_tokens": tokens[1],
        "seconds": seconds,
    }


# ---- 调用统计 ----


def test_call_stats_sums_one_generation(finished):
    store, _ = finished
    stats = call_stats(store, "n5/E01")
    assert stats is not None
    # 假模型按输入长度计 token；ADR-023 加了路人卡、分镜 Prompt 也变长，输入跟着变长
    assert stats.cost == pytest.approx(0.055372)
    assert (stats.attempts, stats.exhausted, stats.prompt_version) == (
        1,
        False,
        2,
    )  # n5 第 2 版（ADR-023）
    assert (stats.input_tokens, stats.output_tokens, stats.seconds) == (5818, 5467, 0.0)


def test_call_stats_counts_only_latest_generation(tmp_path):
    store = RunStore(tmp_path)
    first = [_call(1, cost=1.0), _call(2, cost=2.0), {"kind": "summary", "exhausted": True}]
    second = [
        _call(3, cost=0.5, tokens=(7, 9), seconds=2.0),
        {"kind": "summary", "exhausted": False},
    ]
    for record in first + second:
        store.record_call("n4/E01", record)
    stats = call_stats(store, "n4/E01")
    assert stats == CallStats(
        attempts=1,
        exhausted=False,
        cost=0.5,
        input_tokens=7,
        output_tokens=9,
        seconds=2.0,
        prompt_version=3,
    )


def test_call_stats_counts_retries_and_takes_last_prompt_version(tmp_path):
    store = RunStore(tmp_path)
    records = [_call(1), _call(2), {"kind": "summary", "exhausted": True}]
    for record in records:
        store.record_call("n4/E01", record)
    stats = call_stats(store, "n4/E01")
    assert (stats.attempts, stats.exhausted, stats.prompt_version) == (2, True, 2)
    assert stats.cost == pytest.approx(0.2)
    assert stats.seconds == pytest.approx(3.0)


def test_call_stats_ignores_calls_after_last_summary(tmp_path):
    """最后一次生成还没写 summary（进行中或中途失败）的调用，不属于已完成的那次生成。"""
    store = RunStore(tmp_path)
    for record in (_call(1), {"kind": "summary", "exhausted": False}, _call(2)):
        store.record_call("n4/E01", record)
    assert call_stats(store, "n4/E01").prompt_version == 1


def test_call_stats_is_none_without_call_records(finished, tmp_path):
    store, _ = finished
    frozen = tmp_path / "frozen"
    freeze_run(store.root, frozen)  # 冻结目录里没有 calls/
    assert call_stats(RunStore(frozen), "n5/E01") is None
    assert call_stats(store, "n4/E99") is None


# ---- n1 ----


def test_n1_paragraph_coverage_is_one_when_every_paragraph_is_covered(finished, source, config):
    store, _ = finished
    assert node_metrics(store, "n1/ch01", source, config)["paragraph_coverage"] == 1.0


def test_n1_paragraph_coverage_drops_when_a_point_is_removed(finished, source, config, edit_json):
    store, _ = finished
    # 第 1 章共 8 段；去掉最后一个情节点（第 7～8 段）后只剩 1～6 段
    edit_json(store, "n1/ch01", lambda data: data["plot_points"].pop())
    assert node_metrics(store, "n1/ch01", source, config)["paragraph_coverage"] == 0.75


# ---- n2 ----


def test_n2_inferred_ratio(finished, source, config):
    store, _ = finished
    # 3 个角色各 2 个依据标注 + 4 个场景各 1 个，共 10 个；示例回复里 3 个是“推断”，
    # 程序核对出处后（ADR-027）玄关、走廊的环境描写（“屋檐下滴着雨水”“靠墙有一只边柜”）
    # 在原文和摘录里找不到原样的说法，也改成“推断”，共 5 个
    assert node_metrics(store, "n2/bible_draft", source, config) == {"inferred_ratio": 0.5}


# ---- n3 ----


def test_n3_metrics_on_example_plan(finished, source, config):
    store, _ = finished
    # 第 1 集原文 431 字、第 2 集 137 字，都不在默认目标 500～800 字内；被删的都不是主线
    assert node_metrics(store, "n3/plan_draft", source, config) == {
        "episode_chars_in_target": 0.0,
        "core_points_dropped": 0.0,
    }


def test_n3_episode_chars_in_target_counts_the_share_of_episodes(finished, source, config):
    store, _ = finished
    metrics = node_metrics(
        store, "n3/plan_draft", source, _targets(config, source_chars=(300, 500))
    )
    assert metrics["episode_chars_in_target"] == 0.5
    metrics = node_metrics(
        store, "n3/plan_draft", source, _targets(config, source_chars=(100, 450))
    )
    assert metrics["episode_chars_in_target"] == 1.0


def test_n3_counts_dropped_core_points(finished, source, config, edit_json):
    store, _ = finished

    def drop_core(data):
        for decision in data["decisions"]:
            if decision["plot_point_id"] == "P01-03":  # 主线情节点
                decision.update(decision="drop", reason="测试用")

    edit_json(store, "n3/plan_draft", drop_core)
    assert node_metrics(store, "n3/plan_draft", source, config)["core_points_dropped"] == 1.0


# ---- n4 ----


def test_n4_verbatim_line_ratio(finished, source, config):
    store, _ = finished
    # E01 的 6 句非动作台词里，3 句能在原文里原样找到（去标点后）
    assert node_metrics(store, "n4/E01", source, config)["verbatim_line_ratio"] == 0.5
    # E02 的 3 句里只有 1 句
    assert node_metrics(store, "n4/E02", source, config)["verbatim_line_ratio"] == pytest.approx(
        1 / 3
    )


def test_n4_verbatim_line_ratio_rises_when_a_line_is_replaced_by_source_text(
    finished, source, config, edit_json
):
    store, _ = finished

    def use_original(data):
        for scene in data["scenes"]:
            for line in scene["lines"]:
                if line["text"].startswith("看到了"):
                    line["text"] = "我要听你自己说。"  # 原文第 2 章第 7 段里的原话

    edit_json(store, "n4/E01", use_original)
    assert node_metrics(store, "n4/E01", source, config)["verbatim_line_ratio"] == pytest.approx(
        4 / 6
    )


def test_n4_verbatim_ratio_is_zero_without_non_action_lines(finished, source, config, edit_json):
    store, _ = finished

    def all_actions(data):
        for scene in data["scenes"]:
            for line in scene["lines"]:
                line.update(type="action", speaker_id=None)

    edit_json(store, "n4/E01", all_actions)
    assert node_metrics(store, "n4/E01", source, config)["verbatim_line_ratio"] == 0.0


def test_n4_dialogue_chars_in_target(finished, source, config):
    store, _ = finished
    # E01 的非动作台词共 65 个字，默认目标 150～250 字
    assert node_metrics(store, "n4/E01", source, config)["dialogue_chars_in_target"] == 0.0
    inside = _targets(config, dialogue_chars=(60, 70))
    assert node_metrics(store, "n4/E01", source, inside)["dialogue_chars_in_target"] == 1.0


# ---- n5 ----


def test_n5_metrics_on_example_board(finished, source, config):
    store, _ = finished
    # E01 共 9 个镜头、39 秒，都在默认目标之外；补齐时长的比例要靠模型原始回复，
    # 没传补齐数时不输出（真实补齐数的测试见 test_genstats.py）
    assert node_metrics(store, "n5/E01", source, config) == {
        "duration_in_target": 0.0,
        "shots_in_target": 0.0,
    }


def test_n5_in_target_when_targets_match(finished, source, config):
    store, _ = finished
    targets = _targets(config, duration_sec=(39, 45), shots=(9, 10))
    metrics = node_metrics(store, "n5/E01", source, targets)
    assert (metrics["duration_in_target"], metrics["shots_in_target"]) == (1.0, 1.0)


def test_unknown_key_is_reported_in_chinese(finished, source, config):
    store, _ = finished
    with pytest.raises(ValueError, match="不支持"):
        node_metrics(store, "settings", source, config)

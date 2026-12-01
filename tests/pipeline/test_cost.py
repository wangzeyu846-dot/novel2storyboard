"""费用估算的校准（ADR-013、ADR-014）：用两次真实试跑的实测用量检查估算。

估算报的是“最多花多少钱”，所以每个节点的估算都不能低于实测值；
但也不能高得离谱，否则报价失去参考价值，这里要求不超过实测值的 2.5 倍。
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.cost import MeteredLLM, _input_tokens, _output_tokens, estimate_cost
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n0_preprocess import preprocess
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import RunStore, Status

ROOT = Path(__file__).parents[2]
NOVELS = {
    # 自写的 3 章示例，共 649 字（devlog #19）
    "sample3ch": ROOT / "tests/fixtures/pipeline/novel_3ch.txt",
    # 《阿Q正传》全 9 章，共 21326 字（devlog #21）。runs/ 不提交，没有这个文件时跳过
    "aq": ROOT / "runs/aq_source/aq.txt",
}

# 两次真实试跑（DeepSeek，关闭深度思考）里每次调用第 1 次尝试的实测 token 数：
# (小说, 节点, 章节号或这一集对应的原文字数, 输入, 输出)。
# N1 的第三项是章节号；N4、N5 的第三项是这一集保留的情节点对应的原文字数
MEASURED = [
    ("sample3ch", "n1", 1, 1027, 467),
    ("sample3ch", "n1", 2, 1057, 506),
    ("sample3ch", "n1", 3, 976, 503),
    ("sample3ch", "n2", None, 1343, 540),
    ("sample3ch", "n3", None, 1794, 982),
    ("sample3ch", "n4", 475, 2097, 1429),
    ("sample3ch", "n4", 174, 1784, 1134),
    ("sample3ch", "n5", 475, 2841, 3419),
    ("sample3ch", "n5", 174, 3007, 4100),
    ("aq", "n1", 1, 2264, 782),
    ("aq", "n1", 2, 2857, 1092),
    ("aq", "n1", 3, 3072, 1093),
    ("aq", "n1", 4, 3493, 1236),
    ("aq", "n1", 5, 3025, 1573),
    ("aq", "n1", 6, 3428, 1763),
    ("aq", "n1", 7, 3455, 1061),
    ("aq", "n1", 8, 3299, 1344),
    ("aq", "n1", 9, 3837, 2001),
    ("aq", "n2", None, 6497, 3564),
    ("aq", "n3", None, 7437, 4788),
    # 《阿Q正传》后半段（devlog #26）。E05、E09 的分镜第 1 次被 8000 的输出上限截断，
    # 真实需要的输出量至少是 8000，这里按 8000 计
    ("aq", "n4", 1694, 5064, 2799),
    ("aq", "n4", 1358, 4658, 2293),
    ("aq", "n4", 1909, 4956, 2991),
    ("aq", "n4", 1325, 4844, 2765),
    ("aq", "n4", 2237, 5189, 3879),
    ("aq", "n4", 1318, 4019, 1993),
    ("aq", "n4", 1537, 4805, 2932),
    ("aq", "n4", 962, 3336, 1863),
    ("aq", "n4", 1393, 4282, 3011),
    ("aq", "n4", 584, 3266, 1968),
    ("aq", "n5", 1694, 4696, 4541),
    ("aq", "n5", 1358, 4151, 6208),
    ("aq", "n5", 1909, 4854, 7739),
    ("aq", "n5", 1325, 4640, 6337),
    ("aq", "n5", 2237, 5740, 8000),
    ("aq", "n5", 1318, 4105, 5507),
    ("aq", "n5", 1537, 4815, 5439),
    ("aq", "n5", 962, 3722, 4651),
    ("aq", "n5", 1393, 4886, 8000),
    ("aq", "n5", 584, 4011, 4744),
]
MAX_RATIO = 2.5


@pytest.mark.parametrize(("novel", "node", "where", "measured_in", "measured_out"), MEASURED)
def test_estimate_covers_measured_usage_without_overshooting(
    novel, node, where, measured_in, measured_out
):
    path = NOVELS[novel]
    if not path.exists():
        pytest.skip(f"没有找到 {path}（运行产物不提交）")
    source = preprocess(path.read_text(encoding="utf-8"))
    if node in ("n4", "n5"):
        kwargs = {"episode_chars": where}
    else:
        kwargs = {"chapter": where}
    estimated_in = _input_tokens(node, source, **kwargs)
    estimated_out = _output_tokens(node, source, **kwargs)
    assert measured_in <= estimated_in <= measured_in * MAX_RATIO, ("输入", estimated_in)
    assert measured_out <= estimated_out <= measured_out * MAX_RATIO, ("输出", estimated_out)


def test_episode_count_before_review1_follows_target_chars(tmp_path):
    # 审核点 1 之前还不知道分几集，按“全书字数 ÷ 一集目标字数的中间值”估计
    config = load_config(ROOT / "n2s.example.toml")  # 一集 500～800 字，中间值 650
    text = "".join(f"第{i}章\n" + "　　" + "字" * 1300 + "\n" for i in range(1, 6))
    estimate = estimate_cost(preprocess(text), RunStore(tmp_path), config)
    assert "约 10 集" in estimate.detail  # 6500 ÷ 650


def test_metered_llm_records_none_when_node_has_no_prompt(tmp_path):
    store = RunStore(tmp_path)
    config = load_config(Path(__file__).parents[2] / "n2s.example.toml")
    llm = MeteredLLM(FakeLLM({"judge_cross": ["{}"]}), store, config)
    llm.complete("judge_cross", [{"role": "user", "content": "x"}])
    record = json.loads(next((tmp_path / "calls").glob("*.json")).read_text(encoding="utf-8"))
    assert record["prompt_version"] is None


def test_next_gate_first_quote_has_only_first_stage(source, fresh_store, config):
    estimate = estimate_cost(source, fresh_store, config, scope="next_gate")
    assert (estimate.calls, estimate.max_calls) == (5, 15)
    assert [(line.node, line.calls, line.max_calls) for line in estimate.lines] == [
        ("n1", 3, 9),
        ("n2", 1, 3),
        ("n3", 1, 3),
    ]
    assert sum(line.expected_cost for line in estimate.lines) == pytest.approx(
        estimate.expected_cost
    )
    assert sum(line.max_cost for line in estimate.lines) == pytest.approx(estimate.max_cost)
    assert estimate_cost(source, fresh_store, config, scope="remaining") == estimate_cost(
        source, fresh_store, config
    )
    legacy = estimate_cost(source, fresh_store, config)
    assert (legacy.calls, legacy.max_calls) == (7, 21)
    assert legacy.expected_cost == pytest.approx(0.238367)
    assert legacy.max_cost == pytest.approx(0.932223)


def test_next_gate_waits_without_charge_at_review1(source, staged_store, config):
    estimate = estimate_cost(source, staged_store, config, scope="next_gate")
    assert (estimate.calls, estimate.max_calls, estimate.max_cost, estimate.expected_cost) == (
        0,
        0,
        0,
        0,
    )
    assert estimate.lines == []


def test_next_gate_after_review_uses_actual_episode_chars(source, staged_store, config):
    from novel2storyboard.pipeline.cost import estimate_unit, expected_cost
    from novel2storyboard.pipeline.review import confirm_review1

    assert confirm_review1(staged_store, source, config).ok
    estimate = estimate_cost(source, staged_store, config, scope="next_gate")
    assert [(line.node, line.calls) for line in estimate.lines] == [("n4", 2), ("n5", 2)]
    # 固定夹具的保留情节点：E01 为 49+40+39+55+67 字，E02 为 35+60+42 字。
    assert estimate.expected_cost == pytest.approx(
        sum(
            expected_cost(config, *estimate_unit(node, source, episode_chars=chars))
            for node in ("n4", "n5")
            for chars in (250, 137)
        )
    )


def test_next_gate_does_not_include_existing_stale_artifacts(source, finished, config):
    from novel2storyboard.pipeline.store import script_key

    store, _ = finished
    store.mark_stale(script_key("E01"), "测试中过期，等待作者决定")
    estimate = estimate_cost(source, store, config, scope="next_gate")
    assert estimate.calls == 0 and estimate.lines == []


def test_runner_approval_uses_same_next_gate_quote(fresh_store, source, config):
    received = []
    llm = FakeLLM({})
    result = run(
        fresh_store,
        llm,
        config,
        estimate_scope="next_gate",
        approve_cost=lambda estimate: received.append(estimate) or False,
    )
    assert result.stopped_at == "cost" and not llm.calls
    assert len(received) == 1 and received[0].calls == 5
    assert received[0] == estimate_cost(source, fresh_store, config, scope="next_gate")


@pytest.mark.parametrize(
    ("repair", "cap", "usage", "completed", "blocked", "called", "spent"),
    [
        (
            False,
            0.4,
            [100_000] * 5,
            ["n1/ch01", "n1/ch02", "n1/ch03", "n2/bible_draft"],
            "n3/plan_draft",
            ["n1", "n1", "n1", "n2"],
            0.4,
        ),
        (True, 0.3, [100_000, 200_000, 100_000], ["n1/ch01"], "n1/ch02", ["n1", "n1"], 0.3),
        (True, 0.1, [100_000, 200_000], [], "n1/ch01", ["n1"], 0.1),
        (True, 0.31, [100_000, 200_000, 100_000], ["n1/ch01"], "n1/ch02", ["n1", "n1", "n1"], 0.4),
    ],
    ids=[
        "跨节点恰好达到上限",
        "重试后恰好达到上限",
        "达到上限后拒绝内容重试",
        "已发生的超额调用仍记账",
    ],
)
def test_budget_enforces_the_limit_across_units_and_retries(
    fresh_store,
    config,
    full_replies,
    repair,
    cap,
    usage,
    completed,
    blocked,
    called,
    spent,
):
    # 使用虚构单价：每百万输入 token 1 元，输出免费，方便手算每一笔费用。
    models = {
        key: spec.model_copy(update={"input_price": 1, "output_price": 0})
        for key, spec in config.models.items()
    }
    config = config.model_copy(update={"max_cost_per_run": cap, "models": models})
    fresh_store.record_call("历史", {"kind": "call", "cost": 9.9})
    replies = full_replies()
    if repair:
        replies["n1"].insert(0, "不是 JSON")
    tokens = iter(usage)

    class FixedUsageLLM(FakeLLM):
        def complete(self, node, messages):
            return replace(super().complete(node, messages), input_tokens=next(tokens))

    llm = FixedUsageLLM(replies)
    report = run(fresh_store, llm, config, approve_cost=lambda _: True)
    assert report.stopped_at == blocked and report.ran == completed
    assert "费用上限" in report.reason
    assert [node for node, _ in llm.calls] == called
    assert fresh_store.total_cost() == pytest.approx(9.9 + spent)
    assert fresh_store.state(blocked).status == Status.FAILED

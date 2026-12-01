from pathlib import Path

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    load_prompt,
    prompt_override,
    run_with_repair,
)
from novel2storyboard.schema.common import StrictModel, ValidationIssue

CONFIG = load_config(Path(__file__).parents[2] / "n2s.example.toml")


class Draft(StrictModel):
    value: int


def check(draft: Draft, minimum: int) -> CheckResult:
    result = CheckResult()
    if draft.value < minimum:
        result.issues.append(ValidationIssue("too_small", "value", f"必须不小于 {minimum}"))
    if draft.value > 100:
        result.warnings.append("这个数偏大")
    return result


SPEC = NodeSpec(name="n1", draft_model=Draft, check=check)


def run(replies, minimum=10, config=CONFIG):
    llm = FakeLLM({"n1": replies})
    outcome = run_with_repair(SPEC, minimum, "系统提示", "本次输入", llm, config)
    return outcome, llm


def test_passes_first_time():
    outcome, llm = run(['{"value": 20}'])
    assert outcome.draft == Draft(value=20)
    assert not outcome.exhausted and outcome.last_issues == []
    assert len(llm.calls) == 1
    assert llm.calls[0][1] == [
        {"role": "system", "content": "系统提示"},
        {"role": "user", "content": "本次输入"},
    ]


def test_retry_feeds_back_previous_output_and_issues():
    outcome, llm = run(['{"value": 1}', '{"value": 20}'])
    assert outcome.draft == Draft(value=20) and not outcome.exhausted
    second = llm.calls[1][1]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert second[2]["content"] == '{"value": 1}'
    assert "必须不小于 10" in second[3]["content"]
    assert "只修改有问题的地方" in second[3]["content"]
    assert [len(a.issues) for a in outcome.attempts] == [1, 0]


def test_parse_failure_also_triggers_retry():
    outcome, _ = run(["这不是 JSON", '{"value": 20}'])
    assert outcome.draft == Draft(value=20)
    assert outcome.attempts[0].issues[0].code == "invalid_json"


def test_exhausted_after_max_retries():
    outcome, llm = run(['{"value": 1}', '{"value": 2}', '{"value": 3}'])
    assert outcome.exhausted and outcome.draft is None
    assert len(llm.calls) == 3 and len(outcome.attempts) == 3
    assert outcome.last_issues[0].message == "必须不小于 10"
    assert outcome.attempts[-1].reply == '{"value": 3}'


def test_warnings_do_not_trigger_retry():
    outcome, llm = run(['{"value": 500}'])
    assert outcome.draft == Draft(value=500)
    assert outcome.warnings == ["这个数偏大"]
    assert len(llm.calls) == 1


def test_feedback_is_capped():
    def many(draft: Draft, _ctx) -> CheckResult:
        return CheckResult(issues=[ValidationIssue("x", f"a[{i}]", "不对") for i in range(30)])

    spec = NodeSpec(name="n1", draft_model=Draft, check=many)
    llm = FakeLLM({"n1": ['{"value": 1}'] * 3})
    run_with_repair(spec, None, "系统提示", "本次输入", llm, CONFIG)
    assert "另有 10 条" in llm.calls[1][1][3]["content"]


def test_custom_parse_function_is_used():
    def parse(text: str):
        return Draft(value=len(text)), []

    spec = NodeSpec(name="n1", draft_model=Draft, check=check, parse=parse)
    llm = FakeLLM({"n1": ["十二个字符的回复内容哦哦"]})
    outcome = run_with_repair(spec, 10, "系统提示", "本次输入", llm, CONFIG)
    assert outcome.draft == Draft(value=12)


def test_load_prompt_reads_version(tmp_path):
    (tmp_path / "nx.md").write_text("<!-- version: 3 -->\n你是编剧。\n", encoding="utf-8")
    assert load_prompt("nx", tmp_path) == (3, "你是编剧。")


def test_truncated_reply_gets_truncation_feedback():
    from dataclasses import replace

    class Truncating(FakeLLM):
        def complete(self, node, messages):
            response = super().complete(node, messages)
            return replace(response, truncated=len(self.calls) == 1)

    llm = Truncating({"n1": ['{"value": ', '{"value": 20}']})
    outcome = run_with_repair(SPEC, 10, "系统提示", "本次输入", llm, CONFIG)
    assert outcome.draft == Draft(value=20)
    assert outcome.attempts[0].issues[0].code == "truncated"
    assert "截断" in llm.calls[1][1][3]["content"]
    assert "代码围栏" not in llm.calls[1][1][3]["content"]


def test_prompt_override_reads_variant_then_falls_back(tmp_path):
    production = load_prompt("n3")
    production_n4 = load_prompt("n4")
    (tmp_path / "n3.md").write_text("<!-- version: 4 -->\n变体正文", encoding="utf-8")
    with prompt_override(tmp_path):
        assert load_prompt("n3") == (4, "变体正文")
        assert load_prompt("n4") == production_n4  # 目录里没有的节点读生产版本
    assert load_prompt("n3") == production


def test_identical_resubmission_is_called_out():
    """模型把上一次的内容原样交回时，反馈要点明“一字未改”（devlog #45：网文分集计划两轮都这样降级）。

    只有中间的重试接着对话；最后一次从头生成，所以这里多给一次重试。
    """
    config = CONFIG.model_copy(update={"max_repair_retries": 3})
    outcome, llm = run(['{"value": 3}', '{"value": 3}', '{"value": 20}'], config=config)
    assert not outcome.exhausted
    second, third = (call[1][-1]["content"] for call in llm.calls[1:3])
    assert "一字未改" not in second  # 第一次重试前没有可比较的上一次
    assert "一字未改" in third and "必须不小于 10" in third


def test_autofix_runs_before_check_and_notes_become_warnings():
    """程序能确定修好的小问题先修掉，不再让模型重试；修了什么写进提示给作者看（ADR-022）。"""

    def raise_to_minimum(draft: Draft, minimum: int):
        if draft.value < minimum:
            return Draft(value=minimum), [f"程序把 {draft.value} 补到了 {minimum}"]
        return draft, []

    spec = NodeSpec(name="n1", draft_model=Draft, check=check, autofix=raise_to_minimum)
    llm = FakeLLM({"n1": ['{"value": 1}']})
    outcome = run_with_repair(spec, 10, "系统提示", "本次输入", llm, CONFIG)
    assert outcome.draft == Draft(value=10) and not outcome.exhausted
    assert outcome.warnings == ["程序把 1 补到了 10"]
    assert len(llm.calls) == 1


def test_last_retry_starts_over_without_previous_output():
    """第 2 次重试常把上一次原样交回（devlog #60）：最后一次改为从头生成，不给模型可照抄的内容。"""
    outcome, llm = run(['{"value": 1}', '{"value": 2}', '{"value": 20}'])
    assert outcome.draft == Draft(value=20)
    second, third = llm.calls[1][1], llm.calls[2][1]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert [m["role"] for m in third] == ["system", "user"]
    assert third[0]["content"] == "系统提示"
    content = third[1]["content"]
    assert content.startswith("本次输入")
    assert "从头" in content and "必须不小于 10" in content
    assert '{"value": 2}' not in content


def test_fresh_retry_lists_each_earlier_issue_once():
    _, llm = run(['{"value": 1}', '{"value": 2}', '{"value": 3}'])
    assert llm.calls[2][1][1]["content"].count("必须不小于 10") == 1


def test_single_retry_keeps_the_conversation():
    """只允许重试 1 次时，这次重试仍接着对话改：第 1 次重试 73 次里 71 次有效（devlog #60）。"""
    config = CONFIG.model_copy(update={"max_repair_retries": 1})
    _, llm = run(['{"value": 1}', '{"value": 2}'], config=config)
    assert [m["role"] for m in llm.calls[1][1]] == ["system", "user", "assistant", "user"]


# ---- 软问题：退回重试，但重试用尽也不降级（ADR-025）----


def even(draft: Draft, minimum: int) -> list[ValidationIssue]:
    if draft.value % 2:
        return [ValidationIssue("odd", "value", "最好是偶数")]
    return []


SOFT_SPEC = NodeSpec(name="n1", draft_model=Draft, check=check, soft_check=even)


def run_soft(replies, config=CONFIG):
    llm = FakeLLM({"n1": replies})
    outcome = run_with_repair(SOFT_SPEC, 10, "系统提示", "本次输入", llm, config)
    return outcome, llm


def test_soft_issue_triggers_retry_with_feedback():
    outcome, llm = run_soft(['{"value": 21}', '{"value": 22}'])
    assert outcome.draft == Draft(value=22) and not outcome.exhausted
    assert outcome.warnings == []
    assert "最好是偶数" in llm.calls[1][1][-1]["content"]


def test_soft_issues_left_after_retries_keep_the_best_draft_without_fallback():
    # 第 2 次硬性问题、第 3 次软问题：取软问题最少的合格结果，一样多时取较新的
    outcome, llm = run_soft(['{"value": 21}', '{"value": 1}', '{"value": 23}'])
    assert len(llm.calls) == 3
    assert not outcome.exhausted and outcome.draft == Draft(value=23)
    assert outcome.last_issues == []
    assert any("重试 2 次后" in w and "value" in w for w in outcome.warnings)


def test_falls_back_to_earlier_soft_candidate_when_last_attempt_breaks():
    outcome, _ = run_soft(['{"value": 21}', '{"value": 23}', '{"value": 1}'])
    assert not outcome.exhausted and outcome.draft == Draft(value=23)


def test_soft_issues_are_fed_back_together_with_hard_issues():
    # 第一次重试就让模型看到全部问题；但只有硬性检查通过的结果才能留作候选
    outcome, llm = run_soft(['{"value": 1}', '{"value": 3}', '{"value": 5}'])
    assert outcome.exhausted and outcome.draft is None
    assert [i.code for i in outcome.attempts[0].issues] == ["too_small", "odd"]
    assert "最好是偶数" in llm.calls[1][1][-1]["content"]

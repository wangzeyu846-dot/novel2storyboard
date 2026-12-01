"""评测的预算：累计花了多少、这次实验最多要花多少（设计文档的费用表，评测阶段预算 18 元）。

预算按“已花费 + 本次报价”判断，超过就在调用模型之前停下。已花费从调用记录里汇总，
而不是另记一个账本：调用记录是每次真实调用时写下的，不会和实际花费对不上。
"""

import json
import math
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from pathlib import Path

from novel2storyboard.eval.baseline import BASELINE, EPISODE_STEP, PIPELINE, PLAN_STEP
from novel2storyboard.eval.calls import CALLS_DIR
from novel2storyboard.eval.compare import CompareTask
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.eval.materials import judge_materials
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import (  # 估算口径和流水线保持一致，不另写一份
    TOKENS_PER_CHAR,
    BudgetExceeded,
    CostEstimate,
    Unit,
    estimate_unit,
    estimate_unit_cost,
    expected_cost,
    middle_episode_chars,
    worst_cost,
)
from novel2storyboard.pipeline.llm import LLMClient, LLMResponse, Messages, cost_of
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.repair import load_prompt, prompt_override, render_input
from novel2storyboard.pipeline.store import SOURCE, RunStore

EVAL_BUDGET = 18.0  # 元，按高峰价记账
# 评委每个指标的输出（分数、理由、证据）约 250 tokens。初值，前几次评委调用后再按实测校准
JUDGE_TOKENS_PER_METRIC = 250


def call_records(evalruns: Path) -> Iterator[tuple[str, dict]]:
    """evalruns/ 下全部真实调用记录（kind == "call"），连同它所属的实验（第一级目录名）。

    累计花费和报告里的分列花费都从这里取，口径只有一份。
    """
    if not evalruns.is_dir():
        return
    for path in sorted(evalruns.rglob("*.json")):
        if path.parent.name != CALLS_DIR:
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("kind") == "call":
            parts = path.relative_to(evalruns).parts
            yield (parts[0] if len(parts) > 2 else "（根目录）"), record


def spent(evalruns: Path) -> float:
    """所有评测运行到目前为止的累计花费（元）：evalruns/ 下全部调用记录的费用之和。"""
    return sum(record.get("cost", 0.0) for _, record in call_records(evalruns))


def _judge_unit(store: RunStore, source: Source, key: str, judge_node: str) -> Unit:
    rubric = load_rubric(key.split("/", 1)[0])
    chars = (
        len(render_input(judge_materials(store, source, key)))
        + len(load_prompt("judge")[1])
        + len(rubric.text)
    )
    input_tokens = math.ceil(chars * TOKENS_PER_CHAR)
    return (judge_node, input_tokens, len(rubric.metrics) * JUDGE_TOKENS_PER_METRIC)


def _costs(config: PipelineConfig, units: list[Unit]) -> tuple[float, float]:
    """(预计, 最坏)。"""
    return (
        sum(expected_cost(config, *u) for u in units),
        sum(worst_cost(config, *u) for u in units),
    )


def _header(calls: int, attempts: int, expected: float, worst: float) -> str:
    return (
        f"本次评测还需要调用模型 {calls} 次，一切顺利时预计约 {expected:.2f} 元；"
        f"如果每次都重试到上限，最多 {calls * attempts} 次、最坏约 {worst:.2f} 元（粗略估算）。"
    )


def estimate_experiment(
    evalset: Path,
    config: PipelineConfig,
    *,
    judge_keys: list[str],
    rerun_keys: list[str] | None = None,
    judge_node: str = "judge",
    prompt_dir: Path | None = None,
) -> CostEstimate:
    """估算这次实验最多要花多少钱。

    judge_keys、rerun_keys 每个元素对应一次评委调用、一次重新生成，重复的样本重复列出。
    重新生成之后的产物还不存在，评委的输入量用冻结产物的材料代替：同一个节点的产物篇幅相近。
    """
    store = RunStore(evalset / "run")
    source = store.read(SOURCE, Source)
    # 变体 Prompt 的长度不同，估算要用变体那一份
    with prompt_override(prompt_dir) if prompt_dir else nullcontext():
        reruns = [estimate_unit_cost(source, config, key, store) for key in rerun_keys or []]
    judges = [_judge_unit(store, source, key, judge_node) for key in judge_keys]
    attempts = config.max_repair_retries + 1
    rerun_cost = sum(e.max_cost for e in reruns)
    rerun_expected = sum(e.expected_cost for e in reruns)
    judge_expected, judge_cost = _costs(config, judges)
    calls = sum(e.calls for e in reruns) + len(judges)
    max_calls = sum(e.max_calls for e in reruns) + len(judges) * attempts
    expected, worst = rerun_expected + judge_expected, rerun_cost + judge_cost
    lines = [_header(calls, attempts, expected, worst)]
    if reruns:
        lines.append(
            f"  重新生成：{len(reruns)} 次，预计约 {rerun_expected:.2f} 元，最坏约 {rerun_cost:.2f} 元"
        )
    if judges:
        model = config.model_for(judge_node).name
        lines.append(
            f"  评委（{judge_node}，使用 {model}）：{len(judges)} 次，"
            f"预计约 {judge_expected:.2f} 元，最坏约 {judge_cost:.2f} 元"
        )
    return CostEstimate(calls, max_calls, worst, "\n".join(lines), expected)


# ---- 实验 1：拆节点 vs 一次生成 ----


def _run_units(source: Source, config: PipelineConfig, episodes: int) -> list[Unit]:
    """拆节点一方一次完整运行的各次调用，顺序和产物的键一致。还没分集，每集按目标字数的中间值算。"""
    chars = middle_episode_chars(config)
    units = [estimate_unit("n1", source, c.chapter) for c in source.chapters]
    units += [estimate_unit("n2", source), estimate_unit("n3", source)]
    for _ in range(episodes):
        units += [
            estimate_unit("n4", source, episode_chars=chars),
            estimate_unit("n5", source, episode_chars=chars),
        ]
    return units


def _merged(node: str, units: list[Unit]) -> Unit:
    """对照组把几次调用合成一次：读入和输出最多是拆开时各次之和（各节点 Prompt 也算在内）。"""
    return (node, sum(u[1] for u in units), sum(u[2] for u in units))


def _generation_units(
    source: Source, config: PipelineConfig, variant: str, episodes: int
) -> list[Unit]:
    units = _run_units(source, config, episodes)
    if variant == PIPELINE:
        return units
    stage1 = len(source.chapters) + 2
    pairs = [units[i : i + 2] for i in range(stage1, len(units), 2)]
    return [_merged(PLAN_STEP, units[:stage1]), *(_merged(EPISODE_STEP, pair) for pair in pairs)]


def _judge_unit_before(unit: Unit, judge_node: str) -> Unit:
    """产物还没生成时估评委的调用：评委读的材料约等于生成它的那次调用的读入加输出。"""
    node, input_tokens, output_tokens = unit
    rubric = load_rubric(node)
    prompt_tokens = math.ceil((len(load_prompt("judge")[1]) + len(rubric.text)) * TOKENS_PER_CHAR)
    reading = input_tokens + output_tokens + prompt_tokens
    return (judge_node, reading, len(rubric.metrics) * JUDGE_TOKENS_PER_METRIC)


def estimate_compare(
    source: Source,
    config: PipelineConfig,
    tasks: list[CompareTask],
    *,
    episodes: int,
    judge_node: str = "judge",
) -> CostEstimate:
    """估算实验 1 还要花多少钱：要生成的运行按完整运行估，已生成的只估评委，用真实产物算。"""
    runs = {PIPELINE: 0, BASELINE: 0}
    generated: dict[str, list[Unit]] = {PIPELINE: [], BASELINE: []}
    judges: list[Unit] = []
    for task in tasks:
        if task.generate:
            runs[task.variant] += 1
            generated[task.variant] += _generation_units(source, config, task.variant, episodes)
            produced = _run_units(source, config, episodes)  # 两边的产物相同，评委的花费也按同样估
            judges += [_judge_unit_before(unit, judge_node) for unit in produced]
        else:
            store = RunStore(task.dest)
            keys = [key for key in task.judge_keys or [] if store.exists(key)]
            judges += [_judge_unit(store, source, key, judge_node) for key in keys]
    calls = sum(len(units) for units in generated.values()) + len(judges)
    attempts = config.max_repair_retries + 1
    parts = {variant: _costs(config, units) for variant, units in generated.items()}
    judge_expected, judge_worst = _costs(config, judges)
    expected = sum(e for e, _ in parts.values()) + judge_expected
    worst = sum(w for _, w in parts.values()) + judge_worst
    lines = [_header(calls, attempts, expected, worst)]
    for variant, label in ((PIPELINE, "拆节点一方"), (BASELINE, "对照组")):
        if runs[variant]:
            lines.append(
                f"  {label}：{runs[variant]} 次完整运行（每次到前 {episodes} 集），"
                f"预计约 {parts[variant][0]:.2f} 元，最坏约 {parts[variant][1]:.2f} 元"
            )
    if judges:
        model = config.model_for(judge_node).name
        lines.append(
            f"  评委（{judge_node}，使用 {model}）：{len(judges)} 次，"
            f"预计约 {judge_expected:.2f} 元，最坏约 {judge_worst:.2f} 元"
        )
    return CostEstimate(calls, calls * attempts, worst, "\n".join(lines), expected)


def within_budget(
    estimate: CostEstimate, evalruns: Path, out: Callable[[str], None], *, hint: str
) -> bool:
    """按“已花费 + 本次预计花费”判断（用户决定，2026-11-18）。

    最坏情况假设每次都重试到上限，严重高估，按它判断连完整的对照实验都跑不了；
    实际花得比预计多时，由 EvalBudgetGuard 在运行中停下。
    hint 是超预算时怎么缩小范围的建议，各命令能用的参数不同，由调用方给。
    """
    already = spent(evalruns)
    out(estimate.detail)
    out(f"已花费 {already:.2f} 元 / 预算 {EVAL_BUDGET:g} 元")
    if already + estimate.expected_cost > EVAL_BUDGET:
        out(
            f"已花费 {already:.2f} 元，加上这次预计约 {estimate.expected_cost:.2f} 元，"
            f"超过评测预算 {EVAL_BUDGET:g} 元，已停止，没有调用模型。"
            f"{hint}，或者先和作者商量是否调整预算"
        )
        return False
    if already + estimate.max_cost > EVAL_BUDGET:
        out(f"提醒：最坏情况会超过预算；运行中累计花费一到 {EVAL_BUDGET:g} 元就会自动停下")
    return True


class EvalBudgetGuard:
    """评测全程的费用保护：累计花费（以前的 + 这次的）一到预算，下一次调用之前就停下。

    报价按“预计费用”放行，万一实际重试多、花得比预计多，靠它兜底（用户决定，2026-11-18）。
    在调用之前检查而不是之后：调用之后再抛错，这次已经花掉的钱就来不及记账了。
    所以最多超出最后一次调用的费用（通常几分钱到一两毛）。
    """

    def __init__(self, inner: LLMClient, config: PipelineConfig, already: float):
        self._inner, self._config, self._already = inner, config, already
        self._total = 0.0

    def complete(self, node: str, messages: Messages) -> LLMResponse:
        spent_now = self._already + self._total
        if spent_now >= EVAL_BUDGET:
            raise BudgetExceeded(
                f"评测累计花费约 {spent_now:.2f} 元，已达到评测预算 {EVAL_BUDGET:g} 元，已停止"
            )
        response = self._inner.complete(node, messages)
        self._total += cost_of(response, self._config.model_for(node))
        return response

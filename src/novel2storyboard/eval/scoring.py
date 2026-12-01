"""评委打分：算程序指标、请评委、组成一行结果。节点评测、重跑样本和实验 1 共用。

从 experiments.py 拆出（保持单文件不超过 300 行），行为不变。
"""

import json

from novel2storyboard.eval.genstats import GenerationStats
from novel2storyboard.eval.judge import load_rubric, run_judge, verdict_notes
from novel2storyboard.eval.metrics import node_metrics
from novel2storyboard.eval.results import ResultRow
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import MeteredLLM
from novel2storyboard.pipeline.llm import cost_of
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.repair import RepairOutcome
from novel2storyboard.pipeline.store import SOURCE, RunStore
from novel2storyboard.schema.enums import ShotStatus

_DEGRADED_NOTE = "产物是降级结果（或含需人工处理的镜头），分数仅供参考"


# ---- 评委打分 ----


def _is_degraded(store: RunStore, key: str) -> bool:
    data = json.loads(store.read_text(key))
    if data.get("degraded") is True:
        return True
    episode = data.get("episode")
    scenes = episode.get("scenes", []) if isinstance(episode, dict) else []
    return any(
        shot.get("status") == ShotStatus.NEEDS_HUMAN
        for scene in scenes
        for shot in scene.get("shots", [])
    )


def _judge_failure(outcome: RepairOutcome) -> str:
    problems = "；".join(issue.message for issue in outcome.last_issues[:5])
    return (
        f"评委连续 {len(outcome.attempts)} 次输出不合格，不计入平均分。最后一次的问题：{problems}"
    )


def judged_row(
    store: RunStore,
    key: str,
    judge: MeteredLLM,
    config: PipelineConfig,
    ident: dict,
    stats: GenerationStats | None,
    prompt_version: int | None,
) -> ResultRow:
    """算程序指标、请评委打分，组成一行结果。程序指标在评委之前算，免得评委失败时连它也丢了。

    stats 是产出它的那次生成的统计摘要；没有调用记录（比如旧的冻结目录）时为空。
    """
    source = store.read(SOURCE, Source)
    padded = stats.padded_shots if stats else None
    metrics = node_metrics(store, key, source, config, padded_shots=padded)
    node = ident["judge_node"]
    # 评委记录挂在 “评委节点/产物键” 名下，不和这个产物自己的生成记录混在一起
    judge.unit = f"{node}/{key}"
    verdict, outcome = run_judge(store, source, key, judge, config, node=node)
    spec = config.model_for(node)
    judge_cost = sum(cost_of(attempt.response, spec) for attempt in outcome.attempts)
    degraded = _is_degraded(store, key)
    if verdict is None:  # 评委失败也注明降级，否则这条信息会随评委失败一起丢掉
        status, scores = "judge_failed", {}
        reason = _judge_failure(outcome) + (f"；{_DEGRADED_NOTE}" if degraded else "")
    else:
        scores = {s.metric: s.score for s in verdict.scores}
        # 降级的产物照样打分：它是流程真实会交出去的东西，分数低正说明了问题
        status, reason = ("degraded", _DEGRADED_NOTE) if degraded else ("ok", None)
    notes = verdict_notes(verdict) if verdict else {}
    return ResultRow(
        **ident,
        status=status,
        reason=reason,
        metrics=metrics,
        scores=scores,
        judge_notes=notes,
        calls=stats.calls if stats else None,
        prompt_version=prompt_version,
        judge_cost=judge_cost,
        rubric_version=load_rubric(key.split("/", 1)[0]).version,
    )

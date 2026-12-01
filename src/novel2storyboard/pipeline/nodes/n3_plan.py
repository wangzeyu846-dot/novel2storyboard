"""N3 剧情压缩与分集：对每个情节点做“保留 / 合并 / 删除”的取舍，并排成若干集（设计文档 6.4）。

传统做法是让模型把几千字“缩写”成几百字，删了什么、为什么删，作者看不到。
这里把压缩变成对情节点做带理由的取舍：作者在审核点 1 看到的是一张取舍清单，
可以直接改；“情节保留度”也可以直接算出来。
"""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from novel2storyboard.pipeline.config import EpisodeTargets, PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import (
    ChapterUnderstanding,
    Importance,
    PlotPoint,
)
from novel2storyboard.pipeline.nodes.n3_estimate import (
    ESTIMATE_SLACK_SEC,
    estimate_seconds,
    overlong_episodes,
)
from novel2storyboard.pipeline.nodes.n3_merges import flatten_merges
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    RepairOutcome,
    describe_failure,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.schema import PLACEHOLDER
from novel2storyboard.schema.common import (
    NonEmptyStr,
    StrictModel,
    ValidationIssue,
    find_duplicates,
)
from novel2storyboard.schema.episode import SYNOPSIS_SUGGESTED_CHARS, Synopsis
from novel2storyboard.schema.ids import next_seq_id


class DecisionKind(StrEnum):
    KEEP = "keep"
    MERGE = "merge"
    DROP = "drop"


class Decision(StrictModel):
    plot_point_id: NonEmptyStr
    decision: DecisionKind
    merged_into: NonEmptyStr | None = None
    reason: NonEmptyStr | None = None


class EpisodeOutlineDraft(StrictModel):
    title: NonEmptyStr
    synopsis: Synopsis
    plot_point_ids: list[NonEmptyStr] = Field(min_length=1)
    hook: NonEmptyStr


class PlanReply(StrictModel):
    """模型输出的草稿。"""

    decisions: list[Decision]
    episodes: list[EpisodeOutlineDraft] = Field(min_length=1)


class EpisodeOutline(EpisodeOutlineDraft):
    episode_id: str


class EpisodePlan(StrictModel):
    """分集计划（存盘；作者在审核点 1 编辑）。播放顺序以 episodes 的排列为准。"""

    format_version: Literal["0.1"] = "0.1"
    decisions: list[Decision]
    episodes: list[EpisodeOutline] = Field(min_length=1)
    degraded: bool = False
    issues: list[str] = Field(default_factory=list)

    def episode(self, episode_id: str) -> EpisodeOutline:
        return next(e for e in self.episodes if e.episode_id == episode_id)

    def points_of(self, episode_id: str) -> list[str]:
        """这一集保留的情节点，加上合并进它们的情节点，按原文顺序。"""
        kept = set(self.episode(episode_id).plot_point_ids)
        return [
            d.plot_point_id
            for d in self.decisions
            if (d.decision == DecisionKind.KEEP and d.plot_point_id in kept)
            or (d.decision == DecisionKind.MERGE and d.merged_into in kept)
        ]


def check_plan(
    plan: PlanReply | EpisodePlan,
    plot_points: list[PlotPoint],
    source: Source,
    targets: EpisodeTargets,
) -> CheckResult:
    """检查草稿，也用于审核点 1 重查作者改过的结果。"""
    result = CheckResult()
    known = {p.plot_point_id: p for p in plot_points}
    order = {p.plot_point_id: i for i, p in enumerate(plot_points)}
    by_id = {d.plot_point_id: d for d in plan.decisions}
    kept = {pid for pid, d in by_id.items() if d.decision == DecisionKind.KEEP}

    def add(code: str, where: str, message: str) -> None:
        result.issues.append(ValidationIssue(code, where, message))

    for pid in known:
        if pid not in by_id:
            add(
                "missing_decision",
                "decisions",
                f"情节点 {pid} 没有给出决定，每个情节点都要有一个决定",
            )
    for pid in find_duplicates(d.plot_point_id for d in plan.decisions):
        add("duplicate_decision", "decisions", f"情节点 {pid} 有不止一个决定")
    for index, d in enumerate(plan.decisions):
        where = f"decisions[{index}]"
        if d.plot_point_id not in known:
            add("unknown_plot_point", where, f"情节点 {d.plot_point_id} 不存在")
            continue
        if d.decision == DecisionKind.MERGE and (
            d.merged_into not in kept or d.merged_into == d.plot_point_id
        ):
            message = f"情节点 {d.plot_point_id} 的合并目标必须是另一个被保留（keep）的情节点，当前是 {d.merged_into}"
            add("invalid_merge", where, message)
        elif d.decision != DecisionKind.KEEP and d.reason is None:
            add("missing_reason", where, f"情节点 {d.plot_point_id} 被合并或删除，必须写明理由")

    assigned = [pid for e in plan.episodes for pid in e.plot_point_ids]
    for index, episode in enumerate(plan.episodes):
        for pid in episode.plot_point_ids:
            if pid not in kept:
                message = f"第 {index + 1} 集包含了情节点 {pid}，但它不是被保留（keep）的情节点"
                add("not_kept_plot_point", f"episodes[{index}].plot_point_ids", message)
    # 未知编号已在上面报告；排序只比较有原文位置的点，避免掩盖原问题。
    for pid in sorted((kept & known.keys()) - set(assigned), key=order.__getitem__):
        add("unassigned_plot_point", "episodes", f"被保留的情节点 {pid} 没有分到任何一集")
    for pid in find_duplicates(pid for pid in assigned if pid in kept):
        add("duplicate_assignment", "episodes", f"情节点 {pid} 被分到了不止一集")

    sequence = [pid for pid in assigned if pid in kept and pid in known]
    for earlier, later in itertools.pairwise(sequence):
        if order[later] < order[earlier]:
            message = f"情节点 {later} 排在了 {earlier} 后面，但它在原文里更靠前；第一版要求按原文顺序分集"
            add("out_of_order", "episodes", message)

    if not result.issues:
        result.warnings = _plan_warnings(plan, known, source, targets)
    return result


def _plan_warnings(
    plan: PlanReply | EpisodePlan,
    known: dict[str, PlotPoint],
    source: Source,
    targets: EpisodeTargets,
) -> list[str]:
    warnings = [
        f"主线情节点 {d.plot_point_id}（{known[d.plot_point_id].summary}）被删除了，请确认故事还讲得通"
        for d in plan.decisions
        if d.decision == DecisionKind.DROP and known[d.plot_point_id].importance == Importance.CORE
    ]
    warnings += [
        f"第 {index} 集的梗概有 {len(e.synopsis)} 字，超过建议的 {SYNOPSIS_SUGGESTED_CHARS} 字，审核时可以精简"
        for index, e in enumerate(plan.episodes, start=1)
        if len(e.synopsis) > SYNOPSIS_SUGGESTED_CHARS
    ]
    # 估算平均误差约 15 秒：超过上限 15 秒、或不到下限的一半才提醒（ADR-025）
    low, high = targets.duration_sec[0] // 2, targets.duration_sec[1] + ESTIMATE_SLACK_SEC
    chapters = {chapter.chapter for chapter in source.chapters}
    for index, episode in enumerate(plan.episodes, start=1):
        kept = set(episode.plot_point_ids)
        members = [
            known[d.plot_point_id]
            for d in plan.decisions
            if d.plot_point_id in kept or d.merged_into in kept
        ]
        # 作者可能写错章节号；不能让软提示的估算异常掩盖审核的 invalid_id。
        if any(point.chapter not in chapters for point in members):
            continue
        seconds = round(
            sum(estimate_seconds(source, p.chapter, p.paragraphs, targets) for p in members)
        )
        if not low <= seconds <= high:
            warnings.append(
                f"第 {index} 集按原文预计约 {seconds} 秒，明显偏离一集的目标（{low}～{high} 秒以内较合适）"
            )
    return warnings


def assemble_plan(reply: PlanReply, confirmed_ids: Sequence[str] = ()) -> EpisodePlan:
    """补上剧集编号。重新生成时，前几集沿用已确认过的编号，新增的集取“最大编号加 1”。"""
    ids = list(confirmed_ids[: len(reply.episodes)])
    used = list(confirmed_ids)
    while len(ids) < len(reply.episodes):
        ids.append(next_seq_id("E", used))
        used.append(ids[-1])
    episodes = [
        EpisodeOutline(**e.model_dump(), episode_id=eid)
        for e, eid in zip(reply.episodes, ids, strict=True)
    ]
    return EpisodePlan(decisions=reply.decisions, episodes=episodes)


def fallback_plan(understandings: list[ChapterUnderstanding], reasons: list[str]) -> EpisodePlan:
    """保底结果：所有情节点都保留，每章一集，标题和钩子等作者补充。"""
    decisions = [
        Decision(plot_point_id=p.plot_point_id, decision=DecisionKind.KEEP)
        for u in understandings
        for p in u.plot_points
    ]
    episodes = [
        EpisodeOutline(
            episode_id=f"E{seq:02d}",
            title=PLACEHOLDER,
            synopsis=PLACEHOLDER,
            plot_point_ids=[p.plot_point_id for p in u.plot_points],
            hook=PLACEHOLDER,
        )
        for seq, u in enumerate(understandings, start=1)
    ]
    return EpisodePlan(decisions=decisions, episodes=episodes, degraded=True, issues=list(reasons))


def n3_input(
    plot_points: list[PlotPoint], targets: EpisodeTargets, source: Source
) -> dict[str, Any]:
    """这个节点实际读入的内容：只有情节点（不含原文），外加每个情节点预计拍成多少秒。

    给秒数而不是原文字数：对白多的段落念得慢，同样的字数拍出来长得多（ADR-025）。
    """
    fields = {"plot_point_id", "chapter", "summary", "importance", "characters"}
    return {
        "plot_points": [
            {
                **p.model_dump(mode="json", include=fields),
                "estimated_sec": round(estimate_seconds(source, p.chapter, p.paragraphs, targets)),
            }
            for p in plot_points
        ],
        "targets": {"duration_sec": list(targets.duration_sec)},
    }


@dataclass
class N3Context:
    plot_points: list[PlotPoint]
    source: Source
    targets: EpisodeTargets


N3 = NodeSpec(
    name="n3",
    draft_model=PlanReply,
    check=lambda reply, ctx: check_plan(reply, ctx.plot_points, ctx.source, ctx.targets),
    soft_check=overlong_episodes,
    autofix=flatten_merges,
)


def run_n3(
    understandings: list[ChapterUnderstanding],
    source: Source,
    llm: LLMClient,
    config: PipelineConfig,
    confirmed_ids: Sequence[str] = (),
) -> tuple[EpisodePlan, RepairOutcome[PlanReply]]:
    plot_points = [p for u in understandings for p in u.plot_points]
    ctx = N3Context(plot_points, source, config.targets)
    _, system_prompt = load_prompt("n3")
    user_prompt = render_input(n3_input(plot_points, config.targets, source))
    outcome = run_with_repair(N3, ctx, system_prompt, user_prompt, llm, config)
    if outcome.draft is None:
        return fallback_plan(understandings, describe_failure(outcome)), outcome
    return assemble_plan(outcome.draft, confirmed_ids), outcome

"""七步概览由核心状态和任务进度组成，不运行模型、不另算报价。"""

import re

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    STATUS_LABELS,
    RunStore,
    Status,
    board_key,
    script_key,
)
from novel2storyboard.pipeline.units import stage1_keys
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.models import (
    AdaptationParameters,
    JobSnapshot,
    PipelineStep,
    ProjectOverview,
    ProjectSummary,
    UnitSnapshot,
)
from novel2storyboard.server.views.overview import unit_label


def plan_episode_ids(plan: EpisodePlan | None) -> list[str]:
    """总览与导出共用集号校验；不能在转换成集合后才检查重复。"""
    episodes = [e.episode_id for e in plan.episodes] if plan else []
    if len(episodes) != len(set(episodes)) or any(
        not re.fullmatch(r"E\d{2,}", e) for e in episodes
    ):
        raise ValueError("分集计划中的编号无效。")
    return episodes


def build_overview(
    store: RunStore,
    source: Source,
    summary: ProjectSummary,
    parameters: AdaptationParameters,
    job: JobSnapshot | None,
    *,
    busy: bool,
    included_episodes: set[str] | None = None,
) -> ProjectOverview:
    current = review1_is_current(store)
    plan_key = PLAN if current else PLAN_DRAFT
    if not store.exists(plan_key):
        plan_key = PLAN if store.exists(PLAN) else PLAN_DRAFT
    plan = store.read(plan_key, EpisodePlan) if store.exists(plan_key) else None
    episodes = plan_episode_ids(plan)
    groups = [
        ("n1", "章节理解", stage1_keys(source)[:-2]),
        ("n2", "设定库", [BIBLE_DRAFT]),
        ("n3", "分集计划", [PLAN_DRAFT]),
        ("review1", "审核点 1", ["review1"]),
        ("n4", "剧本", [script_key(e) for e in episodes]),
        ("n5", "分镜", [board_key(e) for e in episodes]),
        ("review2", "审核点 2", [f"review2/{e}" for e in episodes]),
    ]
    units: dict[str, UnitSnapshot] = {}
    for key in [key for _, _, keys in groups for key in keys]:
        if key == "review1":
            status = (
                "approved"
                if current
                else "awaiting_review"
                if all(store.exists(k) for k in stage1_keys(source))
                else "pending"
            )
            units[key] = UnitSnapshot(
                key=key,
                label="审核点 1",
                status=status,
                status_label=STATUS_LABELS[Status(status)],
                stale_reason="确认后内容已变化，请重新审核。"
                if store.exists(PLAN) and not current
                else None,
                degraded=False,
                warnings=[],
                failure=None,
            )
            continue
        review = key.startswith("review2/")
        actual = board_key(key.split("/")[1]) if review else key
        state = store.state(actual)
        status = (
            state.status.value
            if store.exists(actual) or state.status == Status.FAILED
            else "pending"
        )
        if review and status not in {"approved", "pending", "failed"}:
            status = "awaiting_review"
        if not review and job and job.current_key == key:
            status = "running"
        warnings = list(state.warnings)
        if (
            included_episodes is not None
            and (key.startswith(("n4/", "n5/", "review2/")))
            and key.split("/")[1] not in included_episodes
        ):
            warnings = ["示例未收录这一集的剧本和分镜。"]
            status = "pending"
        units[key] = UnitSnapshot(
            key=key,
            label=f"第 {int(key.split('/')[1][1:])} 集审核" if review else unit_label(key),
            status=status,
            status_label=STATUS_LABELS[Status(status)],
            stale_reason=state.stale_reason,
            degraded=state.degraded and status != "approved",
            warnings=warnings,
            failure="这个产物生成失败，请检查后重新报价。" if state.failure else None,
        )
    # 不在新计划中的旧产物仍保留在概览，作者可以看见其过期原因。
    for key in store.keys("n4/") + store.keys("n5/"):
        if key in units or key.endswith(".pristine"):
            continue
        state = store.state(key)
        units[key] = UnitSnapshot(
            key=key,
            label=unit_label(key),
            status=state.status.value,
            status_label=STATUS_LABELS[state.status],
            stale_reason=state.stale_reason,
            degraded=state.degraded and state.status != Status.APPROVED,
            warnings=list(state.warnings),
            failure="这个产物生成失败，请检查后重新报价。" if state.failure else None,
        )
    steps = []
    for stage, label, keys in groups:
        items = [units[key] for key in keys]
        statuses = {item.status for item in items}
        status = (
            "running"
            if "running" in statuses
            else next(iter(statuses))
            if len(statuses) == 1
            else "mixed"
            if statuses
            else "pending"
        )
        steps.append(
            PipelineStep(
                id=stage,
                label=label,
                status=status,
                unit_keys=keys,
                warning_count=sum(len(u.warnings) for u in items),
                degraded_count=sum(u.degraded for u in items),
                stale_count=sum(u.stale_reason is not None for u in items),
            )
        )
    blocked = []
    if summary.is_example:
        blocked.append(
            Issue(
                code="read_only_example",
                where="projectId",
                message="示例作品只供浏览，不能修改或运行。",
            )
        )
    if busy:
        blocked.append(
            Issue(code="job_busy", where="jobId", message="已有任务正在运行，请结束后再开始。")
        )
    if not current and all(store.exists(k) for k in stage1_keys(source)):
        blocked.append(Issue(code="review_required", where="review1", message="请先完成审核点 1。"))
    if job:
        summary = summary.model_copy(update={"stage": "running", "stage_label": "运行中"})
    return ProjectOverview(
        project=summary,
        parameters=parameters,
        steps=steps,
        units=list(units.values()),
        active_job_id=job.job_id if job else None,
        can_run=not blocked,
        can_edit_parameters=not summary.read_only and job is None,
        blocked_issues=blocked,
    )

"""书架只读摘要；状态仍以核心审核关口及产物记录为准。"""

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import (
    PLAN,
    PLAN_DRAFT,
    SOURCE,
    RunStore,
    Status,
    board_key,
    script_key,
)
from novel2storyboard.pipeline.units import stage1_keys
from novel2storyboard.server.models import ProjectStage, ProjectSummary
from novel2storyboard.server.project_index import ProjectRecord

_LABELS = {
    "new": "待运行",
    "running": "运行中",
    "review1": "待审核点 1",
    "review2": "待审核点 2",
    "done": "已完成",
    "failed": "运行失败",
}


def unreadable_summary(record: ProjectRecord) -> ProjectSummary:
    """坏作品只使用索引信息；未知费用不伪装成零花费。"""
    return ProjectSummary(
        project_id=record.project_id,
        name=record.name,
        is_example=False,
        read_only=False,
        chapter_count=0,
        episode_count=None,
        stage="failed",
        stage_label="作品数据无法读取",
        spent_yuan=None,
        cost_source="unavailable",
        updated_at=record.updated_at,
    )


def summarize(record: ProjectRecord, store: RunStore) -> ProjectSummary:
    source = store.read(SOURCE, Source)
    current = review1_is_current(store)
    plan_key = PLAN if current else PLAN_DRAFT
    plan = store.read(plan_key, EpisodePlan) if store.exists(plan_key) else None
    units = stage1_keys(source)
    if current and plan is not None:
        units += [
            key
            for episode in plan.episodes
            for key in (script_key(episode.episode_id), board_key(episode.episode_id))
        ]
    states = {key: store.state(key) for key in units}
    stage: ProjectStage = "new"
    if any(state.status == Status.RUNNING for state in states.values()):
        stage = "running"
    elif any(state.status == Status.FAILED for state in states.values()):
        stage = "failed"
    elif not current:
        stage = "review1" if all(store.exists(key) for key in stage1_keys(source)) else "new"
    elif plan is not None:
        boards = [board_key(episode.episode_id) for episode in plan.episodes]
        complete = (
            bool(boards)
            and all(
                store.exists(key)
                and states[key].status == Status.APPROVED
                and not store.is_modified(key)
                for key in boards
            )
            and not any(state.stale_reason for state in states.values())
        )
        stage = "done" if complete else "review2"
    label = _LABELS[stage]
    if stage == "review1" and store.exists(PLAN):
        label = "需重新确认审核点 1"
    if (
        stage == "review2"
        and plan is not None
        and not all(store.exists(board_key(e.episode_id)) for e in plan.episodes)
    ):
        label = "待继续生成"
    return ProjectSummary(
        project_id=record.project_id,
        name=record.name,
        is_example=False,
        read_only=False,
        chapter_count=len(source.chapters),
        episode_count=len(plan.episodes) if plan else None,
        stage=stage,
        stage_label=label,
        spent_yuan=store.total_cost(),
        cost_source="recorded",
        updated_at=record.updated_at,
    )

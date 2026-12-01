"""读取概览中的产物状态与中文名称。每次从运行目录读取最新状态。"""

import re
from dataclasses import dataclass, field

from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    SETTINGS,
    SOURCE,
    STATUS_LABELS,
    RunStore,
    Status,
)

_FIXED_LABELS = {
    BIBLE_DRAFT: "设定库草稿",
    PLAN_DRAFT: "分集计划",
    BIBLE: "正式设定库",
    PLAN: "正式分集计划",
    POINTS: "情节点快照",
}
_KEYED = (
    (re.compile(r"n1/ch(\d+)"), "第 {} 章理解"),
    (re.compile(r"n4/E(\d+)"), "第 {} 集剧本"),
    (re.compile(r"n5/E(\d+)"), "第 {} 集分镜"),
)


@dataclass(frozen=True)
class UnitRow:
    key: str
    label: str  # 中文名，如“第 1 集分镜”
    status: str  # 中文状态，和 n2s status 一致
    degraded: bool
    stale_reason: str | None
    warnings: list[str] = field(default_factory=list)
    failure: str | None = None


def unit_label(key: str) -> str:
    if key in _FIXED_LABELS:
        return _FIXED_LABELS[key]
    for pattern, template in _KEYED:
        match = pattern.fullmatch(key)
        if match:
            return template.format(int(match.group(1)))
    return key


def overview(store: RunStore) -> list[UnitRow]:
    """每个产物一行。跳过原文、项目设置和分镜的原始输出，和 n2s status 列的一致。"""
    rows = []
    for key in store.keys(""):
        if key in (SOURCE, SETTINGS) or key.endswith(".pristine"):
            continue
        state = store.state(key)
        rows.append(
            UnitRow(
                key=key,
                label=unit_label(key),
                status=STATUS_LABELS[state.status],
                # 已确认的不再标降级：作者已处理过，和命令行一致
                degraded=state.degraded and state.status != Status.APPROVED,
                stale_reason=state.stale_reason,
                warnings=list(state.warnings),
                failure=state.failure,
            )
        )
    return rows

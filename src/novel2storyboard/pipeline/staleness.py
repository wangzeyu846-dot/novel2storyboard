"""过期判断（设计文档 7.4）：上游改了之后，哪些剧本和分镜需要作者处理。

每个产物都记录了生成时“实际读入内容的指纹”。用当前的上游重新算一遍，不一样就标为过期。
过期的产物不自动删除、不自动重跑，由作者选择重跑（rerun）或确认仍然有效（keep）。
"""

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.store import (
    BIBLE,
    PLAN,
    POINTS,
    ArtifactError,
    RunStore,
    Status,
    board_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2, n4_fingerprint, n5_fingerprint

REMOVED_NOTE = "这一集已从分集计划中删除"
CHANGED_NOTE = "它依赖的分集计划、设定库或剧本，在它生成之后改过"


def refresh_staleness(store: RunStore, source: Source, config: PipelineConfig) -> list[str]:
    """重新计算第二段各产物“实际读入内容的指纹”，和生成时不同的标为过期。返回新标记的键。

    第一段的草稿不在这里判断：作者改了情节点之后，设定库草稿和分集计划是否还对得上，
    由审核点 1 的确认检查负责。
    """
    if not all(store.exists(key) for key in (PLAN, BIBLE, POINTS)):
        return []
    stage2 = Stage2.load(store)
    planned = set(stage2.episode_ids())
    newly: list[str] = []

    def judge(key: str, stamp: str | None, reason: str) -> None:
        state = store.state(key)
        if stamp is not None and stamp == state.input_fingerprint:
            if state.stale_reason in (CHANGED_NOTE, REMOVED_NOTE):
                store.clear_stale(key)
        elif state.stale_reason != reason:
            store.mark_stale(key, reason)
            newly.append(key)

    keys = store.keys("n4/") + store.keys("n5/")
    for episode_id in sorted({key.split("/")[1].split(".")[0] for key in keys}):
        removed = episode_id not in planned
        reason = REMOVED_NOTE if removed else CHANGED_NOTE
        if _usable(store, script_key(episode_id)):
            stamp = None if removed else n4_fingerprint(stage2, source, config, episode_id)
            judge(script_key(episode_id), stamp, reason)
        if _usable(store, board_key(episode_id)):
            stamp = None
            if not removed:
                try:
                    script = store.read(script_key(episode_id), Script)
                    stamp = n5_fingerprint(stage2, source, config, script)
                except ArtifactError:
                    stamp = None  # 剧本文件读不了，分镜也无从判断，按过期处理
            judge(board_key(episode_id), stamp, reason)
    return newly


def _usable(store: RunStore, key: str) -> bool:
    return store.exists(key) and store.state(key).status != Status.FAILED


def stale_units(store: RunStore) -> list[tuple[str, str]]:
    """全部带过期标记的剧本和分镜：(产物键, 原因)。"""
    return [
        (key, reason)
        for key in store.keys("n4/") + store.keys("n5/")
        if not key.endswith(".pristine") and (reason := store.state(key).stale_reason)
    ]

"""流程关口：判断能不能往下走（设计文档 6.8、7.4）。

运行、确认、重跑、查看状态都要用同样的判断，所以集中放在这里：
- 审核点 1 是否仍然有效（确认之后草稿、正式文件、项目设置都没被改动）；
- 内容里是否还有“【待人工补充】”；
- 已确认的分镜是否又被手改过。
"""

import json
from typing import Any

from pydantic import BaseModel

from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN,
    PLAN_DRAFT,
    POINTS,
    SETTINGS,
    ArtifactError,
    RunStore,
    Status,
    chapter_key,
    fingerprint,
)
from novel2storyboard.schema import PLACEHOLDER


def find_placeholders(value: Any, path: str = "") -> list[str]:
    """找出仍然含有“【待人工补充】”的字段，返回它们的位置。"""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, str):
        return [path] if PLACEHOLDER in value else []
    if isinstance(value, dict):
        children = ((f"{path}.{key}" if path else str(key), item) for key, item in value.items())
    elif isinstance(value, list):
        children = ((f"{path}[{index}]", item) for index, item in enumerate(value))
    else:
        return []
    return [found for child_path, item in children for found in find_placeholders(item, child_path)]


def review1_fingerprint(store: RunStore, chapters: list[int]) -> str:
    """审核点 1 涉及的全部可编辑文件（各章理解、两份草稿、项目设置）的内容指纹。"""
    keys = [*(chapter_key(c) for c in chapters), BIBLE_DRAFT, PLAN_DRAFT, SETTINGS]
    return fingerprint([json.loads(store.read_text(key)) for key in keys])


def review1_is_current(store: RunStore) -> bool:
    """审核点 1 是否处于“已确认，且确认之后没有任何相关文件被改动”的状态。"""
    if not all(store.exists(key) for key in (BIBLE, PLAN, POINTS)):
        return False
    if store.state(PLAN).status != Status.APPROVED:
        return False
    if any(store.is_modified(key) for key in (BIBLE, PLAN, POINTS)):
        return False  # 正式文件只能由确认命令生成，不能手改
    chapters = sorted(int(key.removeprefix("n1/ch")) for key in store.keys("n1/"))
    try:
        return store.state(PLAN).input_fingerprint == review1_fingerprint(store, chapters)
    except (ArtifactError, ValueError, RecursionError):
        return False


def reopen_edited_boards(store: RunStore) -> list[str]:
    """已确认的分镜如果又被手改过，退回“等待审核”。返回被退回的产物键。"""
    reopened = []
    for key in store.keys("n5/"):
        if key.endswith(".pristine"):
            continue
        if store.state(key).status == Status.APPROVED and store.is_modified(key):
            store.set_status(key, Status.AWAITING_REVIEW)
            reopened.append(key)
    return reopened

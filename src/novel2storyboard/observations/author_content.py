"""仅在内存比较作者可编辑字段；正文与比较指纹都不写入观察事件。"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN_DRAFT,
    RunStore,
    board_key,
    chapter_key,
)
from novel2storyboard.schema.ids import next_seq_id
from novel2storyboard.server.review1_changes import _used_point_ids
from novel2storyboard.server.review1_models import (
    DeletePlotPoint,
    Review1Change,
    UpdateCharacter,
    UpdateDecision,
    UpdateEpisode,
    UpdateLocation,
    UpsertPlotPoint,
)

TargetKind = Literal["review1", "character", "location", "plot", "episode", "scene", "shot"]
Action = Literal["save", "handle", "delete", "approve", "reopen"]
Source = Literal["desktop", "fixture"]


@dataclass(frozen=True)
class Comparison:
    target_kind: TargetKind
    target_id: str
    action: Action
    read: Callable[[], str | None]


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _fields(item: BaseModel | None, names: set[str]) -> str | None:
    return None if item is None else _digest(item.model_dump(mode="json", include=names))


def approval(target_kind: TargetKind, target_id: str) -> Comparison:
    return Comparison(target_kind, target_id, "approve", lambda: None)


def review1_comparison(store: RunStore, change: Review1Change) -> Comparison:
    if isinstance(change, (UpdateCharacter, UpdateLocation)):
        character = isinstance(change, UpdateCharacter)
        kind = "character" if character else "location"
        target = change.character_id if character else change.location_id
        names = (
            {
                "name",
                "aliases",
                "role",
                "appearance",
                "appearance_basis",
                "default_outfit",
                "outfit_basis",
                "personality",
            }
            if character
            else {"name", "aliases", "description", "description_basis"}
        )

        def read() -> str | None:
            draft = store.read(BIBLE_DRAFT, BibleDraft)
            items = draft.characters if character else draft.locations
            item = next((i for i in items if getattr(i, f"{kind}_id") == target), None)
            return _fields(item, names)

        return Comparison(kind, target, "save", read)
    if isinstance(change, (UpsertPlotPoint, DeletePlotPoint)):
        key = chapter_key(change.chapter)
        target = change.plot_point_id
        if target is None:
            draft = store.read(key, ChapterUnderstanding)
            # 沿用核心的编号与占用引用规则；同一作品锁内不会被其他编辑抢号。
            target = next_seq_id(f"P{change.chapter:02d}-", _used_point_ids(store, draft))

        def read() -> str | None:
            draft = store.read(key, ChapterUnderstanding)
            point = next((p for p in draft.plot_points if p.plot_point_id == target), None)
            return _fields(point, {"summary", "paragraphs", "importance", "characters", "location"})

        return Comparison(
            "plot", target, "delete" if isinstance(change, DeletePlotPoint) else "save", read
        )
    if isinstance(change, (UpdateEpisode, UpdateDecision)):
        episode = isinstance(change, UpdateEpisode)
        target = change.episode_id if episode else change.plot_point_id

        def read() -> str | None:
            plan = store.read(PLAN_DRAFT, EpisodePlan)
            items = plan.episodes if episode else plan.decisions
            field = "episode_id" if episode else "plot_point_id"
            item = next((i for i in items if getattr(i, field) == target), None)
            names = (
                {"title", "synopsis", "hook", "plot_point_ids"}
                if episode
                else {"decision", "merged_into", "reason"}
            )
            return _fields(item, names)

        return Comparison("episode" if episode else "plot", target, "save", read)
    raise ValueError("未定义的作者操作")


def review2_comparison(
    store: RunStore, episode_id: str, shot_id: str | None, action: Action
) -> Comparison:
    if action == "approve":
        return approval("episode", episode_id)
    if shot_id is None:
        raise ValueError("缺少镜头目标")

    def read() -> str | None:
        doc = load_episode(store, board_key(episode_id))
        shot = next(
            (s for sc in doc.episode.scenes for s in sc.shots if s.shot_id == shot_id), None
        )
        if shot is None:
            return None
        # 只读实际暂存结果，不能把被核心忽略或默认化的请求值算成修改。
        values = shot.model_dump(
            mode="json",
            include={
                "summary",
                "shot_size",
                "camera_angle",
                "camera_movement",
                "beat",
                "keyframe",
                "action",
                "duration_sec",
            },
        )
        values["characters"] = [
            c.model_dump(mode="json", include={"character_id", "expression", "pose_position"})
            for c in shot.characters
        ]
        values["dialogues"] = [d.text for d in shot.dialogues]
        return _digest(values)

    return Comparison("shot", shot_id, action, read)

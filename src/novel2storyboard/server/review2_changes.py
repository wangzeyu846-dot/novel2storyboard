"""把固定单镜头操作交给原核心；作品占用、暂存和整组发布由上层组织。"""

import re
from collections.abc import Callable

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.edits import (
    ShotNotReady,
    delete_shot,
    mark_handled,
    save_board,
    shot_placeholders,
)
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.store import RunStore, board_key
from novel2storyboard.schema import PLACEHOLDER, EpisodeDocument, Shot, ShotCharacter
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.review2_models import ShotEditValues


def _latest_target(store: RunStore, episode_id: str, shot_id: str) -> tuple[EpisodeDocument, Shot]:
    # 沿用读取服务的集号形状，不能把调用者传入的路径送给 RunStore。
    if not re.fullmatch(r"E\d{2,}", episode_id):
        raise ServiceError(422, "invalid_episode_id", "episodeId", "集编号无效。")
    doc = load_episode(store, board_key(episode_id))
    found = [
        shot for scene in doc.episode.scenes for shot in scene.shots if shot.shot_id == shot_id
    ]
    if (
        doc.episode.episode_id != episode_id
        or not shot_id.startswith(f"{episode_id}-S")
        or not found
    ):
        raise ServiceError(
            409, "episode_shot_missing", episode_id, "目标镜头已不存在或不属于本集，请刷新后重试。"
        )
    if len(found) != 1:
        raise ServiceError(
            409,
            "episode_shot_ambiguous",
            episode_id,
            "镜头编号重复，无法确定要修改的镜头，请刷新并检查分镜。",
        )
    return doc, found[0]


def _apply_values(shot: Shot, values: ShotEditValues) -> None:
    for field in (
        "summary",
        "shot_size",
        "camera_angle",
        "camera_movement",
        "beat",
        "keyframe",
        "action",
        "duration_sec",
    ):
        setattr(shot, field, getattr(values, field))
    old = {character.character_id: character for character in shot.characters}
    characters = []
    for item in values.characters:
        character = old.get(item.character_id)
        if character is None:
            # 与旧界面一致：新角色先用默认值，保存后才编辑表情和站位。
            character = ShotCharacter(
                character_id=item.character_id, expression="自然", pose_position="画面内"
            )
        else:
            character = character.model_copy(
                update={"expression": item.expression, "pose_position": item.pose_position}
            )
        characters.append(character)
    shot.characters = characters
    for dialogue, text in zip(shot.dialogues, values.dialogues, strict=False):
        dialogue.text = text


def edit_episode_shot(
    store: RunStore,
    episode_id: str,
    shot_id: str,
    values: ShotEditValues,
    source: Source,
    config: PipelineConfig,
    *,
    on_candidate: Callable[[EpisodeDocument], None] | None = None,
) -> list[ValidationIssue]:
    doc, shot = _latest_target(store, episode_id, shot_id)
    _apply_values(shot, values)
    if on_candidate:
        on_candidate(doc)
    return save_board(store, episode_id, doc, source, config)


def handle_episode_shot(
    store: RunStore,
    episode_id: str,
    shot_id: str,
    source: Source,
    config: PipelineConfig,
    *,
    on_candidate: Callable[[EpisodeDocument], None] | None = None,
) -> list[ValidationIssue]:
    doc, shot = _latest_target(store, episode_id, shot_id)
    if on_candidate:
        on_candidate(doc)
    try:
        candidate = mark_handled(doc, shot_id)
    except ShotNotReady:
        # 路径来自同一候选的核心扫描，不能从异常中文反推字段。
        return [
            ValidationIssue(
                "placeholder", shot_id, f"字段 {path} 还是“{PLACEHOLDER}”，请补充内容后再标记已处理"
            )
            for path in shot_placeholders(shot)
        ]
    if on_candidate:
        on_candidate(candidate)
    return save_board(store, episode_id, candidate, source, config)


def delete_episode_shot(
    store: RunStore,
    episode_id: str,
    shot_id: str,
    source: Source,
    config: PipelineConfig,
    *,
    on_candidate: Callable[[EpisodeDocument], None] | None = None,
) -> list[ValidationIssue]:
    doc, _ = _latest_target(store, episode_id, shot_id)
    candidate = delete_shot(doc, shot_id)
    if on_candidate:
        on_candidate(candidate)
    return save_board(store, episode_id, candidate, source, config)

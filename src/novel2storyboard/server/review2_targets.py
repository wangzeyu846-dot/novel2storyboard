"""依据核心位置与同份候选分镜定位；不读盘、不写盘、不解析中文消息。"""

import re
from collections import Counter
from collections.abc import Sequence

from pydantic import ValidationError

from novel2storyboard.pipeline.edits import shot_placeholders
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.episode import EpisodeDocument, Shot
from novel2storyboard.server.dto import (
    Issue,
    Review2EpisodeTarget,
    Review2Target,
    ShotTarget,
    camel_field_path,
)
from novel2storyboard.server.snapshot_checks import issue_view

_GLOBAL = {"project_busy", "read_only_example", "storage_error"}
_FORMAT = {"invalid_value", "invalid_choice", "missing_field", "unknown_field"}
_EPISODE = {
    "episode_shot_missing",
    "episode_shot_ambiguous",
    "duplicate_id",
    "duplicate_order",
    "id_scene_mismatch",
    "stale",
    "review1_not_current",
    "missing_artifact",
    "project_unreadable",
    "invalid_json",
}
_FIELDS = {
    "unknown_character": "characters",
    "unknown_outfit": "characters",
    "unknown_speaker": "dialogues",
    "duration_exceeds_max": "durationSec",
    "source_ref_out_of_range": "sourceRef",
    "source_ref_not_in_episode": "sourceRef",
    "unknown_line_id": "lineIds",
}
_POSITION = re.compile(r"episode\.scenes\[([0-9]{1,16})\]\.shots\[([0-9]{1,16})\](?:\.(.*))?")
_INDEXED = re.compile(r"(characters|dialogues|lineIds)\[([0-9]{1,16})\](?:\..*)?")


def _unique_shot(doc: EpisodeDocument | None, episode_id: str, shot_id: str) -> Shot | None:
    if doc is None or doc.episode.episode_id != episode_id:
        return None
    matches = [
        (scene, shot)
        for scene in doc.episode.scenes
        for shot in scene.shots
        if shot.shot_id == shot_id
    ]
    if len(matches) != 1:
        return None
    scene, shot = matches[0]
    if (
        len(scene.scene_id) > 100
        or not re.fullmatch(re.escape(episode_id) + r"-S[0-9]{2,}", scene.scene_id)
        or not shot_id.startswith(f"{scene.scene_id}-K")
        or sum(item.scene_id == scene.scene_id for item in doc.episode.scenes) != 1
    ):
        return None
    try:
        ShotTarget(section="shot", episode_id=episode_id, shot_id=shot_id)
    except ValidationError:
        return None
    return shot


def _with_field(target: ShotTarget, shot: Shot, field: str | None) -> ShotTarget:
    if not field:
        return target
    field = camel_field_path(field)
    parent = re.split(r"[.\[]", field, maxsplit=1)[0]
    indexed = _INDEXED.fullmatch(field)
    if indexed:
        values = {
            "characters": shot.characters,
            "dialogues": shot.dialogues,
            "lineIds": shot.line_ids,
        }
        if int(indexed[2]) >= len(values[indexed[1]] or []):
            field = parent
    for candidate in dict.fromkeys((field, parent)):
        try:
            return ShotTarget.model_validate({**target.model_dump(), "field": candidate})
        except ValidationError:
            pass
    return target


def _locate(
    issue: Issue, episode: Review2EpisodeTarget, doc: EpisodeDocument | None
) -> Review2Target | None:
    if issue.code in _GLOBAL:
        return None
    if issue.code in _EPISODE:
        return episode
    path = issue.where
    if path.startswith(("n5/", "n4/")):
        key, _, path = path.partition(".")
        if key not in {f"n5/{episode.episode_id}", f"n4/{episode.episode_id}"}:
            return None
        # 剧本、原始副本的数组不是当前分镜的数组。
        if key.startswith("n4/") or path.startswith("pristine") or not path:
            return episode
    if issue.code in _FORMAT and (doc is None or path in {"schema_version", "schemaVersion"}):
        # 根对象或版本字段损坏也属于本集，不能沿用诊断净化的 review1 兜底位置。
        return episode
    if path.startswith("episode"):
        match = _POSITION.fullmatch(path)
        if not match or doc is None or doc.episode.episode_id != episode.episode_id:
            return episode
        scene_index, shot_index = int(match[1]), int(match[2])
        if scene_index >= len(doc.episode.scenes):
            return episode
        scene = doc.episode.scenes[scene_index]
        if shot_index >= len(scene.shots):
            return episode
        shot = _unique_shot(doc, episode.episode_id, scene.shots[shot_index].shot_id)
        field = match[3]
    else:
        shot = _unique_shot(doc, episode.episode_id, path)
        field = _FIELDS.get(issue.code)
        if shot is None and not (
            path == episode.episode_id or path.startswith(f"{episode.episode_id}-")
        ):
            return None
    if shot is None:
        return episode
    return _with_field(
        ShotTarget(section="shot", episode_id=episode.episode_id, shot_id=shot.shot_id), shot, field
    )


def review2_issues(
    issues: Sequence[ValidationIssue], episode_id: str, doc: EpisodeDocument | None
) -> list[Issue]:
    """doc 必须与问题来自同一次候选校验；文件无法读取时传 None，不能借旧快照猜下标。"""
    try:
        episode = Review2EpisodeTarget(section="episode", episode_id=episode_id)
    except ValidationError:
        episode = None
    counts = Counter(item.where for item in issues if item.code == "placeholder")
    positions: Counter[str] = Counter()
    result = []
    for issue in issues:
        safe = issue_view(issue)
        target = _locate(safe, episode, doc) if episode else None
        if safe.code == "placeholder" and isinstance(target, ShotTarget):
            shot = _unique_shot(doc, episode_id, target.shot_id)
            paths = shot_placeholders(shot)
            # 核心同镜头的占位问题按扫描顺序逐条产生；数量不同则保留镜头级定位。
            if len(paths) == counts[issue.where]:
                target = _with_field(target, shot, paths[positions[issue.where]])
            positions[issue.where] += 1
        result.append(Issue(code=safe.code, where=safe.where, message=safe.message, target=target))
    return result

"""把核心问题绑定到本次读入的卡片；缺少证据时只定位章或列表。"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import ValidationError

from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, chapter_key
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.dto import (
    ChapterTarget,
    CharacterTarget,
    DecisionTarget,
    EpisodeTarget,
    Issue,
    LocationTarget,
    Review1Target,
    Target,
    camel_field_path,
)
from novel2storyboard.server.snapshot_checks import issue_view

_ARTIFACT = re.compile(r"(n1/ch([0-9]{1,9})|n2/bible_draft|n3/plan_draft)(?:\.(.*))?")
_ENTRY = re.compile(r"(\w+)\[([0-9]{1,9})\](?:\.([a-z_]+)(?:\[[0-9]{1,9}\])?)?")
_CARDS = {
    "characters": (CharacterTarget, "character_id", r"C[0-9]+"),
    "locations": (LocationTarget, "location_id", r"L[0-9]+"),
    "episodes": (EpisodeTarget, "episode_id", r"E[0-9]{2,}"),
    "decisions": (DecisionTarget, "plot_point_id", r"P[0-9]+-[0-9]+"),
}


def _understandings(loaded: Mapping[str, Any]) -> list[ChapterUnderstanding]:
    return [value for value in loaded.values() if isinstance(value, ChapterUnderstanding)]


def _safe_id(value: str, pattern: str) -> bool:
    # 只限制诊断中的定位键，不改变作者草稿或核心的编号校验规则。
    return len(value) <= 100 and re.fullmatch(pattern, value) is not None


def _point_is_unique(point_id: str, loaded: Mapping[str, Any]) -> bool:
    matches = [
        (key, u, point)
        for key, u in loaded.items()
        if isinstance(u, ChapterUnderstanding)
        for point in u.plot_points
        if point.plot_point_id == point_id
    ]
    if len(matches) != 1 or not _safe_id(point_id, r"P[0-9]+-[0-9]+"):
        return False
    key, understanding, point = matches[0]
    return (
        key == chapter_key(understanding.chapter)
        and point.chapter == understanding.chapter
        and point_id.startswith(f"P{understanding.chapter:02d}-")
    )


def _with_field(target: Target, field: str | None) -> Target:
    if field is None:
        return target
    try:
        return type(target).model_validate(
            {**target.model_dump(), "field": camel_field_path(field)}
        )
    except ValidationError:
        # 核心可指出未开放的编号或历史字段；仍能找到卡片，但不能编造编辑框。
        return target


def _chapter_target(chapter: int, path: str, loaded: Mapping[str, Any]) -> ChapterTarget:
    if chapter < 1:
        return ChapterTarget(section="chapters")
    key = chapter_key(chapter)
    understanding = loaded.get(key)
    labelled = [u for u in _understandings(loaded) if u.chapter == chapter]
    if (understanding is None and labelled) or (
        understanding is not None and (understanding.chapter != chapter or len(labelled) != 1)
    ):
        return ChapterTarget(section="chapters")
    target = ChapterTarget(section="chapters", chapter=chapter)
    if understanding is None:
        return target
    if path == "summary":
        return ChapterTarget(section="chapters", chapter=chapter, field="summary")
    entry = _ENTRY.fullmatch(path)
    if not entry or entry[1] != "plot_points":
        return target
    index = int(entry[2])
    if index >= len(understanding.plot_points):
        return target
    point_id = understanding.plot_points[index].plot_point_id
    if not _point_is_unique(point_id, loaded):
        return target
    target = ChapterTarget(section="chapters", chapter=chapter, plot_point_id=point_id)
    return _with_field(target, entry[3])


def _card_target(key: str, path: str, code: str, loaded: Mapping[str, Any]) -> Review1Target | None:
    section = path.split("[", 1)[0].split(".", 1)[0]
    allowed = {"characters", "locations"} if key == BIBLE_DRAFT else {"episodes", "decisions"}
    if section not in allowed:
        return EpisodeTarget(section="episodes") if key == PLAN_DRAFT and not path else None
    model, id_field, pattern = _CARDS[section]
    target = model(section="dropped" if section == "decisions" else section)
    entry = _ENTRY.fullmatch(path)
    artifact = loaded.get(key)
    if not entry or artifact is None:
        return target
    cards = getattr(artifact, section)
    index = int(entry[2])
    if index >= len(cards):
        return target
    identifier = getattr(cards[index], id_field)
    if (
        not _safe_id(identifier, pattern)
        or sum(getattr(card, id_field) == identifier for card in cards) != 1
    ):
        return target
    if section == "decisions" and not _point_is_unique(identifier, loaded):
        return target
    target = model(**{**target.model_dump(), id_field: identifier})
    field = entry[3]
    if section == "decisions" and field is None:
        field = {"invalid_merge": "merged_into", "missing_reason": "reason"}.get(code)
    return _with_field(target, field)


def review1_issues(issues: Sequence[ValidationIssue], loaded: Mapping[str, Any]) -> list[Issue]:
    result = []
    for issue in issues:
        safe = issue_view(issue)
        target = None
        if issue.where == "情节点":
            target = ChapterTarget(section="chapters")
        elif match := _ARTIFACT.fullmatch(safe.where):
            key, chapter, path = match[1], match[2], match[3] or ""
            target = (
                _chapter_target(int(chapter), path, loaded)
                if chapter is not None
                else _card_target(key, path, issue.code, loaded)
            )
        result.append(Issue(code=safe.code, where=safe.where, message=safe.message, target=target))
    return result

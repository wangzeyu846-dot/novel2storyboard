"""写请求的安全定位；只使用合同字段与编号，不把原始输入当诊断返回。"""

import re

from pydantic import ValidationError

from novel2storyboard.server.dto import (
    ChapterTarget,
    CharacterTarget,
    DecisionTarget,
    EpisodeTarget,
    LocationTarget,
    Review1Target,
)

_TARGETS = {
    "updateCharacter": (CharacterTarget, "characters", "characterId", r"C[0-9]+"),
    "updateLocation": (LocationTarget, "locations", "locationId", r"L[0-9]+"),
    "updateEpisode": (EpisodeTarget, "episodes", "episodeId", r"E[0-9]{2,}"),
    "updateDecision": (DecisionTarget, "dropped", "plotPointId", r"P[0-9]+-[0-9]+"),
    "upsertPlotPoint": (ChapterTarget, "chapters", "plotPointId", r"P[0-9]+-[0-9]+"),
    "deletePlotPoint": (ChapterTarget, "chapters", "plotPointId", r"P[0-9]+-[0-9]+"),
}


def request_target(
    payload, *, field: str | None = None, ambiguous: bool = False
) -> Review1Target | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("kind"), str):
        return None
    spec = _TARGETS.get(payload["kind"])
    if spec is None:
        return None
    model, section, key, pattern = spec
    values = {"section": section}
    chapter = payload.get("chapter")
    if model is ChapterTarget and type(chapter) is int and 0 < chapter < 10**9:
        values["chapter"] = chapter
    identifier = payload.get(key)
    if (
        not ambiguous
        and isinstance(identifier, str)
        and len(identifier) <= 100
        and re.fullmatch(pattern, identifier)
        and (
            model is not ChapterTarget
            or ("chapter" in values and identifier.startswith(f"P{chapter:02d}-"))
        )
    ):
        values[key] = identifier
    target = model(**values)
    if field is not None and key in values:
        try:
            return model(**values, field=field)
        except ValidationError:
            pass  # 未开放的字段只定位卡片，不伪造输入框。
    return target

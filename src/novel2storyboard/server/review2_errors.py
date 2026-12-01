"""桌面问题按结构化错误码转换；核心与命令行仍保留字段操作说明。"""

import re
from collections.abc import Sequence

from pydantic import ValidationError

from novel2storyboard.schema import EpisodeDocument
from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.server.dto import Issue, Review2EpisodeTarget, ShotTarget, camel_field_path
from novel2storyboard.server.errors import ServiceError, issues_from_details
from novel2storyboard.server.review2_targets import _unique_shot, review2_issues

_MESSAGES = {
    "placeholder": "这里还是【待人工补充】，请补充内容后再确认",
    "needs_human": "请补全内容并处理镜头问题后点‘标记为已处理’，再确认本集。",
    "stale": "剧本或分镜已过期，请在作品总览重新生成，或核对后选择‘仍然有效’。",
    "review1_not_current": "请先检查并重新确认审核点 1，再确认本集。",
}


def desktop_message(code: str, message: str = "") -> str:
    return _MESSAGES.get(code, message)


def desktop_issues(
    issues: Sequence[ValidationIssue | Issue], episode_id: str, doc: EpisodeDocument | None
) -> list[Issue]:
    result = review2_issues(issues, episode_id, doc)
    for issue in result:
        issue.message = desktop_message(issue.code, issue.message)
    return result


def validate_route(episode_id: str, shot_id: str | None = None) -> None:
    try:
        if shot_id is None:
            Review2EpisodeTarget(section="episode", episode_id=episode_id)
        else:
            ShotTarget(section="shot", episode_id=episode_id, shot_id=shot_id)
    except ValidationError:
        raise ServiceError(
            422, "invalid_parameter", "request", "集编号或镜头编号无效，请刷新后重试。"
        ) from None


def request_issues(
    details: list[dict], episode_id: str, shot_id: str | None, doc: EpisodeDocument | None
) -> list[Issue]:
    issues = issues_from_details(details)
    try:
        episode = Review2EpisodeTarget(section="episode", episode_id=episode_id)
    except ValidationError:
        episode = None
    shot = _unique_shot(doc, episode_id, shot_id) if episode and shot_id else None
    for issue, detail in zip(issues, details, strict=True):
        issue.where = "request"
        issue.target = episode
        if shot is None:
            continue
        target = ShotTarget(section="shot", episode_id=episode_id, shot_id=shot_id)
        parts = detail["loc"]
        parts = parts[1:] if parts[:1] == ("body",) else parts
        field = None
        if detail["type"] not in {"extra_forbidden", "json_invalid"} and parts:
            field = camel_field_path(
                "".join(
                    f"[{p}]" if isinstance(p, int) else ("." if i else "") + p
                    for i, p in enumerate(parts)
                )
            )
            if re.fullmatch(r"dialogues\[[0-9]+\]", field):
                field += ".text"
            allowed = r"summary|shotSize|cameraAngle|cameraMovement|beat|keyframe|action|durationSec|characters|dialogues|characters\[[0-9]+\]\.(?:characterId|expression|posePosition)|dialogues\[[0-9]+\]\.text"
            if not re.fullmatch(allowed, field):
                field = None
        if field:
            try:
                target = ShotTarget(**target.model_dump(exclude={"field"}), field=field)
            except ValidationError:
                pass
        issue.target = target
    return issues

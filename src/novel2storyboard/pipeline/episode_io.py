"""分镜文件的读写。保存分镜只能走 save_episode，它在写文件之前一定会重新校验（设计文档 6.8）。"""

from collections.abc import Sequence

from novel2storyboard.pipeline.store import RunStore, Status
from novel2storyboard.schema import (
    EpisodeDocument,
    ShotStatus,
    StoryBible,
    parse_json_as,
    validate_episode,
)
from novel2storyboard.schema.common import ValidationIssue


def save_episode(
    store: RunStore,
    key: str,
    doc: EpisodeDocument,
    bible: StoryBible,
    source_index: dict[int, int],
    *,
    input_fingerprint: str,
    status: Status,
    warnings: Sequence[str] = (),
) -> list[ValidationIssue]:
    """保存分镜。返回空列表表示已保存；返回问题列表表示被拒绝，文件没有写。

    - 格式不合格：拒绝。这保证存下去的文件一定读得回来（内存里的对象可能被改坏）。
    - 跨对象的问题出在普通镜头上：拒绝。
    - 跨对象的问题出在“需人工处理”的镜头上：不拒绝，把问题写进这个镜头自己的问题列表。
      保底镜头按设计就是带着问题的（比如时长超限），必须存得下去，由作者在审核时处理。
    """
    checked, issues = parse_json_as(EpisodeDocument, doc.model_dump_json())
    if checked is None:
        return issues
    needs_human = {
        shot.shot_id: shot
        for scene in checked.episode.scenes
        for shot in scene.shots
        if shot.status == ShotStatus.NEEDS_HUMAN
    }
    blocking: list[ValidationIssue] = []
    for issue in validate_episode(checked, bible, source_index):
        shot = needs_human.get(issue.where)
        if shot is None:
            blocking.append(issue)
        elif issue.message not in shot.issues:
            shot.issues.append(issue.message)
    if blocking:
        return blocking
    store.write(
        key,
        checked,
        input_fingerprint=input_fingerprint,
        status=status,
        degraded=bool(needs_human),
        warnings=warnings,
    )
    return []


def load_episode(store: RunStore, key: str) -> EpisodeDocument:
    return store.read(key, EpisodeDocument)

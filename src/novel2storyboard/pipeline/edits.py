"""作者保存入口：界面保存要和作者直接改文件产生同样的效果（设计文档 5.4）。"""

from pydantic import BaseModel

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.episode_io import load_episode, save_episode
from novel2storyboard.pipeline.gates import find_placeholders
from novel2storyboard.pipeline.line_refs import check_line_refs
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.nodes.n5_storyboard import N5Context
from novel2storyboard.pipeline.nodes.n6_targets import episode_warnings
from novel2storyboard.pipeline.store import (
    BIBLE,
    BIBLE_DRAFT,
    PLAN_DRAFT,
    RunStore,
    Status,
    board_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2
from novel2storyboard.schema import PLACEHOLDER, EpisodeDocument, Shot, ShotStatus, StoryBible
from novel2storyboard.schema.common import ValidationIssue


def save_draft(store: RunStore, key: str, artifact: BaseModel) -> None:
    """保存审核点 1 的草稿。只写文件、不更新写入指纹，程序据此识别“作者改过”。"""
    if not (key.startswith("n1/ch") or key in (BIBLE_DRAFT, PLAN_DRAFT)):
        raise ValueError(f"{key} 不是审核点 1 的草稿，不能用这个入口保存")
    store.write_as_author(key, artifact)


def legacy_warnings(store: RunStore, episode_id: str, ctx: N5Context) -> list[str]:
    """旧作品（镜头没有 line_ids）里，现在的程序重算不出来的提示：生成时存下的，可能已过时。

    做法：存着的提示，减去“对磁盘上现有分镜重算”能得到的提示，剩下的就是重算不了的。
    不解析提示文字；新作品的镜头都有 line_ids，不会有剩余，旧提示一律由重算取代。
    """
    key = board_key(episode_id)
    if not store.exists(key):
        return []
    doc = load_episode(store, key)
    if all(s.line_ids is not None for sc in doc.episode.scenes for s in sc.shots):
        return []
    recomputable = set(episode_warnings(doc, ctx))
    return [w for w in store.state(key).warnings if w not in recomputable]


def save_board(
    store: RunStore, episode_id: str, doc: EpisodeDocument, source: Source, config: PipelineConfig
) -> list[ValidationIssue]:
    """保存一集分镜：先查剧本行编号，再现场重算本集提示，最后走唯一的 save_episode。"""
    key = board_key(episode_id)
    script = store.read(script_key(episode_id), Script)
    issues = check_line_refs(doc, script)
    if issues:
        return issues
    # 提示必须按修改后的内容重算，不能沿用生成时的旧提示
    ctx = Stage2.load(store).n5_context(source, config, script)
    # 旧作品有重算不了的镜头：它们生成时存下的提示丢了就找不回来，原样带到新提示后面
    kept = legacy_warnings(store, episode_id, ctx)
    return save_episode(
        store,
        key,
        doc,
        store.read(BIBLE, StoryBible),
        source.source_index(),
        input_fingerprint=store.state(key).input_fingerprint or "",
        status=Status.AWAITING_REVIEW,  # 即使之前已确认，改过就要重新审核
        warnings=[*episode_warnings(doc, ctx), *kept],
    )


class ShotNotReady(ValueError):
    """保底镜头里还有“【待人工补充】”，不能标记为已处理。"""


def shot_placeholders(shot: Shot) -> list[str]:
    """镜头里仍是“【待人工补充】”的字段。issues 里的失败原因会引用原文，不算内容，所以排除。"""
    return find_placeholders(shot.model_dump(mode="json", exclude={"issues"}))


def mark_handled(doc: EpisodeDocument, shot_id: str) -> EpisodeDocument:
    """作者点“标记为已处理”才把保底镜头变回普通镜头，不在保存时自动改。

    没补完内容就标记，保底镜头会看起来和普通镜头一样，还会清掉整集的降级标记，
    所以还有占位文字时拒绝，并列出是哪些字段。
    """
    new = doc.model_copy(deep=True)
    for scene in new.episode.scenes:
        for shot in scene.shots:
            if shot.shot_id == shot_id and shot.status == ShotStatus.NEEDS_HUMAN:
                if left := shot_placeholders(shot):
                    raise ShotNotReady(
                        f"{shot_id} 里还有“{PLACEHOLDER}”，请先补全再标记：{'、'.join(left)}"
                    )
                shot.status = ShotStatus.DRAFT
                shot.issues = []
    return new


def delete_shot(doc: EpisodeDocument, shot_id: str) -> EpisodeDocument:
    """删镜头，本场镜头编号重新连续；场次删空就整场删掉。"""
    new = doc.model_copy(deep=True)
    for scene in new.episode.scenes:
        scene.shots = [shot for shot in scene.shots if shot.shot_id != shot_id]
        for order, shot in enumerate(scene.shots, start=1):
            shot.order = order
    new.episode.scenes = [scene for scene in new.episode.scenes if scene.shots]
    return new

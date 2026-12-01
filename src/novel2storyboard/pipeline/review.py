"""两个审核点的确认（设计文档 6.8）。

审核点是流程里的暂停位置：作者直接编辑运行目录里的草稿文件，再执行确认。
确认时程序重新做一遍检查——作者改过的内容同样要合格；正式文件只由确认生成。
"""

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.episode_io import load_episode, save_episode
from novel2storyboard.pipeline.gates import (
    find_placeholders,
    review1_fingerprint,
    review1_is_current,
)
from novel2storyboard.pipeline.line_refs import check_line_refs
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import (
    ChapterUnderstanding,
    PlotPointSnapshot,
    check_understanding,
)
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft, check_bible, to_story_bible
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan, check_plan
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.staleness import refresh_staleness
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
    board_key,
    chapter_key,
    pristine_key,
    script_key,
)
from novel2storyboard.schema import (
    PLACEHOLDER,
    EpisodeDocument,
    ProjectSettings,
    ShotStatus,
    StoryBible,
    validate_episode,
)
from novel2storyboard.schema.common import ValidationIssue, find_duplicates
from novel2storyboard.schema.parse import validation_error_issues

__all__ = [
    "ReviewResult",
    "confirm_review1",
    "confirm_review2",
    "deleted_shots",
    "dialogue_warnings",
    "find_placeholders",
    "mark_human_edits",
    "recheck_review1",
    "review1_is_current",
]

_HUMAN_EDIT_IGNORED = {"edited_by_human", "status", "issues"}
_EPISODE_ID = re.compile(r"E\d{2,}")
REVIEW1_STALE = "审核点 1 确认之后，草稿或项目设置又被改动过（或者还没有确认过）。请先执行 approve review1 重新确认"


@dataclass
class ReviewResult:
    ok: bool
    issues: list[ValidationIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _labelled(label: str, issues: list[ValidationIssue]) -> list[ValidationIssue]:
    return [ValidationIssue(i.code, f"{label}：{i.where or '整体'}", i.message) for i in issues]


def _placeholder_issues(label: str, value: Any) -> list[ValidationIssue]:
    message = f"这里还是“{PLACEHOLDER}”，请补充内容后再确认"
    return [
        ValidationIssue("placeholder", f"{label}：{path}", message)
        for path in find_placeholders(value)
    ]


def _identity_issues(
    understandings: list[ChapterUnderstanding], plan: EpisodePlan
) -> list[ValidationIssue]:
    """作者手写或复制出来的编号：剧集编号、情节点编号、章节号都要对得上。"""
    issues: list[ValidationIssue] = []
    for u in understandings:
        label = f"第 {u.chapter} 章的理解结果"
        for index, point in enumerate(u.plot_points):
            where = f"{label}：plot_points[{index}]"
            if point.chapter != u.chapter:
                message = f"情节点 {point.plot_point_id} 的 chapter 写的是 {point.chapter}，但它在第 {u.chapter} 章的文件里"
                issues.append(ValidationIssue("invalid_id", where, message))
            if not point.plot_point_id.startswith(f"P{u.chapter:02d}-"):
                message = f"第 {u.chapter} 章的情节点编号必须以 P{u.chapter:02d}- 开头，当前是 {point.plot_point_id}"
                issues.append(ValidationIssue("invalid_id", where, message))
    all_points = (p.plot_point_id for u in understandings for p in u.plot_points)
    for point_id in find_duplicates(all_points):
        message = f"情节点编号 {point_id} 出现了不止一次；新增或拆分情节点时，请给它一个新的编号"
        issues.append(ValidationIssue("duplicate_id", "情节点", message))
    for index, episode in enumerate(plan.episodes):
        if _EPISODE_ID.fullmatch(episode.episode_id) is None:
            message = f"剧集编号必须是 E 加两位以上数字（如 E03），当前是“{episode.episode_id}”"
            issues.append(ValidationIssue("invalid_id", f"分集计划：episodes[{index}]", message))
    for episode_id in find_duplicates(e.episode_id for e in plan.episodes):
        message = f"剧集编号 {episode_id} 出现了不止一次；新增的一集请用“现有最大编号加 1”"
        issues.append(ValidationIssue("duplicate_id", "分集计划", message))
    return issues


def _load_review1(store: RunStore, source: Source) -> tuple[dict[str, Any], list[ValidationIssue]]:
    loaded: dict[str, Any] = {}
    issues: list[ValidationIssue] = []
    wanted = [
        *(
            (chapter_key(c.chapter), ChapterUnderstanding, f"第 {c.chapter} 章的理解结果")
            for c in source.chapters
        ),
        (BIBLE_DRAFT, BibleDraft, "设定库草稿"),
        (PLAN_DRAFT, EpisodePlan, "分集计划"),
        (SETTINGS, ProjectSettings, "项目设置"),
    ]
    for key, model_cls, label in wanted:
        try:
            loaded[key] = store.read(key, model_cls)
        except ArtifactError as exc:  # 文件被改坏了：报告问题，不让程序崩溃
            fallback = [ValidationIssue("missing_artifact", "", str(exc))]
            issues += _labelled(label, exc.issues or fallback)
    return loaded, issues


def recheck_review1(
    store: RunStore, source: Source, config: PipelineConfig
) -> tuple[dict[str, Any], list[ValidationIssue], list[str]]:
    """现场重查审核点 1 的草稿：返回（读到的草稿，问题，提示）。确认和审核界面共用，两边才对得上。"""
    loaded, issues = _load_review1(store, source)
    if issues:
        return loaded, issues, []
    warnings: list[str] = []
    understandings: list[ChapterUnderstanding] = []
    for chapter in source.chapters:
        label = f"第 {chapter.chapter} 章的理解结果"
        understanding = loaded[chapter_key(chapter.chapter)]
        understandings.append(understanding)
        result = check_understanding(understanding, chapter)
        issues += _labelled(label, result.issues) + _placeholder_issues(label, understanding)
        warnings += result.warnings
    bible_draft, plan = loaded[BIBLE_DRAFT], loaded[PLAN_DRAFT]
    result = check_bible(bible_draft, understandings)
    issues += _labelled("设定库草稿", result.issues)
    issues += _placeholder_issues("设定库草稿", bible_draft)
    plot_points = [p for u in understandings for p in u.plot_points]
    result = check_plan(plan, plot_points, source, config.targets)
    issues += _labelled("分集计划", result.issues) + _placeholder_issues("分集计划", plan)
    issues += _identity_issues(understandings, plan)
    warnings += result.warnings
    return loaded, issues, warnings


def confirm_review1(store: RunStore, source: Source, config: PipelineConfig) -> ReviewResult:
    """确认审核点 1：重查作者改过的情节点、设定库草稿、分集计划，通过后生成正式文件。"""
    loaded, issues, warnings = recheck_review1(store, source, config)
    if issues:
        return ReviewResult(False, issues, warnings)
    bible_draft, plan = loaded[BIBLE_DRAFT], loaded[PLAN_DRAFT]
    plot_points = [p for c in source.chapters for p in loaded[chapter_key(c.chapter)].plot_points]
    stamp = review1_fingerprint(store, [c.chapter for c in source.chapters])
    approved = Status.APPROVED
    try:
        official = to_story_bible(bible_draft, loaded[SETTINGS])
    except ValidationError as exc:
        # 正式 Schema 比草稿更严格，转换失败也必须在第一笔写入前返回审核问题。
        issues = _labelled("设定库草稿", validation_error_issues(exc, StoryBible))
        return ReviewResult(False, issues, warnings)
    store.write(BIBLE, official, input_fingerprint=stamp, status=approved)
    # 第二段只读这份快照：之后作者再改情节点，要重新确认才会生效
    snapshot = PlotPointSnapshot(plot_points=plot_points)
    store.write(POINTS, snapshot, input_fingerprint=stamp, status=approved)
    store.write(PLAN, plan, input_fingerprint=stamp, status=approved)
    for key in (*(chapter_key(c.chapter) for c in source.chapters), BIBLE_DRAFT, PLAN_DRAFT):
        store.set_status(key, approved)
    return ReviewResult(True, [], warnings)


def mark_human_edits(current: EpisodeDocument, pristine: EpisodeDocument) -> EpisodeDocument:
    """对照原始输出，把内容被改过的镜头标为“人工改过”。不改动传入的对象。"""
    original = {
        shot.shot_id: shot.model_dump(exclude=_HUMAN_EDIT_IGNORED)
        for scene in pristine.episode.scenes
        for shot in scene.shots
    }
    marked = current.model_copy(deep=True)
    for scene in marked.episode.scenes:
        for shot in scene.shots:
            if shot.model_dump(exclude=_HUMAN_EDIT_IGNORED) != original.get(shot.shot_id):
                shot.edited_by_human = True
    return marked


def deleted_shots(current: EpisodeDocument, pristine: EpisodeDocument) -> list[str]:
    """原始输出里有、当前文件里没有的镜头编号（按原始顺序）。

    只比较还在的镜头发现不了删除，而重跑会把删除悄悄恢复，所以删除也要算人工修改。
    """
    kept = {shot.shot_id for scene in current.episode.scenes for shot in scene.shots}
    return [
        shot.shot_id
        for scene in pristine.episode.scenes
        for shot in scene.shots
        if shot.shot_id not in kept
    ]


def _gate_issues(
    store: RunStore, episode_id: str, source: Source, config: PipelineConfig
) -> list[ValidationIssue]:
    """确认某一集之前的前提：审核点 1 仍然有效，这一集的剧本和分镜都没有过期。"""
    if not review1_is_current(store):
        return [ValidationIssue("review1_not_current", episode_id, REVIEW1_STALE)]
    refresh_staleness(store, source, config)
    issues = []
    for key in (script_key(episode_id), board_key(episode_id)):
        reason = store.state(key).stale_reason
        if reason:
            message = (
                f"{key} 已过期：{reason}。请先执行 rerun {key} 重新生成，"
                f"或者确认改动不影响它之后执行 keep {key}"
            )
            issues.append(ValidationIssue("stale", key, message))
    return issues


def confirm_review2(
    store: RunStore, episode_id: str, source: Source, config: PipelineConfig
) -> ReviewResult:
    """确认某一集的审核点 2：通过后全部镜头标为“已审核”。"""
    gate = _gate_issues(store, episode_id, source, config)
    if gate:
        return ReviewResult(False, gate)
    key = board_key(episode_id)
    try:
        bible = store.read(BIBLE, StoryBible)
        current = load_episode(store, key)
        pristine = load_episode(store, pristine_key(episode_id))
        script = store.read(script_key(episode_id), Script)
    except ArtifactError as exc:
        return ReviewResult(
            False, exc.issues or [ValidationIssue("missing_artifact", "", str(exc))]
        )

    doc = mark_human_edits(current, pristine)
    shots = [shot for scene in doc.episode.scenes for shot in scene.shots]
    issues: list[ValidationIssue] = []
    for shot in shots:
        if shot.status == ShotStatus.NEEDS_HUMAN:
            message = "这个镜头还标记为“需人工处理”：请补全内容、处理完问题列表里的问题，再把 status 改为 draft"
            issues.append(ValidationIssue("needs_human", shot.shot_id, message))
        for path in find_placeholders(shot.model_dump(mode="json", exclude={"issues"})):
            message = f"字段 {path} 还是“{PLACEHOLDER}”，请补充内容后再确认"
            issues.append(ValidationIssue("placeholder", shot.shot_id, message))
    if not issues:
        issues = validate_episode(doc, bible, source.source_index())
    if not issues:
        issues = check_line_refs(doc, script)
    if issues:
        return ReviewResult(False, issues)

    for shot in shots:
        shot.status = ShotStatus.APPROVED
        shot.issues = []
    before = store.state(key)
    rejected = save_episode(
        store,
        key,
        doc,
        bible,
        source.source_index(),
        input_fingerprint=before.input_fingerprint or "",
        status=Status.APPROVED,
        warnings=before.warnings,  # 确认不应该把之前的提示弄丢
    )
    if rejected:
        return ReviewResult(False, rejected)
    return ReviewResult(True, [], dialogue_warnings(store, episode_id, doc))


def dialogue_warnings(store: RunStore, episode_id: str, doc: EpisodeDocument) -> list[str]:
    """作者有权改台词，所以只提示：把分镜里的台词和剧本逐句比对。"""
    if not store.exists(script_key(episode_id)):
        return []
    script = store.read(script_key(episode_id), Script)
    in_script = [line.text for line in script.spoken_lines()]
    in_board = [
        d.text for scene in doc.episode.scenes for shot in scene.shots for d in shot.dialogues
    ]
    if in_script == in_board:
        return []
    added = "、".join(f"「{text}」" for text in in_board if text not in in_script) or "无"
    removed = "、".join(f"「{text}」" for text in in_script if text not in in_board) or "无"
    return [f"分镜里的台词和剧本不一致。分镜有而剧本没有：{added}；剧本有而分镜没有：{removed}"]

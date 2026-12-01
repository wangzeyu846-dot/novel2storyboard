"""单集分镜审核数据：分镜卡片、本集提示、每个镜头的追溯链。

前提不满足时返回说明文字而不是报错：页面打开得比流程快（审核点 1 还没确认、这一集还没生成）
是正常情况，不是故障。
"""

from dataclasses import dataclass, field

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.edits import legacy_warnings, shot_placeholders
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import PlotPoint
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.nodes.n6_targets import episode_level_warnings, shot_warnings
from novel2storyboard.pipeline.review import deleted_shots, dialogue_warnings, mark_human_edits
from novel2storyboard.pipeline.store import (
    BIBLE,
    PLAN,
    POINTS,
    ArtifactError,
    RunStore,
    board_key,
    pristine_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2
from novel2storyboard.schema import (
    CROWD_CHARACTER_ID,
    EpisodeDocument,
    Shot,
    ShotStatus,
    StoryBible,
    crowd_character,
)
from novel2storyboard.server.review2_errors import desktop_message

NEED_REVIEW1 = "还不能看这一集：先确认审核点 1（确认后才会生成剧本和分镜）"
NOT_GENERATED = "这一集还没生成，先回到概览点“往下运行”"


@dataclass(frozen=True)
class TraceLine:
    line_id: str
    text: str


@dataclass(frozen=True)
class TracePoint:
    plot_point_id: str
    summary: str


@dataclass(frozen=True)
class TraceParagraph:
    chapter: int
    index: int
    text: str


@dataclass(frozen=True)
class Trace:
    """镜头 → 剧本行 → 情节点 → 原文段落。"""

    lines: list[TraceLine]
    plot_points: list[TracePoint]
    paragraphs: list[TraceParagraph]
    # 镜头没有 line_ids（旧作品）时为真：剧本行接不上，情节点按段落范围重叠来找
    approximate: bool


@dataclass(frozen=True)
class ShotCard:
    shot: Shot
    scene_no: int
    edited: bool  # 和原始输出比，内容被改过
    needs_human: bool  # 保底镜头，要作者处理
    issues: list[str]  # 生成时存在镜头自己身上的问题
    trace: Trace
    warnings: list[str] = field(default_factory=list)  # 现场重算的镜头级提示
    # 仍是“【待人工补充】”的字段（含命令行手改出来、没有保底状态的镜头）
    placeholders: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EpisodeView:
    title: str
    character_names: dict[str, str]
    total_sec: float
    shot_count: int
    dialogue_chars: int
    warnings: list[str]  # 本集级提示，现场重算
    shots: list[ShotCard]
    deleted: list[str] = field(default_factory=list)  # 相对原始输出被删掉的镜头编号
    # 旧作品重算不了的提示：生成时存下的，可能已过时
    legacy_warnings: list[str] = field(default_factory=list)


def display_names(bible: StoryBible) -> dict[str, str]:
    names = {c.character_id: c.name for c in bible.characters}
    # 早于 ADR-023 的作品可能没有内置路人卡，读取时补名字即可。
    if CROWD_CHARACTER_ID not in names:
        names[CROWD_CHARACTER_ID] = crowd_character().name
    return names


def _paragraphs(source: Source, chapter: int, span: tuple[int, int]) -> list[TraceParagraph]:
    found = [c for c in source.chapters if c.chapter == chapter]
    if not found:
        return []
    start, end = span
    return [
        TraceParagraph(chapter, p.index, p.text)
        for p in found[0].paragraphs
        if start <= p.index <= end
    ]


def _trace(
    shot: Shot,
    script: Script,
    points: dict[str, PlotPoint],
    episode_points: list[PlotPoint],
    source: Source,
) -> Trace:
    ref = shot.source_ref
    paragraphs = _paragraphs(source, ref.chapter, ref.paragraphs)
    known = {line.line_id: line for line in script.all_lines()}
    lines = [known[i] for i in shot.line_ids or [] if i in known]
    # 一行都对不上（剧本重跑过）时不能显示成空的“精确”追溯，退回按段落重叠的近似显示
    if lines:
        ids = list(dict.fromkeys(line.plot_point_id for line in lines))
        found = [points[i] for i in ids if i in points]
        return Trace(
            [TraceLine(line.line_id, line.text) for line in lines],
            [TracePoint(p.plot_point_id, p.summary) for p in found],
            paragraphs,
            approximate=False,
        )
    start, end = ref.paragraphs
    overlapping = [
        p
        for p in episode_points
        if p.chapter == ref.chapter and p.paragraphs[0] <= end and start <= p.paragraphs[1]
    ]
    return Trace(
        [], [TracePoint(p.plot_point_id, p.summary) for p in overlapping], paragraphs, True
    )


def _cards(
    doc: EpisodeDocument,
    marked: EpisodeDocument | None,
    trace_of,
    warnings: dict[str, list[str]],
) -> list[ShotCard]:
    edited = {
        shot.shot_id
        for scene in (marked or doc).episode.scenes
        for shot in scene.shots
        if marked is not None and shot.edited_by_human
    }
    return [
        ShotCard(
            shot=shot,
            scene_no=scene_no,
            edited=shot.shot_id in edited,
            needs_human=shot.status == ShotStatus.NEEDS_HUMAN,
            issues=list(
                dict.fromkeys(
                    [
                        *shot.issues,
                        *([desktop_message("placeholder")] if shot_placeholders(shot) else []),
                        *(
                            [desktop_message("needs_human")]
                            if shot.status == ShotStatus.NEEDS_HUMAN
                            else []
                        ),
                    ]
                )
            ),
            trace=trace_of(shot),
            warnings=warnings.get(shot.shot_id, []),
            placeholders=shot_placeholders(shot),
        )
        for scene_no, scene in enumerate(doc.episode.scenes, start=1)
        for shot in scene.shots
    ]


def episode_view(
    store: RunStore, episode_id: str, source: Source, config: PipelineConfig
) -> EpisodeView | str:
    """读磁盘上这一集的最新内容。前提不满足或文件读不出来时，返回给作者看的说明。"""
    if not all(store.exists(key) for key in (BIBLE, PLAN, POINTS)):
        return NEED_REVIEW1
    try:
        stage2 = Stage2.load(store)
        if episode_id not in stage2.episode_ids():
            return f"已确认的分集计划里没有 {episode_id}，只有 {'、'.join(stage2.episode_ids())}"
        if not (store.exists(board_key(episode_id)) and store.exists(script_key(episode_id))):
            return NOT_GENERATED
        script = store.read(script_key(episode_id), Script)
        doc = load_episode(store, board_key(episode_id))
        pristine = (
            load_episode(store, pristine_key(episode_id))
            if store.exists(pristine_key(episode_id))
            else None
        )
    except ArtifactError as exc:
        return f"这一集的文件读不出来，可能被改坏了：{exc}"
    ctx = stage2.n5_context(source, config, script)
    episode_points = [
        stage2.points[i] for i in stage2.plan.points_of(episode_id) if i in stage2.points
    ]
    cards = _cards(
        doc,
        mark_human_edits(doc, pristine) if pristine else None,
        lambda shot: _trace(shot, script, stage2.points, episode_points, source),
        shot_warnings(doc, ctx),
    )
    shots = [card.shot for card in cards]
    return EpisodeView(
        title=doc.episode.title,
        character_names=display_names(stage2.bible),
        total_sec=sum(s.duration_sec for s in shots),
        shot_count=len(shots),
        dialogue_chars=sum(len(d.text) for s in shots for d in s.dialogues),
        warnings=list(
            dict.fromkeys(
                episode_level_warnings(doc, ctx) + dialogue_warnings(store, episode_id, doc)
            )
        ),
        shots=cards,
        deleted=deleted_shots(doc, pristine) if pristine else [],
        legacy_warnings=legacy_warnings(store, episode_id, ctx),
    )

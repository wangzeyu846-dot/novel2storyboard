"""N6 组装与校验：把镜头草稿组装成正式的分镜文件，并在重试用尽后降级（设计文档 6.7）。

编号、顺序、台词、原文出处、状态都在这里由程序填写。台词从剧本原样复制；
原文出处沿着“镜头 → 剧本行 → 情节点 → 原文段落”算出来。
镜头时长不够念完台词时，也由程序补齐（ADR-016）。
"""

import math

from pydantic import ValidationError

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n4_script import LineType, ScriptLine
from novel2storyboard.pipeline.nodes.n5_storyboard import (
    N5Context,
    ShotDraft,
    StoryboardReply,
    check_coverage,
    coverage_issues,
    n5_input,
    parse_shots_leniently,
    parse_storyboard_reply,
    position,
)
from novel2storyboard.pipeline.nodes.n6_targets import episode_warnings
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    RepairOutcome,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.schema import (
    PLACEHOLDER,
    SCHEMA_VERSION,
    Dialogue,
    Episode,
    EpisodeDocument,
    Scene,
    Shot,
    ShotCharacter,
    ShotStatus,
    SourceRef,
    estimate_speech_seconds,
    make_fallback_shot,
    validate_episode,
)
from novel2storyboard.schema.common import ValidationIssue

__all__ = ["N5Context", "assemble_episode", "check_storyboard", "degrade", "fallback_episode"]

DEGRADED_NOTE = "模型多次输出不合格，这个镜头已降级为保底镜头，需要人工处理"
SCRIPT_FAILED_NOTE = "剧本生成失败，请先修改剧本，再重跑分镜"


def _lines(ctx: N5Context, line_ids: list[str]) -> list[ScriptLine]:
    return [ctx.script.line(line_id) for line_id in line_ids]


def _source_ref(lines: list[ScriptLine], ctx: N5Context) -> SourceRef:
    """取第一行所属的章节；段落范围取这些行里属于该章节的情节点的最小到最大段落。"""
    points = [ctx.plot_points[line.plot_point_id] for line in lines]
    same_chapter = [p for p in points if p.chapter == points[0].chapter]
    start = min(p.paragraphs[0] for p in same_chapter)
    end = max(p.paragraphs[1] for p in same_chapter)
    return SourceRef(chapter=points[0].chapter, paragraphs=(start, end))


def _dialogues(lines: list[ScriptLine]) -> list[Dialogue]:
    """台词从剧本原样复制，模型没有机会改写。"""
    return [
        Dialogue(
            type=line.type.value, speaker_id=line.speaker_id, text=line.text, emotion=line.emotion
        )
        for line in lines
        if line.type != LineType.ACTION
    ]


def _build_shot(draft: ShotDraft, shot_id: str, order: int, ctx: N5Context) -> Shot:
    lines = _lines(ctx, draft.line_ids)
    dialogues = _dialogues(lines)
    max_duration = ctx.bible.settings.max_shot_duration_sec
    return Shot(
        **draft.model_dump(exclude={"duration_sec"}),
        duration_sec=_padded_duration(draft.duration_sec, dialogues, max_duration),
        shot_id=shot_id,
        order=order,
        source_ref=_source_ref(lines, ctx),
        dialogues=dialogues,
        status=ShotStatus.DRAFT,
        issues=[],
        edited_by_human=False,
    )


def _padded_duration(duration: float, dialogues: list[Dialogue], max_duration: float) -> float:
    """时长不够念完台词时，补到所需秒数（向上取到半秒）。模型不会按“每秒 4 个字”算时长，
    为此重试既费钱又不稳定（devlog #26）。
    补到单镜头上限也念不完的，说明台词该拆到多个镜头，这只能交给模型，保持原值让检查报出来。
    """
    needed = math.ceil(estimate_speech_seconds(dialogues) * 2) / 2
    if duration >= needed or needed > max_duration:
        return duration
    from novel2storyboard.observations.generation import program_repaired

    program_repaired()
    return needed


def _wrap(shots_by_scene: list[list[Shot]], ctx: N5Context) -> EpisodeDocument:
    """把各场次的镜头装进剧集外壳。场次信息取自剧本，标题和梗概取自分集计划。"""
    scenes = [
        Scene(
            scene_id=scene.scene_id,
            order=order,
            location_id=scene.location_id,
            time_of_day=scene.time_of_day,
            weather_lighting=scene.weather_lighting,
            summary=scene.summary,
            shots=shots,
        )
        for order, (scene, shots) in enumerate(
            zip(ctx.script.scenes, shots_by_scene, strict=True), start=1
        )
    ]
    chapters = sorted(
        {ctx.plot_points[line.plot_point_id].chapter for line in ctx.script.all_lines()}
    )
    episode = Episode(
        episode_id=ctx.outline.episode_id,
        title=ctx.outline.title,
        source_chapters=chapters,
        synopsis=ctx.outline.synopsis,
        scenes=scenes,
    )
    return EpisodeDocument(schema_version=SCHEMA_VERSION, episode=episode)


def _shot_id(scene_id: str, seq: int) -> str:
    return f"{scene_id}-K{seq:02d}"


def assemble_episode(reply: StoryboardReply, ctx: N5Context) -> EpisodeDocument:
    """调用前必须先通过 check_coverage：场次要和剧本一一对应。"""
    shots_by_scene = [
        [
            _build_shot(draft, _shot_id(scene.scene_id, seq), seq, ctx)
            for seq, draft in enumerate(scene.shots, start=1)
        ]
        for scene in reply.scenes
    ]
    return _wrap(shots_by_scene, ctx)


def check_storyboard(reply: StoryboardReply, ctx: N5Context) -> CheckResult:
    """三层检查：剧本行的引用关系 → 能否组装成合格的分镜 → 跨对象校验。"""
    coverage = check_coverage(reply, ctx.script)
    if coverage:
        return CheckResult(issues=coverage)
    try:
        doc = assemble_episode(reply, ctx)
    except ValidationError as exc:
        return CheckResult(
            issues=[ValidationIssue("assemble_failed", "", f"无法组装成分镜：{exc}")]
        )

    # 跨对象校验报的是镜头编号，模型没见过编号，要换回“第几场第几个镜头”
    where_of: dict[str, str] = {}
    for s, scene in enumerate(doc.episode.scenes):
        where_of[scene.scene_id] = position(s)
        where_of.update({shot.shot_id: position(s, k) for k, shot in enumerate(scene.shots)})
    issues = [
        ValidationIssue(i.code, where_of.get(i.where, i.where), i.message)
        for i in validate_episode(doc, ctx.bible, ctx.source.source_index())
    ]
    if issues:
        return CheckResult(issues=issues)
    drafts = [draft for scene in reply.scenes for draft in scene.shots]
    shots = [shot for scene in doc.episode.scenes for shot in scene.shots]
    padded = sum(1 for d, s in zip(drafts, shots, strict=True) if s.duration_sec != d.duration_sec)
    warnings = episode_warnings(doc, ctx)
    if padded:
        warnings.append(f"有 {padded} 个镜头的时长不够念完台词，程序已补到所需秒数")
    return CheckResult(warnings=warnings)


def fallback_shot(
    lines: list[ScriptLine], shot_id: str, order: int, ctx: N5Context, reasons: list[str]
) -> Shot:
    """保底镜头：保留剧本行带来的台词和原文出处，其余等作者补充。"""
    ref = _source_ref(lines, ctx)
    speakers = dict.fromkeys(line.speaker_id for line in lines if line.type == LineType.DIALOGUE)
    return make_fallback_shot(
        shot_id=shot_id,
        order=order,
        source_ref=ref,
        source_excerpt=ctx.source.text_of(ref.chapter, *ref.paragraphs),
        reasons=[
            *reasons,
            *(f"剧本：{line.text}" for line in lines if line.type == LineType.ACTION),
        ],
        # 对白的说话人必须出镜，否则保底镜头自己就会触发“说话人不在画面里”
        characters=[
            ShotCharacter(character_id=speaker, expression=PLACEHOLDER, pose_position=PLACEHOLDER)
            for speaker in speakers
        ],
        dialogues=_dialogues(lines),
        line_ids=[line.line_id for line in lines],
    )


def fallback_episode(ctx: N5Context, reasons: list[str]) -> EpisodeDocument:
    """整集降级：每个剧本行一个保底镜头，保证每句台词恰好出现一次。"""
    shots_by_scene = [
        [
            fallback_shot([line], _shot_id(scene.scene_id, seq), seq, ctx, reasons)
            for seq, line in enumerate(scene.lines, start=1)
        ]
        for scene in ctx.script.scenes
    ]
    return _wrap(shots_by_scene, ctx)


def degrade(last_reply: str, last_issues: list[ValidationIssue], ctx: N5Context) -> EpisodeDocument:
    """重试用尽后的降级。引用关系有问题就整集降级；否则只替换不合格的镜头。"""

    def whole(why: str) -> EpisodeDocument:
        return fallback_episode(ctx, [DEGRADED_NOTE, why])

    items, usable = parse_shots_leniently(last_reply)
    if not usable:
        detail = last_issues[0].message if last_issues else "结构不完整"
        return whole(f"模型的输出无法解析：{detail}")
    if any(item.line_ids is None for item in items):
        return whole("有镜头没有写清它对应哪几行剧本")
    grouped: dict[str, list] = {}
    for item in items:
        grouped.setdefault(item.scene_id, []).append(item)
    scenes = [(scene_id, [item.line_ids for item in group]) for scene_id, group in grouped.items()]
    coverage = coverage_issues(scenes, ctx.script)
    if coverage:
        return whole(f"镜头与剧本行的对应关系有误：{coverage[0].message}")

    def build(item, shot_id: str, order: int, problems: list[str]) -> Shot:
        lines = _lines(ctx, item.line_ids)
        if item.draft is None or problems:
            return fallback_shot(lines, shot_id, order, ctx, [DEGRADED_NOTE, *problems])
        return _build_shot(item.draft, shot_id, order, ctx)

    def build_all(problems_by_shot: dict[str, list[str]]) -> EpisodeDocument:
        shots_by_scene = [
            [
                build(item, shot_id, seq, [*item.problems, *problems_by_shot.get(shot_id, [])])
                for seq, item in enumerate(group, start=1)
                for shot_id in [_shot_id(scene_id, seq)]
            ]
            for scene_id, group in grouped.items()
        ]
        return _wrap(shots_by_scene, ctx)

    # 第一遍：格式合格的镜头先正常组装，再用跨对象校验找出其中不合格的
    first = build_all({})
    normal = {
        shot.shot_id
        for scene in first.episode.scenes
        for shot in scene.shots
        if shot.status == ShotStatus.DRAFT
    }
    problems_by_shot: dict[str, list[str]] = {}
    for issue in validate_episode(first, ctx.bible, ctx.source.source_index()):
        if issue.where in normal:
            problems_by_shot.setdefault(issue.where, []).append(issue.message)
    return build_all(problems_by_shot) if problems_by_shot else first


N5 = NodeSpec(
    name="n5", draft_model=StoryboardReply, check=check_storyboard, parse=parse_storyboard_reply
)


def run_n5(
    ctx: N5Context, llm: LLMClient, config: PipelineConfig
) -> tuple[EpisodeDocument, RepairOutcome[StoryboardReply]]:
    _, system_prompt = load_prompt("n5")
    user_prompt = render_input(n5_input(ctx))
    outcome = run_with_repair(N5, ctx, system_prompt, user_prompt, llm, config)
    if outcome.draft is None:
        from novel2storyboard.observations.generation import partial_content_selected

        document = degrade(outcome.attempts[-1].reply, outcome.last_issues, ctx)
        partial_content_selected(document, len(outcome.attempts))
        return document, outcome
    return assemble_episode(outcome.draft, ctx), outcome

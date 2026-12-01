"""N4 剧本化：把一集的情节点改写成能演出来的剧本——场次、台词行、动作行（设计文档 6.5）。

剧本行通过编号引用情节点，所以每一行的原文出处由程序带过去，不用模型抄写。
单句台词在这里就限制好长度：8 秒的镜头最多念 32 个字，更长的台词分镜阶段修不了。
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from novel2storyboard.pipeline.config import EpisodeTargets, PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import PlotPoint
from novel2storyboard.pipeline.nodes.n3_plan import EpisodeOutline, EpisodePlan
from novel2storyboard.pipeline.nodes.n4_budget import dialogue_warning
from novel2storyboard.pipeline.nodes.n4_split import split_long_lines
from novel2storyboard.pipeline.nodes.presence import script_presence_warnings
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    RepairOutcome,
    describe_failure,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.schema import (
    CHARS_PER_SECOND,
    PLACEHOLDER,
    StoryBible,
    TimeOfDay,
    count_speech_chars,
)
from novel2storyboard.schema.common import NonEmptyStr, StrictModel, ValidationIssue


class LineType(StrEnum):
    ACTION = "action"  # 动作或画面描述
    DIALOGUE = "dialogue"  # 对白
    INNER = "inner"  # 内心独白
    NARRATION = "narration"  # 旁白
    OFF_SCREEN = "off_screen"  # 画外音


class ScriptLineDraft(StrictModel):
    type: LineType
    speaker_id: NonEmptyStr | None = None
    text: NonEmptyStr
    emotion: NonEmptyStr | None = None
    plot_point_id: NonEmptyStr


class ScriptSceneDraft(StrictModel):
    location_id: NonEmptyStr
    time_of_day: TimeOfDay
    weather_lighting: NonEmptyStr | None = None
    summary: NonEmptyStr
    lines: list[ScriptLineDraft] = Field(min_length=1)


class ScriptReply(StrictModel):
    """模型输出的草稿。"""

    scenes: list[ScriptSceneDraft] = Field(min_length=1)


class ScriptLine(ScriptLineDraft):
    line_id: str


class ScriptScene(StrictModel):
    scene_id: str
    location_id: NonEmptyStr
    time_of_day: TimeOfDay
    weather_lighting: NonEmptyStr | None = None
    summary: NonEmptyStr
    lines: list[ScriptLine] = Field(min_length=1)


class Script(StrictModel):
    """一集的剧本（存盘）。"""

    format_version: Literal["0.1"] = "0.1"
    episode_id: str
    scenes: list[ScriptScene] = Field(min_length=1)
    degraded: bool = False
    issues: list[str] = Field(default_factory=list)

    def all_lines(self) -> list[ScriptLine]:
        return [line for scene in self.scenes for line in scene.lines]

    def line(self, line_id: str) -> ScriptLine:
        return next(line for line in self.all_lines() if line.line_id == line_id)

    def spoken_lines(self) -> list[ScriptLine]:
        """要念出来的行：除动作行以外的所有行。"""
        return [line for line in self.all_lines() if line.type != LineType.ACTION]


@dataclass
class N4Context:
    outline: EpisodeOutline
    previous: EpisodeOutline | None  # 上一集的大纲，用于衔接；第一集为 None
    plan: EpisodePlan
    bible: StoryBible
    max_line_chars: int
    targets: EpisodeTargets
    # 用来核对说话人是否在场（ADR-023）；作者重查剧本时可能没有，空着就不提示
    plot_points: dict[str, PlotPoint] = field(default_factory=dict)


def max_line_chars(config: PipelineConfig, bible: StoryBible) -> int:
    """单句台词上限：配置值和“单镜头时长上限能念完的字数”两者取小。"""
    speakable = int(bible.settings.max_shot_duration_sec * CHARS_PER_SECOND)
    return min(config.targets.max_line_chars, speakable)


def check_script(reply: ScriptReply | Script, ctx: N4Context) -> CheckResult:
    """检查草稿，也可用于重查作者改过的剧本。"""
    result = CheckResult()
    locations = {loc.location_id for loc in ctx.bible.locations}
    characters = {c.character_id for c in ctx.bible.characters}
    allowed_points = set(ctx.plan.points_of(ctx.outline.episode_id))
    referenced: set[str] = set()
    spoken_chars = 0

    def add(code: str, where: str, message: str) -> None:
        result.issues.append(ValidationIssue(code, where, message))

    for s, scene in enumerate(reply.scenes):
        if scene.location_id not in locations:
            message = f"场景 {scene.location_id} 不在设定库里，只能引用已有的场景编号"
            add("unknown_location", f"scenes[{s}].location_id", message)
        for n, line in enumerate(scene.lines):
            where = f"scenes[{s}].lines[{n}]"
            referenced.add(line.plot_point_id)
            if line.plot_point_id not in allowed_points:
                message = f"情节点 {line.plot_point_id} 不属于这一集，只能引用本集的情节点"
                add("unknown_plot_point", f"{where}.plot_point_id", message)
            spoken_chars += _check_line(line, where, characters, ctx.max_line_chars, add)

    for point_id in ctx.outline.plot_point_ids:
        if point_id not in referenced:
            add("uncovered_plot_point", "scenes", f"本集的情节点 {point_id} 没有被任何一行剧本引用")

    if result.issues:
        return result
    if (warning := dialogue_warning(spoken_chars, ctx.targets)) is not None:
        result.warnings.append(warning)
    result.warnings += script_presence_warnings(reply, ctx.plot_points, ctx.bible)
    return result


def _check_line(line, where: str, characters: set[str], limit: int, add) -> int:
    """检查一行的说话人和台词长度，返回这一行要念的字数。"""
    needs_speaker = line.type not in (LineType.ACTION, LineType.NARRATION)
    if not needs_speaker and line.speaker_id is not None:
        message = "动作行和旁白没有说话人，speaker_id 必须填 null，或者删除这个字段"
        add("invalid_speaker", f"{where}.speaker_id", message)
    elif needs_speaker and line.speaker_id is None:
        add(
            "invalid_speaker",
            f"{where}.speaker_id",
            f"类型为 {line.type.value} 的台词必须填写 speaker_id",
        )
    elif needs_speaker and line.speaker_id not in characters:
        message = f"说话人 {line.speaker_id} 不在设定库里，只能引用已有的角色编号"
        add("unknown_speaker", f"{where}.speaker_id", message)

    if line.type == LineType.ACTION:
        return 0
    chars = count_speech_chars(line.text)
    if chars == 0:
        message = "台词不能只有标点；如果是沉默、停顿，请改成一行动作（比如“林晚沉默”）"
        add("unspeakable_line", f"{where}.text", message)
    elif chars > limit:
        message = f"这句台词有 {chars} 个字，超过单句上限 {limit} 个字，请拆成多句"
        add("line_too_long", f"{where}.text", message)
    return chars


def assemble_script(reply: ScriptReply, episode_id: str) -> Script:
    """补上场次编号（E01-S01…）和剧本行编号（E01-L001…，一集之内连续）。"""
    scenes: list[ScriptScene] = []
    line_seq = 0
    for scene_seq, scene in enumerate(reply.scenes, start=1):
        lines: list[ScriptLine] = []
        for line in scene.lines:
            line_seq += 1
            lines.append(ScriptLine(**line.model_dump(), line_id=f"{episode_id}-L{line_seq:03d}"))
        scenes.append(
            ScriptScene(
                **scene.model_dump(exclude={"lines"}),
                scene_id=f"{episode_id}-S{scene_seq:02d}",
                lines=lines,
            )
        )
    return Script(episode_id=episode_id, scenes=scenes)


def fallback_script(
    ctx: N4Context, plot_points: dict[str, PlotPoint], reasons: list[str]
) -> Script:
    """保底结果：每个保留的情节点一个场次、一行动作，内容等作者补写。"""
    scenes = [
        ScriptSceneDraft(
            location_id=ctx.bible.locations[0].location_id,
            time_of_day=TimeOfDay.DAY,
            summary=PLACEHOLDER,
            lines=[
                ScriptLineDraft(
                    type=LineType.ACTION,
                    text=f"{PLACEHOLDER}{plot_points[point_id].summary}",
                    plot_point_id=point_id,
                )
            ],
        )
        for point_id in ctx.outline.plot_point_ids
    ]
    script = assemble_script(ScriptReply(scenes=scenes), ctx.outline.episode_id)
    return script.model_copy(update={"degraded": True, "issues": list(reasons)})


def n4_input(ctx: N4Context, plot_points: dict[str, PlotPoint], source: Source) -> dict[str, Any]:
    """这个节点实际读入的内容。注意：角色只给编号、姓名和性格，不给外貌。"""

    def outline_view(outline: EpisodeOutline) -> dict[str, str]:
        return {"title": outline.title, "synopsis": outline.synopsis, "hook": outline.hook}

    kept = set(ctx.outline.plot_point_ids)
    points = [plot_points[pid] for pid in ctx.plan.points_of(ctx.outline.episode_id)]
    return {
        "episode": outline_view(ctx.outline),
        "previous": outline_view(ctx.previous) if ctx.previous else None,
        "plot_points": [
            {
                "plot_point_id": p.plot_point_id,
                "summary": p.summary,
                "kept": p.plot_point_id in kept,
                "source_text": source.text_of(p.chapter, *p.paragraphs),
            }
            for p in points
        ],
        "characters": [
            {
                "character_id": c.character_id,
                "name": c.name,
                "aliases": c.aliases,
                "personality": c.personality,
            }
            for c in ctx.bible.characters
        ],
        "locations": [
            {"location_id": loc.location_id, "name": loc.name} for loc in ctx.bible.locations
        ],
        "max_line_chars": ctx.max_line_chars,
        "targets": {
            "duration_sec": list(ctx.targets.duration_sec),
            "dialogue_chars": list(ctx.targets.dialogue_chars),
        },
    }


N4 = NodeSpec(name="n4", draft_model=ScriptReply, check=check_script, autofix=split_long_lines)


def run_n4(
    ctx: N4Context,
    plot_points: dict[str, PlotPoint],
    source: Source,
    llm: LLMClient,
    config: PipelineConfig,
) -> tuple[Script, RepairOutcome[ScriptReply]]:
    _, system_prompt = load_prompt("n4")
    user_prompt = render_input(n4_input(ctx, plot_points, source))
    outcome = run_with_repair(N4, ctx, system_prompt, user_prompt, llm, config)
    if outcome.draft is None:
        return fallback_script(ctx, plot_points, describe_failure(outcome)), outcome
    return assemble_script(outcome.draft, ctx.outline.episode_id), outcome

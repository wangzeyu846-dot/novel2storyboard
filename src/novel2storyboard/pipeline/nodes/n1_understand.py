"""N1 章节理解：把一章原文拆成带出处的情节点，并收集人物和地点的线索（设计文档 6.2）。

情节点是后面所有环节的基础：剧情压缩是对情节点做取舍，剧本行引用情节点，
镜头的原文出处也是从情节点一路带过去的。
"""

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Chapter
from novel2storyboard.pipeline.repair import (
    CheckResult,
    NodeSpec,
    RepairOutcome,
    describe_failure,
    load_prompt,
    render_input,
    run_with_repair,
)
from novel2storyboard.schema import PLACEHOLDER
from novel2storyboard.schema.common import NonEmptyStr, StrictModel, ValidationIssue

UNCOVERED_WARNING_PARAGRAPHS = 10  # 连续这么多段没有被任何情节点覆盖时，提醒作者

PointSummary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
ChapterSummary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class Importance(StrEnum):
    CORE = "core"  # 主线：删掉后故事讲不通
    SUPPORTING = "supporting"  # 支线或铺垫
    COLOR = "color"  # 氛围、细节


class PlotPointDraft(StrictModel):
    summary: PointSummary
    paragraphs: tuple[int, int]
    importance: Importance
    characters: list[NonEmptyStr]
    # 议论、回忆、心理活动等没有具体场景的情节点，地点为空（ADR-015）。
    # 下游不读这个字段：剧本里每场戏的地点另从场景卡里选
    location: NonEmptyStr | None = None


class CharacterMention(StrictModel):
    name: NonEmptyStr
    aliases: list[NonEmptyStr] = Field(default_factory=list)
    appearance_quotes: list[NonEmptyStr] = Field(
        default_factory=list
    )  # 照抄原文，是“原文写了”的证据
    notes: NonEmptyStr | None = None


class LocationMention(StrictModel):
    name: NonEmptyStr
    description_quotes: list[NonEmptyStr] = Field(default_factory=list)


class UnderstandingDraft(StrictModel):
    """模型输出的草稿。里面没有任何编号，编号由程序分配。"""

    summary: ChapterSummary
    plot_points: list[PlotPointDraft] = Field(min_length=1)
    character_mentions: list[CharacterMention]
    location_mentions: list[LocationMention]


class PlotPoint(PlotPointDraft):
    plot_point_id: str
    chapter: int


class ChapterUnderstanding(StrictModel):
    """一章的理解结果（存盘；作者在审核点 1 可以修改）。"""

    format_version: Literal["0.1"] = "0.1"
    chapter: int
    summary: ChapterSummary
    plot_points: list[PlotPoint] = Field(min_length=1)
    character_mentions: list[CharacterMention]
    location_mentions: list[LocationMention]
    degraded: bool = False
    issues: list[str] = Field(default_factory=list)


class PlotPointSnapshot(StrictModel):
    """审核点 1 确认时全部情节点的快照。

    第二段只读这份快照，不读作者之后可能又改动过的各章理解文件：
    改动要等重新确认审核点 1 之后才生效。
    """

    format_version: Literal["0.1"] = "0.1"
    plot_points: list[PlotPoint]


def check_understanding(
    draft: UnderstandingDraft | ChapterUnderstanding, chapter: Chapter
) -> CheckResult:
    """检查草稿，也用于审核点 1 重查作者改过的结果。"""
    result = CheckResult()
    total = len(chapter.paragraphs)
    people = {n for m in draft.character_mentions for n in (m.name, *m.aliases)}
    places = {m.name for m in draft.location_mentions}
    previous_start = 0
    for index, point in enumerate(draft.plot_points):
        where = f"plot_points[{index}]"
        start, end = point.paragraphs
        if not 1 <= start <= end <= total:
            message = f"段落范围 {start}～{end} 不对：本章共 {total} 段，起始段不能大于结束段"
            result.issues.append(
                ValidationIssue("paragraph_out_of_range", f"{where}.paragraphs", message)
            )
        if start < previous_start:
            message = "情节点要按原文的先后顺序排列，这一个的起始段比上一个还靠前"
            result.issues.append(ValidationIssue("plot_points_out_of_order", where, message))
        previous_start = start
        for name in point.characters:
            if name not in people:
                message = f"人物“{name}”没有出现在 character_mentions 里，请补上或改用已有的名字"
                result.issues.append(
                    ValidationIssue("unknown_name", f"{where}.characters", message)
                )
        if point.location is not None and point.location not in places:
            message = (
                f"地点“{point.location}”没有出现在 location_mentions 里，请补上或改用已有的名字"
            )
            result.issues.append(ValidationIssue("unknown_name", f"{where}.location", message))
    if not result.issues:
        result.warnings = _uncovered_warnings(draft, total)
    return result


def _uncovered_warnings(draft: UnderstandingDraft | ChapterUnderstanding, total: int) -> list[str]:
    covered = {i for p in draft.plot_points for i in range(p.paragraphs[0], p.paragraphs[1] + 1)}
    warnings: list[str] = []
    run_start: int | None = None
    for index in range(1, total + 2):  # 多走一步，用来结算最后一段连续区间
        if index <= total and index not in covered:
            run_start = run_start if run_start is not None else index
            continue
        if run_start is not None and index - run_start >= UNCOVERED_WARNING_PARAGRAPHS:
            warnings.append(f"第 {run_start}～{index - 1} 段没有被任何情节点覆盖，请确认是否有遗漏")
        run_start = None
    return warnings


def assemble_understanding(draft: UnderstandingDraft, chapter: Chapter) -> ChapterUnderstanding:
    """补上情节点编号，例如 P02-03（第 2 章的第 3 个情节点）。"""
    points = [
        PlotPoint(
            **point.model_dump(),
            plot_point_id=f"P{chapter.chapter:02d}-{seq:02d}",
            chapter=chapter.chapter,
        )
        for seq, point in enumerate(draft.plot_points, start=1)
    ]
    return ChapterUnderstanding(
        chapter=chapter.chapter,
        summary=draft.summary,
        plot_points=points,
        character_mentions=draft.character_mentions,
        location_mentions=draft.location_mentions,
    )


def fallback_understanding(chapter: Chapter, reasons: list[str]) -> ChapterUnderstanding:
    """保底结果：整章算一个主线情节点，等作者在审核点 1 改写或拆分。"""
    point = PlotPoint(
        summary=PLACEHOLDER,
        paragraphs=(1, len(chapter.paragraphs)),
        importance=Importance.CORE,
        characters=[],
        location=PLACEHOLDER,
        plot_point_id=f"P{chapter.chapter:02d}-01",
        chapter=chapter.chapter,
    )
    return ChapterUnderstanding(
        chapter=chapter.chapter,
        summary=PLACEHOLDER,
        plot_points=[point],
        character_mentions=[],
        location_mentions=[LocationMention(name=PLACEHOLDER)],
        degraded=True,
        issues=list(reasons),
    )


def n1_input(chapter: Chapter, known_names: list[str]) -> dict[str, Any]:
    """这个节点实际读入的内容：用来填 Prompt，也用来计算输入指纹。"""
    return {
        "chapter": chapter.chapter,
        "title": chapter.title,
        "paragraphs": [p.model_dump() for p in chapter.paragraphs],
        "known_names": list(known_names),
    }


def add_missing_locations(
    draft: UnderstandingDraft, chapter: Chapter
) -> tuple[UnderstandingDraft, list[str]]:
    """情节点用了地点表里没有的地名时，程序补进地点表（ADR-022）。

    以前这类小问题要让模型重试，模型常把上一次原样交回（devlog #48 对照组整步作废）。
    补上的地点没有原文摘录；同一地点的不同叫法会变成两条，由设定库那一步合并。
    人物名不这样补：叫法不对会建出两张角色卡，仍让模型改。
    """
    known = {m.name for m in draft.location_mentions}
    missing = [
        p.location for p in draft.plot_points if p.location is not None and p.location not in known
    ]
    missing = list(dict.fromkeys(missing))
    if not missing:
        return draft, []
    mentions = [*draft.location_mentions, *(LocationMention(name=name) for name in missing)]
    note = (
        f"第 {chapter.chapter} 章：程序把情节点用到的地点补进了地点表（没有原文摘录）："
        + "、".join(missing)
    )
    return draft.model_copy(update={"location_mentions": mentions}), [note]


N1 = NodeSpec(
    name="n1",
    draft_model=UnderstandingDraft,
    check=check_understanding,
    autofix=add_missing_locations,
)


def run_n1(
    chapter: Chapter, known_names: list[str], llm: LLMClient, config: PipelineConfig
) -> tuple[ChapterUnderstanding, RepairOutcome[UnderstandingDraft]]:
    _, system_prompt = load_prompt("n1")
    user_prompt = render_input(n1_input(chapter, known_names))
    outcome = run_with_repair(N1, chapter, system_prompt, user_prompt, llm, config)
    if outcome.draft is None:
        return fallback_understanding(chapter, describe_failure(outcome)), outcome
    return assemble_understanding(outcome.draft, chapter), outcome

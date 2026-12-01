"""N2 设定库合并：把各章的人物、地点线索合并成角色卡和场景卡的草稿（设计文档 6.3）。

角色外观一旦定错，后面所有镜头都跟着错，所以草稿要标明每项内容是“原文写了的”
还是“模型推断的”，在审核点 1 让作者重点确认推断的部分。
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_basis import verify_basis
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
    PLACEHOLDER,
    SCHEMA_VERSION,
    Character,
    CharacterRole,
    Location,
    ProjectSettings,
    StoryBible,
    crowd_character,
)
from novel2storyboard.schema.common import (
    NonEmptyStr,
    StrictModel,
    ValidationIssue,
    find_duplicates,
)
from novel2storyboard.schema.ids import make_id


class Basis(StrEnum):
    FROM_TEXT = "from_text"  # 原文有描写
    INFERRED = "inferred"  # 原文没写，模型推断


class CharacterDraft(StrictModel):
    name: NonEmptyStr
    aliases: list[NonEmptyStr] = Field(default_factory=list)
    role: CharacterRole
    appearance: NonEmptyStr
    appearance_basis: Basis
    default_outfit: NonEmptyStr
    outfit_basis: Basis
    personality: NonEmptyStr | None = None


class LocationDraft(StrictModel):
    name: NonEmptyStr
    aliases: list[NonEmptyStr] = Field(default_factory=list)  # 只存在于草稿，不进正式设定库
    description: NonEmptyStr
    description_basis: Basis


class IgnoredName(StrictModel):
    """不建卡的名字（比如只出现一次的路人），要写明理由。"""

    name: NonEmptyStr
    reason: NonEmptyStr


class MergedNames(StrictModel):
    """模型认为是同一个人的不同称呼。只给作者看，不参与检查。"""

    names: list[NonEmptyStr]
    reason: NonEmptyStr


class BibleReply(StrictModel):
    """模型输出的草稿。"""

    characters: list[CharacterDraft]
    locations: list[LocationDraft] = Field(min_length=1)
    ignored_names: list[IgnoredName] = Field(default_factory=list)
    merged_names: list[MergedNames] = Field(default_factory=list)


class CharacterCard(CharacterDraft):
    character_id: str


class LocationCard(LocationDraft):
    location_id: str


class BibleDraft(StrictModel):
    """设定库草稿（存盘；作者在审核点 1 编辑，确认后转成正式的设定库）。"""

    format_version: Literal["0.1"] = "0.1"
    characters: list[CharacterCard]
    locations: list[LocationCard] = Field(min_length=1)
    ignored_names: list[IgnoredName] = Field(default_factory=list)
    merged_names: list[MergedNames] = Field(default_factory=list)
    degraded: bool = False
    issues: list[str] = Field(default_factory=list)


def _names(card: CharacterDraft | LocationDraft) -> set[str]:
    return {card.name, *card.aliases}


def check_bible(
    reply: BibleReply | BibleDraft, understandings: list[ChapterUnderstanding]
) -> CheckResult:
    """检查草稿，也用于审核点 1 重查作者改过的结果。"""
    result = CheckResult()
    for label, where, cards in (
        ("角色", "characters", reply.characters),
        ("场景", "locations", reply.locations),
    ):
        for name in find_duplicates(card.name for card in cards):
            message = f"{label}“{name}”出现了不止一次，同一个{label}只能有一张卡"
            result.issues.append(ValidationIssue("duplicate_name", where, message))

    for index, card in enumerate(reply.characters):
        if card.role == CharacterRole.EXTRA:
            # 群众类型只给程序内置的路人卡用（ADR-023），模型建了会和它重复
            message = "不要建“群众”（extra）类型的卡：无名的人由程序内置的路人卡负责，请改成其他类型，或把这个名字放进 ignored_names"
            result.issues.append(
                ValidationIssue("reserved_role", f"characters[{index}].role", message)
            )
    ignored = {item.name for item in reply.ignored_names}
    known_people = set().union(*(_names(c) for c in reply.characters)) | ignored
    known_places = set().union(*(_names(loc) for loc in reply.locations)) | ignored
    # 一条人物线索只要姓名或任一别名能对上某张卡，就算有归属（设计文档 6.3）
    people = (
        m.name
        for u in understandings
        for m in u.character_mentions
        if not ({m.name, *m.aliases} & known_people)
    )
    places = (m.name for u in understandings for m in u.location_mentions)

    for name in _unassigned(people, known_people):
        message = f"原文里出现的人物“{name}”没有归到任何角色；请建卡、写进某个角色的别名，或放进 ignored_names 并说明理由"
        result.issues.append(ValidationIssue("unassigned_mention", "characters", message))
    for name in _unassigned(places, known_places):
        message = f"原文里出现的地点“{name}”没有归到任何场景；请建卡、写进某个场景的别名，或放进 ignored_names 并说明理由"
        result.issues.append(ValidationIssue("unassigned_mention", "locations", message))
    return result


def _unassigned(names: Iterable[str], known: set[str]) -> list[str]:
    missing: list[str] = []
    for name in names:
        if name != PLACEHOLDER and name not in known and name not in missing:
            missing.append(name)
    return missing


def assemble_bible(reply: BibleReply) -> BibleDraft:
    """补上角色编号 C01… 和场景编号 L01…。"""
    return BibleDraft(
        characters=[
            CharacterCard(**c.model_dump(), character_id=make_id("C", seq))
            for seq, c in enumerate(reply.characters, start=1)
        ],
        locations=[
            LocationCard(**loc.model_dump(), location_id=make_id("L", seq))
            for seq, loc in enumerate(reply.locations, start=1)
        ],
        ignored_names=reply.ignored_names,
        merged_names=reply.merged_names,
    )


def fallback_bible(understandings: list[ChapterUnderstanding], reasons: list[str]) -> BibleDraft:
    """保底结果：每个出现过的人物和地点各一张卡，内容等作者在审核点 1 补充。"""
    aliases_by_name: dict[str, list[str]] = {}
    for understanding in understandings:
        for mention in understanding.character_mentions:
            if mention.name == PLACEHOLDER:
                continue
            aliases = aliases_by_name.setdefault(mention.name, [])
            aliases += [a for a in mention.aliases if a not in aliases]
    place_names = _unassigned(
        (m.name for u in understandings for m in u.location_mentions), set()
    ) or [PLACEHOLDER]

    characters = [
        CharacterCard(
            character_id=make_id("C", seq),
            name=name,
            aliases=aliases,
            role=CharacterRole.MINOR,
            appearance=PLACEHOLDER,
            appearance_basis=Basis.INFERRED,
            default_outfit=PLACEHOLDER,
            outfit_basis=Basis.INFERRED,
        )
        for seq, (name, aliases) in enumerate(aliases_by_name.items(), start=1)
    ]
    locations = [
        LocationCard(
            location_id=make_id("L", seq),
            name=name,
            description=PLACEHOLDER,
            description_basis=Basis.INFERRED,
        )
        for seq, name in enumerate(place_names, start=1)
    ]
    return BibleDraft(
        characters=characters, locations=locations, degraded=True, issues=list(reasons)
    )


def to_story_bible(draft: BibleDraft, settings: ProjectSettings) -> StoryBible:
    """把确认过的草稿转成正式的设定库：去掉“原文 / 推断”标记、场景别名等草稿专用内容。"""
    return StoryBible(
        schema_version=SCHEMA_VERSION,
        settings=settings,
        characters=[
            Character(
                character_id=c.character_id,
                name=c.name,
                aliases=c.aliases,
                role=c.role,
                appearance=c.appearance,
                default_outfit=c.default_outfit,
                personality=c.personality,
            )
            for c in draft.characters
        ]
        # 内置路人卡：无名的人用它，不借有名角色的卡（ADR-023）
        + [crowd_character()],
        locations=[
            Location(location_id=loc.location_id, name=loc.name, description=loc.description)
            for loc in draft.locations
        ],
    )


def resolve_character(draft: BibleDraft, name: str) -> str | None:
    """姓名或别名 → 角色编号。"""
    return next((c.character_id for c in draft.characters if name in _names(c)), None)


def resolve_location(draft: BibleDraft, name: str) -> str | None:
    return next((loc.location_id for loc in draft.locations if name in _names(loc)), None)


def n2_input(understandings: list[ChapterUnderstanding]) -> dict[str, Any]:
    """这个节点实际读入的内容：各章的人物线索和地点线索（不含情节点）。"""
    return {
        "character_mentions": [
            {"chapter": u.chapter, **m.model_dump()}
            for u in understandings
            for m in u.character_mentions
        ],
        "location_mentions": [
            {"chapter": u.chapter, **m.model_dump()}
            for u in understandings
            for m in u.location_mentions
        ],
    }


@dataclass
class N2Context:
    understandings: list[ChapterUnderstanding]
    source: Source  # 程序核对依据时要在全文里找出处（ADR-027）


N2 = NodeSpec(
    name="n2",
    draft_model=BibleReply,
    check=lambda reply, ctx: check_bible(reply, ctx.understandings),
    autofix=verify_basis,
)


def run_n2(
    understandings: list[ChapterUnderstanding],
    source: Source,
    llm: LLMClient,
    config: PipelineConfig,
) -> tuple[BibleDraft, RepairOutcome[BibleReply]]:
    _, system_prompt = load_prompt("n2")
    user_prompt = render_input(n2_input(understandings))
    ctx = N2Context(understandings, source)
    outcome = run_with_repair(N2, ctx, system_prompt, user_prompt, llm, config)
    if outcome.draft is None:
        return fallback_bible(understandings, describe_failure(outcome)), outcome
    return assemble_bible(outcome.draft), outcome

"""原文、审核点和剧集快照，只表达数据，不引入旧界面的运行行为。"""

from typing import Annotated, Literal

from pydantic import Field, field_serializer
from pydantic.alias_generators import to_camel

from novel2storyboard.pipeline.nodes.n1_understand import Importance
from novel2storyboard.pipeline.nodes.n2_bible import Basis
from novel2storyboard.schema.enums import CharacterRole
from novel2storyboard.server.dto import DTO, Issue, camel_field_path
from novel2storyboard.server.review1_models import Review1DecisionStatus
from novel2storyboard.server.shot_models import CharacterNames, Shot, UnavailableSnapshot


class Paragraph(DTO):
    index: int
    text: str


class Chapter(DTO):
    chapter: int
    title: str
    paragraphs: list[Paragraph]


class SourceSnapshot(DTO):
    chapters: list[Chapter]


class PointCard(DTO):
    plot_point_id: str
    summary: str
    paragraphs: tuple[int, int]
    paragraph_text: str
    importance: Importance
    characters: list[str]
    location: str | None
    decision_status: Review1DecisionStatus


class ChapterCard(DTO):
    chapter: int
    title: str
    summary: str
    points: list[PointCard]


class CharacterCard(DTO):
    character_id: str
    name: str
    aliases: list[str]
    role: CharacterRole
    appearance: str
    appearance_basis: Basis
    default_outfit: str
    outfit_basis: Basis
    personality: str | None


class LocationCard(DTO):
    location_id: str
    name: str
    aliases: list[str]
    description: str
    description_basis: Basis


class BibleCardView(DTO):
    card: CharacterCard | LocationCard
    unsupported: dict[str, list[str]]
    excerpts: list[str]

    @field_serializer("unsupported")
    def serialize_unsupported(self, value: dict[str, list[str]], info) -> dict[str, list[str]]:
        if info.by_alias is False:
            return value
        return {to_camel(key): clauses for key, clauses in value.items()}


class EpisodeCardView(DTO):
    episode_id: str
    title: str
    synopsis: str
    hook: str
    plot_point_ids: list[str]
    estimated_sec: int


class DroppedPoint(DTO):
    plot_point_id: str
    summary: str
    decision: Literal["merge", "drop"]
    merged_into: str | None
    reason: str | None


class Review1Snapshot(DTO):
    read_only: bool
    chapters: list[ChapterCard]
    characters: list[BibleCardView]
    locations: list[BibleCardView]
    episodes: list[EpisodeCardView]
    dropped: list[DroppedPoint]
    issues: list[Issue]
    warnings: list[str]


class TraceLine(DTO):
    line_id: str
    text: str


class TracePoint(DTO):
    plot_point_id: str
    summary: str


class TraceParagraph(DTO):
    chapter: int
    index: int
    text: str


class Trace(DTO):
    lines: list[TraceLine]
    plot_points: list[TracePoint]
    paragraphs: list[TraceParagraph]
    approximate: bool


class ShotCard(DTO):
    shot: Shot
    scene_no: int = Field(ge=1, strict=True)
    edited: bool
    needs_human: bool
    issues: list[str]
    trace: Trace
    warnings: list[str]
    placeholders: list[str]

    @field_serializer("placeholders")
    def serialize_placeholders(self, value: list[str], info) -> list[str]:
        return [camel_field_path(path) for path in value] if info.by_alias is not False else value


class AvailableEpisode(DTO):
    available: Literal[True] = True
    read_only: bool
    episode_id: str
    title: str
    character_names: CharacterNames
    total_sec: float
    shot_count: int
    dialogue_chars: int
    warnings: list[str]
    shots: list[ShotCard]
    deleted: list[str]
    legacy_warnings: list[str]


EpisodeSnapshot = Annotated[
    AvailableEpisode | UnavailableSnapshot, Field(discriminator="available")
]

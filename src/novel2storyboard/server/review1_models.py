"""审核点 1 写请求合同；沿用核心字段类型，不在传输层重写业务规则。"""

from typing import Annotated, Literal

from pydantic import Field

from novel2storyboard.pipeline.nodes.n1_understand import PlotPointDraft
from novel2storyboard.pipeline.nodes.n2_bible import CharacterDraft, LocationDraft
from novel2storyboard.pipeline.nodes.n3_plan import DecisionKind, EpisodeOutlineDraft
from novel2storyboard.schema.common import NonEmptyStr
from novel2storyboard.server.dto import DTO

Review1DecisionStatus = Literal["missing", "keep", "merge", "drop", "ambiguous"]


class PointValues(PlotPointDraft, DTO):
    location: NonEmptyStr | None = Field(...)


class CharacterValues(CharacterDraft, DTO):
    aliases: list[NonEmptyStr] = Field(...)
    personality: NonEmptyStr | None = Field(...)


class LocationValues(LocationDraft, DTO):
    aliases: list[NonEmptyStr] = Field(...)


class EpisodeValues(EpisodeOutlineDraft, DTO):
    pass


class UpsertPlotPoint(DTO):
    kind: Literal["upsertPlotPoint"]
    chapter: int
    plot_point_id: str | None
    values: PointValues


class DeletePlotPoint(DTO):
    kind: Literal["deletePlotPoint"]
    chapter: int
    plot_point_id: str


class UpdateCharacter(DTO):
    kind: Literal["updateCharacter"]
    character_id: str
    values: CharacterValues


class UpdateLocation(DTO):
    kind: Literal["updateLocation"]
    location_id: str
    values: LocationValues


class UpdateEpisode(DTO):
    kind: Literal["updateEpisode"]
    episode_id: str
    values: EpisodeValues


class UpdateDecision(DTO):
    kind: Literal["updateDecision"]
    plot_point_id: str
    decision: DecisionKind
    merged_into: str | None
    # model_fields_set 区分“省略保留旧值”与“显式清空”。
    reason: NonEmptyStr | None = None


type Review1Change = Annotated[
    UpsertPlotPoint
    | DeletePlotPoint
    | UpdateCharacter
    | UpdateLocation
    | UpdateEpisode
    | UpdateDecision,
    Field(discriminator="kind"),
]

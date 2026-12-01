"""只在服务边界转换字段名，不改变流水线模型与存盘格式。"""

import re
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_serializer,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic.alias_generators import to_camel


class DTO(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        serialize_by_alias=True,
        from_attributes=True,
        extra="forbid",
        allow_inf_nan=False,
    )


def camel_field_path(path: str) -> str:
    """转换字段位置；保留 n1/ch01 等产物键、编号和数组下标。"""
    return re.sub(
        r"(?<![\w/])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/])",
        lambda match: to_camel(match.group()),
        path,
    )


class Target(DTO):
    @model_serializer(mode="wrap")
    def serialize_target(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # 缺少可靠定位信息时省略键，不能把 null 伪装成页面可用的编号。
        return {key: value for key, value in handler(self).items() if value is not None}


class ChapterTarget(Target):
    section: Literal["chapters"]
    chapter: int | None = None
    plot_point_id: str | None = None
    field: Literal["summary", "paragraphs", "importance", "characters", "location"] | None = None


class CharacterTarget(Target):
    section: Literal["characters"]
    character_id: str | None = None
    field: (
        Literal[
            "name",
            "aliases",
            "role",
            "appearance",
            "appearanceBasis",
            "defaultOutfit",
            "outfitBasis",
            "personality",
        ]
        | None
    ) = None


class LocationTarget(Target):
    section: Literal["locations"]
    location_id: str | None = None
    field: Literal["name", "aliases", "description", "descriptionBasis"] | None = None


class EpisodeTarget(Target):
    section: Literal["episodes"]
    episode_id: str | None = None
    field: Literal["title", "synopsis", "hook", "plotPointIds"] | None = None


class DecisionTarget(Target):
    section: Literal["dropped"]
    plot_point_id: str | None = None
    field: Literal["decision", "mergedInto", "reason"] | None = None


type Review1Target = Annotated[
    ChapterTarget | CharacterTarget | LocationTarget | EpisodeTarget | DecisionTarget,
    Field(discriminator="section"),
]


class Review2EpisodeTarget(Target):
    section: Literal["episode"]
    # 只约束诊断定位键，不改变核心产物的编号规则。
    episode_id: str = Field(pattern=r"^E[0-9]{2,}$", max_length=100)


_SHOT_FIELDS = {
    "summary",
    "shotSize",
    "cameraAngle",
    "cameraMovement",
    "beat",
    "keyframe",
    "action",
    "durationSec",
    "characters",
    "dialogues",
    "lineIds",
    "sourceRef",
    "sourceRef.chapter",
    "sourceRef.paragraphs",
}
_SHOT_NESTED_FIELD = re.compile(
    r"(?:characters\[([0-9]{1,16})\]\.(?:characterId|outfitId|expression|posePosition)"
    r"|dialogues\[([0-9]{1,16})\]\.(?:type|speakerId|text|emotion)|lineIds\[([0-9]{1,16})\])"
)


class ShotTarget(Target):
    section: Literal["shot"]
    episode_id: str = Field(pattern=r"^E[0-9]{2,}$", max_length=100)
    shot_id: str | None = Field(
        default=None, pattern=r"^E[0-9]{2,}-S[0-9]{2,}-K[0-9]{2,}$", max_length=100
    )
    field: str | None = None

    @field_validator("field")
    @classmethod
    def check_field(cls, value: str | None) -> str | None:
        if value is None or value in _SHOT_FIELDS:
            return value
        match = _SHOT_NESTED_FIELD.fullmatch(value)
        if match and all(int(index) <= 2**53 - 1 for index in match.groups() if index):
            return value
        raise ValueError("分镜定位字段不在公开白名单内。")

    @model_validator(mode="after")
    def check_identity(self) -> Self:
        if self.shot_id is not None and not self.shot_id.startswith(f"{self.episode_id}-S"):
            raise ValueError("镜头定位与剧集编号不一致。")
        if self.field is not None and self.shot_id is None:
            raise ValueError("缺少可靠镜头时不能定位字段。")
        return self


type Review2Target = Annotated[ShotTarget | Review2EpisodeTarget, Field(discriminator="section")]


class Issue(DTO):
    code: str
    where: str
    message: str
    target: Review1Target | Review2Target | None = None

    @model_serializer(mode="wrap")
    def serialize_issue(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload = handler(self)
        if "target" not in self.model_fields_set:
            payload.pop("target", None)
        return payload

    @field_serializer("where")
    def serialize_where(self, value: str, info) -> str:
        return camel_field_path(value) if info.by_alias is not False else value
